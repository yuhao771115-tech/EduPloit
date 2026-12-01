from datetime import UTC, datetime, timedelta
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.algorithm_agent.catalog import Case, Problem
from app.course_resources import CoursePlan, StudyDecision
from app.main import app
from app.profile_demo.chat_evidence import ChatObservation, CourseObservation, DifficultyObservation, MasteryObservation
from app.profile_demo.goal_evidence import GoalDraft, ReviewedGoals, review_goals
from app.profile_demo.models import ProfileResult
from app.profile_demo.onboarding_store import write_profile
from app.profile_demo.suggestions import SuggestionDraft, validate_draft
from postgres_support import use_postgres


class GoalReviewTests(IsolatedAsyncioTestCase):
    async def test_rejects_unfounded_candidates_and_uses_independent_review(self) -> None:
        messages = [
            "我的朋友正在备考蓝桥杯", "如果我准备科研论文，怎么选题？", "我不打算备考蓝桥杯",
            "怎样备考蓝桥杯？", "引用：‘我正在备考蓝桥杯’", "我去年完成了科研论文",
        ]
        with patch("app.profile_demo.goal_evidence.request_json") as reviewer:
            for message in messages:
                target = "蓝桥杯" if "蓝桥杯" in message else "科研论文"
                kind = "competition" if target == "蓝桥杯" else "research"
                self.assertEqual(await review_goals(message, [GoalDraft(kind=kind, target=target, quote=message)]), [])
            reviewer.assert_not_awaited()
        message = "我目前在准备科研论文"
        with patch("app.profile_demo.goal_evidence.request_json", return_value=ReviewedGoals(accepted=[])):
            self.assertEqual(await review_goals(message, []), [])
        with patch("app.profile_demo.goal_evidence.request_json", return_value=ReviewedGoals(accepted=[0])):
            self.assertEqual([item.target for item in await review_goals(message, [])], ["科研论文"])


