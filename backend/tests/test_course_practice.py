from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import random
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.course_practice import FILL_TYPES, resolve, select_questions
from app.course_practice_bank import MODULES
from app.course_practice_grading import CriterionGrade, GradingResponse, QuestionGrade
from app.course_resource_worker import claim, finish
from app.main import app
from app.profile_demo.models import ProfileResult
from app.profile_demo.onboarding_store import write_profile
from postgres_support import use_postgres


class PracticePlanningTests(TestCase):
    def test_overview_and_each_chapter_include_fill_in_questions(self) -> None:
        for scope in ("数据结构", *MODULES):
            for seed in range(10):
                with self.subTest(scope=scope, seed=seed):
                    questions, _ = select_questions(resolve(scope), {}, set(), random.Random(seed), None)
                    self.assertTrue(any(item.kind in FILL_TYPES for item in questions))
                    self.assertTrue(any(item.kind not in FILL_TYPES for item in questions))
                    if scope == "数据结构":
                        self.assertEqual({item.module for item in questions}, set(MODULES))

    def test_scope_and_personalized_selection(self) -> None:
        overview = resolve("我要训练数据结构")
        questions, _ = select_questions(overview, {}, set(), random.Random(1), None)
        self.assertEqual({question.module for question in questions}, set(MODULES))
        self.assertEqual(len(questions), 11)
        plan = resolve("我总把中序和后序搞混，给我四道")
        self.assertEqual(plan.count, 4)
        questions, _ = select_questions(plan, {}, set(), random.Random(1), None)
        self.assertEqual({question.skill for question in questions}, {"中序遍历", "后序遍历"})
        base, _ = select_questions(resolve("二叉树"), {}, set(), random.Random(1), None)
        weak, note = select_questions(resolve("二叉树"), {"中序遍历": False}, set(), random.Random(1), None)
        self.assertNotEqual([item.id for item in base], [item.id for item in weak])
        self.assertEqual(weak[0].skill, "中序遍历")
        self.assertIn("中序遍历", note)
        self.assertIsNone(resolve("我要训练数据库里的树索引"))


