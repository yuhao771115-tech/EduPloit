from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.course_resource_worker import build, claim, finish, queue_video, reconcile_video
from app.course_practice_generation import DraftQuestion, DraftSheet, SheetReview
from app.course_resources import DATA_STRUCTURES_OUTLINE, CoursePlan, StudyDecision
from app.learning_chat.handout import Handout
from app.lesson_video.models import LessonPlan
from app.main import app
from postgres_support import use_postgres
from test_learning_chat import queue_handout


class CourseResourcesTests(TestCase):
    base = "/api/profile-demo"

    def setUp(self) -> None:
        self.engine = use_postgres(self)
        self.client = self.signed_in("course-student")

    def signed_in(self, username: str) -> TestClient:
        # Run worker transitions explicitly so the test exercises real storage without model requests.
        client = TestClient(app)
        self.addCleanup(client.close)
        credentials = {"username": username, "password": "temporary-check"}
        self.assertEqual(client.post(self.base + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(self.base + "/login", json=credentials).status_code, 204)
        return client

    def test_normal_chat_scopes_and_restores_each_resource_bundle(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        queue = CoursePlan(
            course="数据结构", topic="队列", scope="topic", objectives=["理解先进先出"],
            outline=["队列定义", "队列操作"], learner_focus="用小例子理解", example="排队", preferred="graph",
            requested=["handout"],
        )
        with patch("app.course_resources.request_json", side_effect=[
            StudyDecision(action="resources", plan=queue, reply="先浏览数据结构的各个模块。"),
            StudyDecision(action="resources", plan=queue, reply="本轮聚焦队列。"),
            StudyDecision(action="clarify", reply="你是指二叉树遍历吗？"),
        ]) as planner:
            data = {"request_id": str(uuid4()), "message": "我想要学习数据结构"}
            response = self.client.post(thread + "/turns", data=data)
            self.assertEqual(response.status_code, 200, response.text)
            overview = response.json()["messages"][-1]["resources"]
            self.assertEqual(overview["plan"]["scope"], "overview")
            self.assertEqual(overview["plan"]["outline"], list(DATA_STRUCTURES_OUTLINE))
            self.assertEqual(self.client.post(thread + "/turns", data=data).json(), response.json())
            self.assertEqual(planner.await_count, 1)

            response = self.client.post(thread + "/turns", data={"request_id": str(uuid4()), "message": "队列"})
            self.assertEqual(response.status_code, 200, response.text)
            detail = response.json()["messages"][-1]["resources"]
            self.assertNotEqual(detail["id"], overview["id"])
            self.assertEqual(detail["plan"]["topic"], "队列")
            self.assertEqual(planner.await_args.args[1]["previous_plan"], {
                "course": "数据结构", "topic": "数据结构", "scope": "overview", "outline": list(DATA_STRUCTURES_OUTLINE),
            })
            self.assertEqual(planner.await_args.args[1]["recent_turns"][0][0], "我想要学习数据结构")

            response = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "而擦函数遍历",
            })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIsNone(response.json()["messages"][-1]["resources"])

        history = self.client.get(thread).json()["messages"]
        self.assertEqual([item["resources"] for item in history if item["resources"]], [overview, detail])
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM generation_jobs")), 2)
        resource = f"{self.base}/course-resources/{detail['id']}"
        self.assertEqual([card["kind"] for card in self.client.get(resource).json()["cards"]],
                         ["handout", "graph", "video", "practice"])
        for _ in range(8):
            item = claim()
            if item is not None and item.resource_type == "practice" and str(item.job_id) == overview["id"]:
                finish(item, status="succeeded")
                break
        overview_bundle = self.client.get(f"{self.base}/course-resources/{overview['id']}").raise_for_status().json()
        practice = next(card for card in overview_bundle["cards"] if card["kind"] == "practice")
        self.assertEqual(practice["status"], "succeeded")
        sheet = self.client.get(f"{self.base}/course-practice/sets/{practice['practice_id']}").raise_for_status().json()
        self.assertEqual(sheet["title"], "数据结构")
        self.assertEqual({question["module"] for question in sheet["questions"]}, set(DATA_STRUCTURES_OUTLINE))
        stranger = self.signed_in("other-course-student")
        self.assertEqual(stranger.get(resource).status_code, 404)
        self.assertEqual(stranger.post(resource + "/handout/retry").status_code, 404)

    def test_explicit_training_message_reuses_the_current_topic(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        with patch("app.course_resources.request_json") as model:
            initial = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "我要训练二叉树",
            }).raise_for_status().json()
            first = initial["messages"][-1]["resources"]
            self.assertEqual(first["plan"]["requested"], ["practice"])
            self.assertEqual(first["plan"]["practice_plan"]["title"], "二叉树")

            request = {"request_id": str(uuid4()), "message": "两道简答题"}
            continued = self.client.post(thread + "/turns", data=request).raise_for_status().json()
            self.assertEqual(self.client.post(thread + "/turns", data=request).json(), continued)
            plan = continued["messages"][-1]["resources"]["plan"]["practice_plan"]
            self.assertEqual((plan["title"], plan["count"], plan["short_only"]), ("二叉树", 2, True))
            self.assertEqual(continued["messages"][-1]["resources"]["plan"]["requested"], ["practice"])

            continued = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "生成题单",
            }).raise_for_status().json()
            self.assertEqual(continued["messages"][-2]["content"], "生成题单")
            self.assertEqual(continued["messages"][-1]["resources"]["plan"]["topic"], "二叉树")

            model.assert_not_awaited()

    def test_mixed_resource_request_preserves_explicit_training_sheet(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        draft = CoursePlan(course="数据结构", topic="二叉树", scope="topic", objectives=["理解二叉树"],
                           outline=["基本定义", "遍历"], learner_focus="练习基础", example="树的节点",
                           preferred="handout", requested=["handout"])
        with patch("app.course_resources.request_json", return_value=StudyDecision(
            action="resources", plan=draft, reply="生成学习资源。",
        )):
            saved = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "为二叉树生成讲义和 3 道练习题",
            }).raise_for_status().json()
        ref = saved["messages"][-1]["resources"]
        self.assertEqual(ref["plan"]["requested"], ["handout", "practice"])
        self.assertEqual(ref["plan"]["practice_plan"]["count"], 3)
        bundle = self.client.get(f"{self.base}/course-resources/{ref['id']}").raise_for_status().json()
        self.assertEqual([card["kind"] for card in bundle["cards"]], ["handout", "practice"])

    def test_tcp_learning_message_automatically_publishes_a_tcp_training_sheet(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        draft = CoursePlan(course="计算机网络", topic="TCP", scope="overview", objectives=["理解 TCP"],
                           outline=["三次握手", "可靠传输"], learner_focus="练习传输过程", example="确认号",
                           preferred="video", requested=["handout", "graph", "video"])
        with patch("app.course_resources.request_json", return_value=StudyDecision(
            action="resources", plan=draft, reply="开始学习 TCP。",
        )):
            saved = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "我想学习一下计算机网络的TCP部分",
            }).raise_for_status().json()
        ref = saved["messages"][-1]["resources"]
        self.assertEqual(ref["plan"]["scope"], "topic")
        self.assertEqual(ref["plan"]["practice_plan"]["course"], "计算机网络")
        self.assertEqual(ref["plan"]["requested"], ["handout", "graph", "video", "practice"])
        for _ in range(4):
            item = claim()
            if item is not None and item.resource_type == "practice":
                finish(item, status="succeeded")
                break
        bundle = self.client.get(f"{self.base}/course-resources/{ref['id']}").raise_for_status().json()
        card = next(item for item in bundle["cards"] if item["kind"] == "practice")
        self.assertEqual(card["status"], "succeeded")
        path = f"{self.base}/course-practice/sets/{card['practice_id']}"
        sheet = self.client.get(path).raise_for_status().json()
        self.assertEqual((sheet["course"], sheet["title"], len(sheet["questions"])), ("计算机网络", "TCP", 6))
        self.assertTrue({"integer", "short"} <= {item["kind"] for item in sheet["questions"]})
        question = next(item for item in sheet["questions"] if item["kind"] == "integer")
        submitted = self.client.post(path + "/submit", json={
            "request_id": str(uuid4()), "answers": {question["id"]: "1550"},
        }).raise_for_status().json()
        self.assertTrue(all(item["source_url"] for item in submitted["result"]["items"]))
        with self.engine.connect() as connection:
            skill = connection.scalar(text("SELECT skill_key FROM learning_attempts"))
            self.assertEqual(skill, "计算机网络·累计确认")

    def test_unbanked_course_topic_generates_and_reviews_its_own_sheet(self) -> None:
        import asyncio

        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        plan = CoursePlan(course="操作系统", topic="进程死锁", scope="topic", objectives=["分析循环等待"],
                          outline=["死锁条件", "资源分配图"], learner_focus="从实际场景推导", example="两个进程互等",
                          preferred="graph", requested=["graph"])
        with patch("app.course_resources.request_json", return_value=StudyDecision(
            action="resources", plan=plan, reply="一起学习进程死锁。",
        )):
            saved = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "两个进程互相等对方释放资源，这该怎么理解？",
            }).raise_for_status().json()
        ref = saved["messages"][-1]["resources"]
        self.assertEqual(ref["plan"]["requested"], ["handout", "graph", "video", "practice"])
        self.assertEqual(ref["plan"]["practice_plan"]["modules"], ["进程死锁"])

        item = next(work for work in (claim() for _ in range(4)) if work.resource_type == "practice")
        drafts = {
            "single": {"options": ["循环等待", "时钟中断", "处理器空闲"], "answer": "0", "rubric": []},
            "boolean": {"options": [], "answer": "0", "rubric": []},
            "short": {"options": [], "answer": "两者分别持有对方所需的资源，形成循环等待。",
                      "rubric": ["指出各进程持有的资源", "说明循环等待关系"]},
        }
        rounds = []

        async def model(_instructions, data, model_type, *_args, **_kwargs):
            if model_type is DraftSheet:
                rounds.append([slot["slot"] for slot in data["slots"]])
                self.assertEqual(data["course"], "操作系统")
                self.assertEqual(data["topic"], "进程死锁")
                return DraftSheet(questions=[
                    DraftQuestion(slot=slot["slot"], kind=slot["kind"], skill="循环等待", difficulty="基础",
                                  prompt=f"进程死锁场景 {slot['slot']}，本批编号 {data['slots'][0]['slot']}。",
                                  explanation="需要检查资源依赖。", hint="先看各进程请求和持有哪些资源。",
                                  **drafts[slot["kind"]]) for slot in data["slots"]
                ])
            return SheetReview(approved=[item["slot"] for item in data["questions"]
                                         if rounds.count([0]) or item["slot"] != 0])

        with patch("app.course_practice_generation.request_json", side_effect=model):
            asyncio.run(build(item))
        self.assertCountEqual(rounds, [[0, 1, 2], [3, 4, 5], [0]])
        bundle = self.client.get(f"{self.base}/course-resources/{ref['id']}").raise_for_status().json()
        card = next(card for card in bundle["cards"] if card["kind"] == "practice")
        self.assertEqual(card["status"], "succeeded")
        sheet = self.client.get(f"{self.base}/course-practice/sets/{card['practice_id']}").raise_for_status().json()
        self.assertEqual((sheet["course"], sheet["title"], sheet["question_count"]), ("操作系统", "进程死锁", 6))
        self.assertTrue(all(question["module"] == "进程死锁" and "answer" not in question for question in sheet["questions"]))

    def test_explicit_training_for_a_new_subject_keeps_the_course_scope(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        plan = CoursePlan(course="数据库系统", topic="事务隔离", scope="topic", objectives=["比较隔离级别"],
                          outline=["脏读", "不可重复读"], learner_focus="判断事务执行顺序", example="两笔事务",
                          preferred="graph")
        with patch("app.course_resources.request_json", return_value=StudyDecision(
            action="resources", plan=plan, reply="练习事务隔离。",
        )):
            saved = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "给我 2 道数据库系统的事务隔离简答题",
            }).raise_for_status().json()
        plan = saved["messages"][-1]["resources"]["plan"]
        self.assertEqual(plan["requested"], ["practice"])
        self.assertEqual(plan["practice_plan"]["count"], 2)
        self.assertTrue(plan["practice_plan"]["short_only"])

    def test_resource_statuses_retry_independently_and_video_job_is_reconciled(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        plan = CoursePlan(
            course="数据结构", topic="队列", scope="topic", objectives=["理解先进先出"],
            outline=["队列定义", "队列操作"], learner_focus="用小例子理解", example="排队", preferred="handout",
            requested=["handout", "video"],
        )
        with patch("app.learning_chat.router.plan_turn", return_value=(StudyDecision(
            action="resources", reply="本轮学习队列。", plan=plan,
        ), None)):
            response = self.client.post(thread + "/turns", data={"request_id": str(uuid4()), "message": "学习队列"})
        self.assertEqual(response.status_code, 200, response.text)
        bundle_id = response.json()["messages"][-1]["resources"]["id"]
        url = f"{self.base}/course-resources/{bundle_id}"

        def cards() -> dict:
            return {card["kind"]: card for card in self.client.get(url).json()["cards"]}

        items = {item.resource_type: item for item in (claim(), claim()) if item is not None}
        self.assertEqual(set(items), {"handout", "video"})
        self.assertTrue(all(item.job_id == UUID(bundle_id) for item in items.values()))
        handout = items["handout"]
        finish(handout, status="failed", error="生成超时。")
        self.assertEqual(cards()["handout"]["status"], "failed")
        self.assertEqual(cards()["video"]["status"], "running")
        self.assertEqual(self.client.post(url + "/handout/retry").status_code, 200)
        retry = claim()
        self.assertIsNotNone(retry)
        self.assertEqual((retry.id, retry.attempt_count), (handout.id, handout.attempt_count + 1))
        content = Handout.model_validate(queue_handout())
        finish(handout, status="succeeded", content=content)
        self.assertEqual(cards()["handout"]["status"], "running")
        finish(retry, status="succeeded", content=content)
        self.assertEqual(cards()["handout"]["handout"]["title"], content.title)

        lesson = LessonPlan.model_validate({"title": "队列", "scenes": [{
            "title": title, "visual": "concept", "narration": ["队列遵循先进先出。"], "points": ["先进先出"],
        } for title in ["入门", "定义", "例子", "总结"]]})
        queue_video(items["video"], lesson)
        self.assertEqual(cards()["video"]["stage"], "queued")
        with self.engine.begin() as connection:
            video_id = connection.scalar(text("""
                UPDATE lesson_video_jobs SET status = 'succeeded', duration_seconds = 15 RETURNING id
            """))
        reconcile_video()
        self.assertEqual(cards()["video"]["video_id"], str(video_id))
        self.assertEqual(cards()["handout"]["status"], "succeeded")
        video = f"{self.base}/lesson-videos/jobs/{video_id}"
        self.assertEqual(self.client.delete(video).status_code, 204)
        self.assertEqual(self.client.get(video).status_code, 404)
        self.assertEqual(self.client.get(f"{self.base}/lesson-videos/jobs").json(), [])
        self.assertEqual(cards()["video"]["video_id"], str(video_id))
        with TemporaryDirectory() as directory:
            file = Path(directory) / "lesson.mp4"
            file.write_bytes(b"test video")
            with patch("app.lesson_video.router.video_path", return_value=file):
                self.assertEqual(self.client.get(video + "/file").status_code, 200)