class ProfileActivityTests(TestCase):
    api = "/api/profile-demo"

    def setUp(self) -> None:
        self.engine = use_postgres(self)
        self.client = self.login("profile-learner")
        with self.engine.begin() as connection:
            self.user = connection.scalar(text("SELECT id FROM users WHERE username_key = 'profile-learner'"))
            write_profile(connection, self.user, ProfileResult(), "test")
            connection.execute(text("""
                INSERT INTO profile_interviews (user_id, questionnaire_version_id, status, completed_at)
                SELECT :user, id, 'completed', now() FROM questionnaire_versions WHERE status = 'published'
            """), {"user": self.user})

    def login(self, username: str) -> TestClient:
        client = TestClient(app)
        self.addCleanup(client.close)
        credentials = {"username": username, "password": "temporary-check"}
        self.assertEqual(client.post(f"{self.api}/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(f"{self.api}/login", json=credentials).status_code, 204)
        return client

    def test_study_updates_course_and_time_and_confirmation_is_versioned(self) -> None:
        chat = f"{self.api}/chat/study/threads"
        thread = f"{chat}/{self.client.post(chat).json()['id']}"
        plan = CoursePlan(course="数据库原理", topic="索引", scope="topic", preferred="graph",
                          objectives=["理解索引"], outline=["结构", "查询计划"], learner_focus="从例子开始", example="图书检索")
        quote = "以后我每次学习30分钟"
        with patch("app.course_resources.request_json", side_effect=[
            StudyDecision(action="resources", reply="开始学习索引。", plan=plan),
            StudyDecision(action="answer", reply="可以更新常规学习时间。",
                          profile_suggestion=SuggestionDraft(field="learning_time", value="30 分钟", quote=quote)),
        ]) as model:
            first = self.client.post(thread + "/turns", data={"request_id": str(uuid4()), "message": "带我学数据库索引"})
            self.assertEqual(first.status_code, 200, first.text)
            bundle = first.json()["messages"][-1]["resources"]["id"]
            second = self.client.post(thread + "/turns", data={"request_id": str(uuid4()), "message": quote})
            self.assertEqual(second.status_code, 200, second.text)
            self.assertEqual(model.await_args.args[1]["learner"]["relevant_activity"][0]["subject"], "数据库原理")
        suggestion = second.json()["messages"][-1]["profile_suggestion"]
        self.assertEqual(suggestion["before"], "未设置")
        self.assertEqual(suggestion["after"], "每次 30 分钟")
        proposals = f"{self.api}/profile-suggestions/{suggestion['id']}"
        stranger = self.login("other-learner")
        self.assertEqual(stranger.post(proposals, json={"action": "accept"}).status_code, 404)
        self.assertEqual(self.client.post(proposals, json={"action": "accept"}).json()["status"], "accepted")
        self.assertEqual(self.client.post(proposals, json={"action": "accept"}).json()["status"], "accepted")
        self.assertEqual(self.client.get(thread).json()["messages"][-1]["profile_suggestion"]["status"], "accepted")
        self.assertEqual(self.client.get(f"{self.api}/me").json()["interview"]["profile"]["learning_time"]["minutes"], 30)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT current_version FROM learner_profiles WHERE user_id = :user"),
                                               {"user": self.user}), 3)

        activity = f"{self.api}/profile-activity"
        self.assertEqual(stranger.post(f"{activity}/sessions/{bundle}").status_code, 404)
        views = [self.client.post(f"{activity}/sessions/{bundle}").json()["id"] for _ in range(2)]
        for view in views:
            with self.engine.begin() as connection:
                connection.execute(text("""
                    UPDATE study_activity_sessions SET last_seen_at = clock_timestamp() - interval '16 seconds'
                    WHERE id = :id
                """), {"id": UUID(view)})
            self.assertEqual(self.client.post(f"{activity}/sessions/{view}/heartbeat", json={"sequence": 1}).status_code, 204)
            self.assertEqual(self.client.post(f"{activity}/sessions/{view}/heartbeat", json={"sequence": 1}).status_code, 204)
        with self.engine.begin() as connection:
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM study_activity_intervals")), 2)
            connection.execute(text("""
                UPDATE study_activity_intervals
                SET started_at = date_trunc('minute', now()) - interval '90 seconds',
                    ended_at = date_trunc('minute', now()) - interval '75 seconds'
            """))
        observed = self.client.get(activity, params={"timezone": "Asia/Shanghai"}).json()
        self.assertEqual(observed["seconds_7d"], 15)
        self.assertEqual(observed["courses"][0]["key"], "数据库")
        self.assertEqual(observed["courses"][0]["topics"][0]["topic"], "索引")
        self.client.post(f"{activity}/choices/{bundle}", json={"kind": "graph"}).raise_for_status()
        self.assertEqual(self.client.get(activity).json()["choices"], {})
        with self.engine.begin() as connection:
            connection.execute(text("""
                UPDATE generation_job_items SET status = 'succeeded'
                WHERE job_id = :bundle AND resource_type IN ('graph', 'handout')
            """), {"bundle": UUID(bundle)})
        for kind in ["graph", "handout"]:
            self.client.post(f"{activity}/choices/{bundle}", json={"kind": kind}).raise_for_status()
        self.assertEqual(self.client.get(activity).json()["choices"], {"graph": 1})
        correction = f"{activity}/courses/{bundle}"
        self.assertEqual(stranger.put(correction, json={"subject": "存储系统"}).status_code, 404)
        updated = self.client.put(correction, json={"subject": "存储系统"}).raise_for_status().json()
        self.assertEqual(updated["courses"][0]["subject"], "存储系统")
        self.assertEqual(updated["courses"][0]["seconds"], 15)
        profile = self.client.get(f"{self.api}/me").json()["interview"]["profile"]
        self.assertEqual([item["subject"] for item in profile["knowledge_base"]], ["存储系统"])

    def test_custom_chat_updates_course_mastery_and_only_retains_five_reviewed_goals(self) -> None:
        agent = self.client.post(f"{self.api}/custom-agents", json={
            "name": "可持续性智能体", "role_prompt": "讨论学生提出的话题。",
        }).raise_for_status().json()
        params = {"agent_id": agent["id"]}
        threads = f"{self.api}/chat/custom/threads"
        thread_id = self.client.post(threads, params=params).raise_for_status().json()["id"]
        turns = f"{threads}/{thread_id}/turns"

        def send(message: str):
            return self.client.post(turns, params=params, data={"request_id": str(uuid4()), "message": message})

        first = "请讲讲计算机组成原理里的高速缓存"
        explanation = "缓存命中时直接从缓存读取数据，未命中时需要访问下一层存储"
        first_observation = ChatObservation(course=CourseObservation(
            subject="计算机组成原理", topic="高速缓存", quote=first,
        ))
        evaluated = ChatObservation(course=CourseObservation(subject="计组", topic="高速缓存", quote=explanation),
                                    mastery=MasteryObservation(topic="高速缓存", status="basic",
                                                              reason="能区分命中与未命中的访问路径。", quote=explanation))
        concerns = ["复习时间不足", "动态规划状态定义不清楚", "递归边界难判断", "排序稳定性容易混淆", "哈希冲突处理不熟练"]
        statements = [f"我目前的困难是{label}" for label in concerns]
        concern_results = [ChatObservation(difficulties=[DifficultyObservation(label=label, kind="difficulty", quote=quote)])
                           for label, quote in zip(concerns, statements, strict=True)]
        projects = ["数据可视化项目", "课程检索项目", "智能答疑项目", "实验追踪项目", "课程报告项目"]
        project_messages = [f"我这学期计划完成{target}" for target in projects]
        project_results = [ChatObservation(goals=[GoalDraft(kind="project", target=target, quote=quote)])
                           for target, quote in zip(projects, project_messages, strict=True)]
        with (
            patch("app.learning_chat.router.generate_reply", return_value="可以继续讨论这个知识点。"),
            patch("app.profile_demo.chat_evidence.request_json", side_effect=[
                first_observation, evaluated, *concern_results, ChatObservation(),
                *project_results, ChatObservation(), ChatObservation(), ChatObservation(), ChatObservation(),
            ]),
            patch("app.profile_demo.goal_evidence.request_json", return_value=ReviewedGoals(accepted=[0])),
        ):
            response = send(first).raise_for_status().json()
            self.assertTrue(response["messages"][-1]["profile_updated"])
            snapshot = self.client.get(f"{self.api}/me").raise_for_status().json()["interview"]["profile"]
            self.assertEqual(snapshot["knowledge_base"][0]["subject"], "计算机组成原理")
            self.assertEqual(snapshot["knowledge_base"][0]["topic_assessments"], [])
            send(explanation).raise_for_status()
            for statement in statements:
                send(statement).raise_for_status()
            send("我的室友在备考蓝桥杯").raise_for_status()
            for statement in project_messages:
                send(statement).raise_for_status()
            send("我正在备考蓝桥杯").raise_for_status()
            send("我最近在准备科研论文").raise_for_status()
            send("如果我要备考蓝桥杯，应该怎么安排？").raise_for_status()
            send("我最近也在准备蓝桥杯").raise_for_status()

        snapshot = self.client.get(f"{self.api}/me").raise_for_status().json()["interview"]["profile"]
        self.assertEqual(len(snapshot["knowledge_base"]), 1)
        topic = snapshot["knowledge_base"][0]["topic_assessments"][0]
        self.assertEqual((topic["topic"], topic["status"], topic["quote"]), ("高速缓存", "basic", explanation))
        active = snapshot["learning_difficulties"]["current"]
        self.assertEqual([item["label"] for item in active], list(reversed(concerns)))
        goals = snapshot["learning_goals"]["recent"]
        self.assertEqual([item["label"] for item in goals], ["备考蓝桥杯", "准备科研论文",
                                                             *(f"完成{project}" for project in reversed(projects[2:]))])
        self.assertIn("准备蓝桥杯", goals[0]["quote"])
        self.assertTrue(all(item["samples"] == 0 for item in self.client.get(f"{self.api}/assessment").json()["axes"]))

    def test_existing_course_and_preparation_messages_are_backfilled_once(self) -> None:
        threads = f"{self.api}/chat/study/threads"
        thread_id = UUID(self.client.post(threads).raise_for_status().json()["id"])
        with self.engine.begin() as connection:
            for question in ["我想学习一下计算机组成原理", "我现在在备考蓝桥杯"]:
                connection.execute(text("""
                    INSERT INTO learning_messages (conversation_id, request_id, role, content)
                    VALUES (:thread, :req, 'user', :question), (:thread, :req, 'assistant', '我们从这里开始。')
                """), {"thread": thread_id, "req": uuid4(), "question": question})
        first = self.client.get(f"{self.api}/me").raise_for_status().json()
        self.assertEqual(self.client.get(f"{self.api}/me").json(), first)
        profile = first["interview"]["profile"]
        self.assertEqual(profile["knowledge_base"][0]["subject"], "计算机组成原理")
        self.assertEqual(profile["learning_goals"]["recent"][0]["label"], "备考蓝桥杯")
        self.assertEqual(profile["learning_difficulties"]["current"], [])
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT current_version FROM learner_profiles WHERE user_id = :user"),
                                               {"user": self.user}), 2)

    def test_three_distinct_turns_and_completed_resource_update_course_tag(self) -> None:
        threads = f"{self.api}/chat/study/threads"
        thread = f"{threads}/{self.client.post(threads).raise_for_status().json()['id']}"
        plan = CoursePlan(course="计算机组成原理", topic="高速缓存", scope="topic", preferred="graph",
                          objectives=["理解缓存"], outline=["命中率", "访问延迟"], learner_focus="从例子开始", example="访存")
        decisions = [
            StudyDecision(action="resources", reply="开始学习高速缓存。", plan=plan),
            *(StudyDecision(action="answer", reply="继续说明。", profile_observation=ChatObservation(
                course=CourseObservation(subject="计组", topic="高速缓存", quote=message)
            )) for message in ["请解释缓存命中率", "请说明平均访问时间"]),
        ]
        with patch("app.course_resources.request_json", side_effect=decisions):
            for index, message in enumerate(["我想学计算机组成原理的高速缓存", "请解释缓存命中率", "请说明平均访问时间"]):
                response = self.client.post(thread + "/turns", data={"request_id": str(uuid4()), "message": message})
                if index == 0:
                    bundle = response.raise_for_status().json()["messages"][-1]["resources"]["id"]
                else:
                    response.raise_for_status()
        profile = f"{self.api}/me"
        before = self.client.get(profile).raise_for_status().json()["interview"]["profile"]["knowledge_base"][0]
        self.assertEqual(before["mastery"]["level"], "entry")
        activity = f"{self.api}/profile-activity"
        completion = f"{activity}/completions/{bundle}"
        self.assertEqual(self.client.post(completion, json={"kind": "graph"}).status_code, 404)
        with self.engine.begin() as connection:
            connection.execute(text("""
                UPDATE generation_job_items SET status = 'succeeded' WHERE job_id = :bundle AND resource_type = 'graph'
            """), {"bundle": UUID(bundle)})
        self.assertEqual(self.client.post(completion, json={"kind": "graph"}).status_code, 409)
        other = self.login("unrelated-reviewer")
        self.assertEqual(other.post(completion, json={"kind": "graph"}).status_code, 404)
        session = self.client.post(f"{activity}/sessions/{bundle}", json={"kind": "graph"}).raise_for_status().json()["id"]
        with self.engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO study_activity_intervals (session_id, sequence, started_at, ended_at)
                VALUES (:session, 1, now() - interval '40 seconds', now() - interval '25 seconds'),
                       (:session, 2, now() - interval '25 seconds', now() - interval '10 seconds')
            """), {"session": UUID(session)})
        for _ in range(2):
            self.client.post(completion, json={"kind": "graph"}).raise_for_status()
        result = self.client.get(profile).raise_for_status().json()["interview"]["profile"]["knowledge_base"][0]
        self.assertEqual(result["mastery"], {"level": "basic", "basis": "learning_activity", "rounds": 3,
                                               "completed_resources": 1, "demonstrated_topics": 0})

    def test_rule_sources_update_each_of_the_six_axes(self) -> None:
        practice = f"{self.api}/practice/items"
        for item, option in [("ds-bfs", 1), ("ds-dfs", 2), ("ds-stack", 0), ("ds-queue", 0), ("ds-route", 1), ("ds-brackets", 2),
                             ("ds-ring-reason", 0), ("ds-weighted-variant", 1), ("ds-urgent-variant", 0)]:
            response = self.client.post(f"{practice}/{item}/answer", json={"option": option})
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get(practice, params={"axis": "retention"}).json(), [])
        self.assertEqual(self.client.post(f"{practice}/ds-review-levels/answer", json={"option": 1}).status_code, 409)
        with self.engine.begin() as connection:
            connection.execute(text("""
                UPDATE learning_attempts SET evaluated_at = now() - interval '3 days'
                WHERE assessment_axis = 'concept_understanding'
            """))
        self.assertEqual(len(self.client.get(practice, params={"axis": "retention"}).json()), 2)
        for item, option in [("ds-review-levels", 1), ("ds-review-queue", 0)]:
            self.assertEqual(self.client.post(f"{practice}/{item}/answer", json={"option": option}).status_code, 200)
        problem = Problem("练习", "数组", 1, "返回整数加一", "def solve(n):\n    pass\n",
                          (Case((1,), 2),), ("n",), "python", "https://example.com")
        with patch("app.algorithm_agent.router.practice_problem", return_value=(problem, {}, {})):
            for item in ["qa-first", "qa-second"]:
                url = f"{self.api}/algorithm/problems/{item}/submissions"
                response = self.client.post(url, json={"code": "def solve(n):\n    return n + 1", "assess": True})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertTrue(response.json()["assessment_recorded"])
                self.assertFalse(self.client.post(url, json={"code": "def solve(n):\n    return 0", "assess": True}).json()["assessment_recorded"])
        tasks = f"{self.api}/plan-checklist"
        due_on = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
        for i in range(3):
            task = self.client.post(tasks, json={"title": f"练习 {i}", "due_on": due_on,
                                                "assessed": True, "timezone": "Asia/Shanghai"})
            self.assertEqual(task.status_code, 201, task.text)
            if i < 2:
                self.assertEqual(self.client.patch(f"{tasks}/{task.json()['id']}", json={"completed": True}).status_code, 200)
        with self.engine.begin() as connection:
            connection.execute(text("""
                UPDATE checklist_assessment_steps SET confirmed_at = now() - interval '2 days',
                    due_at = now() - interval '1 hour',
                    completed_at = CASE WHEN completed_at IS NOT NULL THEN now() - interval '2 hours' END
            """))
        assessment = f"{self.api}/assessment"
        scores = {item["axis"]: item for item in self.client.get(assessment).json()["axes"]}
        self.assertTrue(all(item["status"] == "assessed" for item in scores.values()), scores)
        self.assertEqual(scores["plan_execution"]["score"], 67)
        self.assertEqual(scores["practical_application"]["score"], 100)
        filtered = {item["axis"]: item for item in self.client.get(assessment, params={"course": "数据结构"}).json()["axes"]}
        self.assertEqual(filtered["practical_application"]["samples"], 0)
        self.assertEqual(filtered["concept_understanding"]["samples"], 4)
        courses = self.client.get(f"{self.api}/profile-activity").raise_for_status().json()["courses"]
        self.assertIn("把最近入队的元素先取出", next(course for course in courses if course["key"] == "数据结构")["repeated_errors"])

    def test_time_suggestion_requires_long_term_source(self) -> None:
        draft = SuggestionDraft(field="learning_time", value="30 分钟", quote="今天我只能学30分钟")
        self.assertIsNone(validate_draft(draft, "今天我只能学30分钟"))
        draft = draft.model_copy(update={"quote": "以后我每次学30分钟"})
        self.assertIsNone(validate_draft(draft, "我不想以后我每次学30分钟"))
