from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.course_resource_worker import claim, finish, queue_video, reconcile_video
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
        self.assertEqual([card["kind"] for card in self.client.get(resource).json()["cards"]], ["handout", "graph", "video"])
        stranger = self.signed_in("other-course-student")
        self.assertEqual(stranger.get(resource).status_code, 404)
        self.assertEqual(stranger.post(resource + "/handout/retry").status_code, 404)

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