class PracticeApiTests(TestCase):
    base = "/api/profile-demo"
    sets = base + "/course-practice/sets"

    def setUp(self) -> None:
        self.engine = use_postgres(self)
        self.client = self.login("practice-learner")
        with self.engine.begin() as connection:
            owner = connection.scalar(text("SELECT id FROM users WHERE username_key = 'practice-learner'"))
            write_profile(connection, owner, ProfileResult(), "test")
            connection.execute(text("""
                INSERT INTO profile_interviews (user_id, questionnaire_version_id, status, completed_at)
                SELECT :user, id, 'completed', now() FROM questionnaire_versions WHERE status = 'published'
            """), {"user": owner})

    def login(self, name: str) -> TestClient:
        client = TestClient(app)
        self.addCleanup(client.close)
        credentials = {"username": name, "password": "temporary-check"}
        client.post(self.base + "/register", json=credentials).raise_for_status()
        client.post(self.base + "/login", json=credentials).raise_for_status()
        return client

    def start(self, demand: str, **extra) -> dict:
        return self.client.post(self.sets, json={"request_id": str(uuid4()), "demand": demand,
                                                 **extra}).raise_for_status().json()["set"]

    def stored_questions(self, sheet: dict) -> list[dict]:
        with self.engine.connect() as connection:
            return connection.scalar(text("SELECT questions FROM course_practice_sets WHERE id = :id"),
                                     {"id": UUID(sheet["id"])})

    def test_gradable_answers_update_profile_and_retries_keep_original_result(self) -> None:
        data = {"request_id": str(uuid4()), "demand": "二叉树中序遍历"}
        sheet = self.client.post(self.sets, json=data).raise_for_status().json()["set"]
        self.assertEqual(self.client.post(self.sets, json=data).json()["set"]["id"], sheet["id"])
        self.assertTrue(all("answer" not in q and "explanation" not in q for q in sheet["questions"]))
        path = f"{self.sets}/{sheet['id']}"
        questions = self.stored_questions(sheet)
        sequence = next(item for item in questions if item["kind"] == "sequence")
        answers = {item["id"]: item["answer"] for item in questions}
        answers[sequence["id"]] = "，".join(sequence["answer"].lower().split())
        self.client.put(path + "/draft", json={"answers": answers}).raise_for_status()
        self.assertEqual(self.client.get(path).json()["draft"], answers)
        stranger = self.login("other-practice-learner")
        self.assertEqual(stranger.get(path).status_code, 404)
        self.assertEqual(stranger.post(path + "/submit", json={
            "request_id": str(uuid4()), "answers": answers,
        }).status_code, 404)

        def send():
            return self.client.post(path + "/submit", json={"request_id": str(uuid4()),
                                                             "answers": answers}).raise_for_status().json()["result"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            one, two = executor.map(lambda _: send(), range(2))
        self.assertEqual(one, two)
        self.assertEqual(one["score"], 2)
        self.assertTrue(all(item["independent"] for item in one["items"]))
        snapshot = self.client.get(self.base + "/me").json()["interview"]["profile"]
        assessment = snapshot["knowledge_base"][0]["topic_assessments"][0]
        self.assertEqual((assessment["topic"], assessment["status"]), ("中序遍历", "applied"))
        self.assertIsNotNone(assessment["attempt_id"])

        next_set = self.start("下一轮", previous_id=sheet["id"])
        next_path = f"{self.sets}/{next_set['id']}"
        next_answers = {item["id"]: item["answer"] for item in self.stored_questions(next_set)}
        repeated = self.client.post(next_path + "/submit", json={"request_id": str(uuid4()),
                                                                  "answers": next_answers}).raise_for_status().json()
        self.assertTrue(all(not item["independent"] for item in repeated["result"]["items"]))
        self.assertEqual(stranger.delete(path).status_code, 404)
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.post(self.sets, json=data).status_code, 404)
        self.assertEqual([item["id"] for item in self.client.get(self.sets).json()], [next_set["id"]])
        self.assertEqual(self.client.get(self.base + "/me").json()["interview"]["profile"]["knowledge_base"],
                         snapshot["knowledge_base"])

    def test_course_flow_publishes_practice_and_completes_on_submission(self) -> None:
        route = self.base + "/chat/study/threads"
        thread_id = self.client.post(route).json()["id"]
        saved = self.client.post(f"{route}/{thread_id}/turns", data={
            "request_id": str(uuid4()), "message": "给我 3 道二叉树练习题",
        }).raise_for_status().json()
        bundle_id = saved["messages"][-1]["resources"]["id"]
        item = claim()
        self.assertEqual(item.resource_type, "practice")
        finish(item, status="succeeded")
        bundle = f"{self.base}/course-resources/{bundle_id}"
        card, = self.client.get(bundle).json()["cards"]
        self.assertFalse(card["completed"])
        path = f"{self.sets}/{card['practice_id']}"
        sheet = self.client.get(path).raise_for_status().json()
        self.assertEqual(len(sheet["questions"]), 3)
        question = self.stored_questions(sheet)[0]
        self.client.post(f"{path}/items/{question['id']}/hint").raise_for_status()
        posted = self.client.post(path + "/submit", json={
            "request_id": str(uuid4()), "answers": {question["id"]: question["answer"]},
        }).raise_for_status().json()
        self.assertEqual(posted["result"]["score"], 1)
        self.assertFalse(any(item["independent"] for item in posted["result"]["items"]))
        self.assertTrue(self.client.get(bundle).json()["cards"][0]["completed"])
        self.assertEqual(self.client.delete(path).status_code, 204)
        self.assertEqual(self.client.get(self.sets).json(), [])
        self.assertEqual(self.client.get(path).json(), posted)
        self.assertEqual(self.client.delete(f"{route}/{thread_id}").status_code, 204)
        self.assertEqual(self.client.get(route).json(), [])
        with self.engine.connect() as connection:
            self.assertTrue(connection.scalar(text("SELECT resource_id IS NOT NULL FROM learning_attempts")))

    def test_integer_fill_has_no_choices_and_is_graded_on_submission(self) -> None:
        sheet = self.start("我要训练外部排序")
        question = next(item for item in self.stored_questions(sheet) if item["kind"] == "integer")
        public = next(item for item in sheet["questions"] if item["id"] == question["id"])
        self.assertEqual(public["options"], [])
        self.assertNotIn("answer", public)
        path = f"{self.sets}/{sheet['id']}/submit"
        invalid = {"request_id": str(uuid4()), "answers": {question["id"]: "十二"}}
        self.assertEqual(self.client.post(path, json=invalid).status_code, 422)
        other = next(item for item in self.stored_questions(sheet) if item["kind"] == "single")
        full_width = str.maketrans("0123456789", "０１２３４５６７８９")
        answers = {question["id"]: "＋０" + question["answer"].translate(full_width),
                   other["id"]: str((int(other["answer"]) + 1) % len(other["options"]))}
        result = self.client.post(path, json={"request_id": str(uuid4()), "answers": answers}).raise_for_status().json()["result"]
        marks = {item["id"]: item for item in result["items"]}
        self.assertEqual((marks[question["id"]]["passed"], marks[other["id"]]["passed"], result["score"]),
                         (True, False, 1))
        self.assertTrue(any(item["answer"] is None for item in result["items"]))

    def test_short_answer_from_uploaded_image_is_reviewable_and_partially_graded(self) -> None:
        sheet = self.start("给我二叉树简答题")
        question, = sheet["questions"]
        self.assertEqual((question["kind"], question["points"]), ("short", 3))
        self.assertNotIn("rubric", question)
        item_id = question["id"]
        path = f"{self.sets}/{sheet['id']}"
        image_path = f"{path}/items/{item_id}/image"
        image = BytesIO()
        Image.new("RGB", (64, 64), "white").save(image, "PNG")
        files = {"image": ("work.png", image.getvalue(), "image/png")}
        transcript = "前序的第一个元素是 A，所以 A 是根。"
        with patch("app.course_practice_grading.complete_chat", side_effect=[
            '{"status":"unreadable","text":""}',
            '{"status":"partial","text":"前序的第一个元素是 A，所以 A 是根。［无法辨认］"}',
        ]) as model:
            stranger = self.login("other-photo-student")
            self.assertEqual(stranger.post(image_path, files=files).status_code, 404)
            self.assertEqual(self.client.post(image_path, files={"image": ("fake.png", b"not an image")}).status_code, 422)
            model.assert_not_awaited()
            self.assertEqual(self.client.post(image_path, files=files).status_code, 422)
            recognized = self.client.post(image_path, files=files).raise_for_status().json()
            self.assertEqual(recognized["status"], "partial")
            self.assertIn("无法辨认", recognized["text"])
            self.assertTrue(model.await_args.kwargs["use_vision"])

        def response(evidence: str) -> GradingResponse:
            return GradingResponse(grades=[QuestionGrade(id=item_id, criteria=[
                CriterionGrade(number=1, earned=1, evidence=evidence, feedback="正确确定了根节点。"),
                CriterionGrade(number=2, earned=0, evidence="", feedback="需要按中序划分子树。"),
                CriterionGrade(number=3, earned=0, evidence="", feedback="还没有说明各父子关系。"),
            ])])

        data = {"request_id": str(uuid4()), "answers": {item_id: transcript}}
        with patch("app.course_practice_grading.request_json", side_effect=[response("虚构的证据"), response("A 是根")]) as grader:
            self.assertEqual(self.client.post(path + "/submit", json={
                **data, "answers": {item_id: recognized["text"]},
            }).status_code, 422)
            grader.assert_not_awaited()
            self.assertEqual(self.client.post(path + "/submit", json=data).status_code, 502)
            self.assertFalse(self.client.get(path).json()["submitted"])
            saved = self.client.post(path + "/submit", json=data).raise_for_status().json()
            self.assertEqual(self.client.post(path + "/submit", json=data).json(), saved)
            self.assertEqual(grader.await_count, 2)
        result = saved["result"]
        mark, = result["items"]
        self.assertEqual((result["score"], result["total"]), (1, 3))
        self.assertEqual([row["score"] for row in mark["criteria"]], [1, 0, 0])
        self.assertFalse(mark["independent"])
        self.assertEqual(self.client.post(image_path, files=files).status_code, 409)
        with self.engine.connect() as connection:
            row = connection.execute(text("SELECT score, maximum_score, first_independent_attempt FROM learning_attempts")).one()
            self.assertEqual(tuple(row), (1, 3, False))
