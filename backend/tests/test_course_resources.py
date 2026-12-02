import asyncio
from json import dumps
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.course_resource_worker import build, claim, finish, queue_video, reconcile_video
from app.course_practice_generation import DraftQuestion, DraftSheet, SheetReview
from app.course_reading import DraftStep, ReadingDraft, ReadingSource, generate_reading
from app.course_resources import DATA_STRUCTURES_OUTLINE, RESOURCE_KINDS, CoursePlan, StudyDecision
from app.learning_chat.handout import Handout
from app.lesson_video.models import LessonPlan
from app.main import app
from app.profile_demo.models import LearningTime, ProfileResult
from app.profile_demo.onboarding_store import write_profile
from postgres_support import use_postgres
from test_learning_chat import queue_handout


class ReadingTopicTests(TestCase):
    def test_comparison_falls_back_to_the_matching_combined_chapter(self) -> None:
        plan = CoursePlan(course="数据结构", topic="队列和栈的区别", scope="topic", objectives=["区分访问顺序"],
                          outline=["基本概念", "操作对比"], learner_focus="区分先进先出和后进先出",
                          example="依次加入三个元素", preferred="reading")
        combined = ReadingSource(chunk_id=uuid4(), topic="栈和队列", section="Queue and Stack Interfaces",
                                 work="Open Data Structures", url="https://opendatastructures.org/ods-java/1_2_Interfaces.html")
        unrelated = combined.model_copy(update={"chunk_id": uuid4(), "topic": "二叉树遍历", "section": "Binary Trees"})
        with (
            patch("app.course_reading.read_material", return_value=([(unrelated, "Binary trees"), (combined, "FIFO and LIFO")], 8)),
            patch("app.course_reading.request_json", return_value=ReadingDraft(steps=[])),
        ):
            guide = asyncio.run(generate_reading(plan, uuid4(), None))
        self.assertEqual([step.source.chunk_id for step in guide.steps], [combined.chunk_id])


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
                         list(RESOURCE_KINDS))
        for _ in range(len(RESOURCE_KINDS) * 2):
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

    def test_reading_uses_published_sections_and_tracks_completion(self) -> None:
        url = "https://opendatastructures.org/ods-java/6_1_BinaryTree_Basic_Binary.html#traversal"
        with self.engine.begin() as connection:
            user = connection.scalar(text("SELECT id FROM users WHERE username_key = 'course-student'"))
            write_profile(connection, user, ProfileResult(
                learning_time=LearningTime(minutes=6, period="每次"),
            ), "test reading profile")
            subject = connection.scalar(text("""
                INSERT INTO knowledge_subjects (slug, display_name, category, aliases)
                VALUES ('reading-test', '数据结构', 'course', '["数据结构与算法"]')
                RETURNING id
            """))
            materials = [
                ("platform", "published", "reference", "Binary tree traversal."),
                ("private", "published", "reference", "Private reading."),
                ("platform", "archived", "reference", "Archived reading."),
                ("platform", "published", "training_review", "Protected answers."),
            ]
            sources = []
            for visibility, status, usage, excerpt in materials:
                document = connection.scalar(text("""
                    INSERT INTO knowledge_documents (subject_id, owner_user_id, visibility, status, title, file_location)
                    VALUES (:subject, :owner, :visibility, :status, 'Binary Trees', 'fixture') RETURNING id
                """), {"subject": subject, "owner": user, "visibility": visibility, "status": status})
                sources.append(connection.scalar(text("""
                    INSERT INTO knowledge_chunks (document_id, ordinal, content, source_location)
                    VALUES (:document, 0, :excerpt, CAST(:location AS jsonb)) RETURNING id
                """), {"document": document, "excerpt": excerpt, "location": dumps({
                    "topic": "二叉树遍历", "section": "6.1.2 Traversing Binary Trees", "usage": usage,
                    "work": "Open Data Structures", "authors": "Pat Morin", "language": "en", "url": url,
                })}))

        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        plan = CoursePlan(course="数据结构与算法", topic="二叉树遍历", scope="topic",
                          objectives=["跟踪节点访问顺序"], outline=["节点顺序", "递归返回"],
                          learner_focus="复习递归返回", example="三节点二叉树", preferred="graph", requested=["graph"])

        def start_reading(current: CoursePlan) -> str:
            with patch("app.course_resources.request_json", return_value=StudyDecision(
                action="resources", reply="准备拓展阅读。", plan=current,
            )):
                response = self.client.post(thread + "/turns", data={
                    "request_id": str(uuid4()), "message": "只要二叉树遍历的拓展阅读",
                }).raise_for_status().json()
            ref = response["messages"][-1]["resources"]
            self.assertEqual(ref["plan"]["requested"], ["reading"])
            self.assertEqual(ref["plan"]["preferred"], "reading")
            return ref["id"]

        bundle = start_reading(plan)
        with patch("app.course_reading.request_json", return_value=ReadingDraft(steps=[
            DraftStep(source=1, reason="用遍历小节追踪节点访问。", focus=["在示例中标出访问顺序。"]),
        ])) as model:
            asyncio.run(build(claim()))
        payload = model.await_args.args[1]
        self.assertEqual(payload["budget_minutes"], 6)
        self.assertEqual(payload["learner_focus"], "复习递归返回")
        self.assertEqual([source["excerpt"] for source in payload["sources"]], ["Binary tree traversal."])

        endpoint = f"{self.base}/course-resources/{bundle}"
        card, = self.client.get(endpoint).raise_for_status().json()["cards"]
        self.assertEqual(card["status"], "succeeded")
        step, = card["reading"]["steps"]
        self.assertEqual((step["source"]["url"], step["minutes"]), (url, 6))
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalars(text("SELECT chunk_id FROM resource_citations")).all(), sources[:1])
        stranger = self.signed_in("other-reading-student")
        self.assertEqual(stranger.get(endpoint).status_code, 404)
        activity = self.base + "/profile-activity"
        session = self.client.post(f"{activity}/sessions/{bundle}", json={"kind": "reading"}).raise_for_status().json()
        complete = f"{activity}/completions/{bundle}"
        self.assertEqual(self.client.post(complete, json={"kind": "reading"}).status_code, 409)
        with self.engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO study_activity_intervals (session_id, sequence, started_at, ended_at)
                VALUES (:session, 1, now() - interval '31 seconds', now())
            """), {"session": session["id"]})
        self.assertEqual(self.client.post(complete, json={"kind": "reading"}).status_code, 204)
        self.assertTrue(self.client.get(endpoint).json()["cards"][0]["completed"])
        self.assertEqual(self.client.get(thread).json()["messages"][-1]["resources"]["id"], bundle)

        short = start_reading(plan.model_copy(update={"reading_minutes": 3}))
        with patch("app.course_reading.request_json", return_value=ReadingDraft(steps=[
            DraftStep(source=18, reason="无效引用。", focus=["无效阅读任务。"]),
        ])):
            asyncio.run(build(claim()))
        step, = self.client.get(f"{self.base}/course-resources/{short}").json()["cards"][0]["reading"]["steps"]
        self.assertEqual((step["source"]["url"], step["minutes"]), (url, 3))
        self.assertNotIn("无效引用", step["reason"])

    def test_missing_reading_material_fails_independently(self) -> None:
        threads = self.base + "/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).json()['id']}"
        plan = CoursePlan(course="数据库系统", topic="事务隔离", scope="topic", objectives=["理解隔离级别"],
                          outline=["定义", "示例"], learner_focus="理解事务异常", example="并发更新",
                          preferred="reading", requested=["reading"])
        with patch("app.course_resources.request_json", return_value=StudyDecision(
            action="resources", reply="准备复习事务隔离。", plan=plan,
        )):
            saved = self.client.post(thread + "/turns", data={
                "request_id": str(uuid4()), "message": "我想学习数据库的事务隔离",
            }).raise_for_status().json()
        bundle = saved["messages"][-1]["resources"]["id"]
        claimed = {work.resource_type: work for work in (claim() for _ in RESOURCE_KINDS)}
        with patch("app.course_reading.request_json") as model:
            asyncio.run(build(claimed["reading"]))
            model.assert_not_awaited()
        endpoint = f"{self.base}/course-resources/{bundle}"
        cards = {card["kind"]: card for card in self.client.get(endpoint).json()["cards"]}
        self.assertEqual(cards["reading"]["status"], "failed")
        self.assertIn("知识库暂无", cards["reading"]["error"])
        self.assertTrue(all(cards[kind]["status"] == "running" for kind in RESOURCE_KINDS if kind != "reading"))
        retried = self.client.post(endpoint + "/reading/retry").raise_for_status().json()
        self.assertEqual(retried["cards"][-1]["status"], "queued")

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
        self.assertEqual(ref["plan"]["requested"], list(RESOURCE_KINDS))
        for _ in RESOURCE_KINDS:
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
        self.assertEqual(ref["plan"]["requested"], list(RESOURCE_KINDS))
        self.assertEqual(ref["plan"]["practice_plan"]["modules"], ["进程死锁"])

        item = next(work for work in (claim() for _ in RESOURCE_KINDS) if work.resource_type == "practice")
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
