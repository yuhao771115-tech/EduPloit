from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.profile_demo.models import FoundationOption, GeneratedProfile, NextTurn, Option, Profile, ProfileResult, Question, Turn
from app.profile_demo.qwen import generate_profile, grounded_profile, next_question
from app.profile_demo.router import interviews
from app.settings import Settings


def question(prompt: str, *labels: str, dimension="academic_background") -> Question:
    return Question(
        id=uuid4(),
        dimension=dimension,
        message="我们聊聊你的学习情况。",
        prompt=prompt,
        options=[Option(id=str(index), label=label) for index, label in enumerate(labels, start=1)],
        multiple=False,
    )


class ProfileDemoTests(TestCase):
    base = "/api/profile-demo/sessions"

    def setUp(self) -> None:
        interviews.clear()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.addCleanup(interviews.clear)

    def start(self) -> dict:
        response = self.client.post(self.base)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def send(self, state: dict, **answer):
        return self.client.post(
            f"{self.base}/{state['id']}/answers",
            json={"question_id": state["question"]["id"], **answer},
        )

    def test_model_drives_questions_and_final_profile_without_database(self) -> None:
        first = question("你现在读几年级？", "大二", "大三")
        followup = question("有哪些课程基础想让我了解？", "数据结构", "数据库", dimension="knowledge_base")
        generated = ProfileResult.model_validate({
            "academic_background": {"year": "大二"},
            "knowledge_base": [{"subject": "数据库", "studied_topics": ["SQL 查询"]}],
        })
        with (
            patch("app.main.get_engine") as database,
            patch("app.profile_demo.router.next_question", side_effect=[first, followup, None]) as next_turn,
            patch("app.profile_demo.router.generate_profile", return_value=generated) as finish,
        ):
            state = self.start()
            self.assertEqual(state["question"]["prompt"], first.prompt)
            answered = self.send(state, option_ids=["1"])
            self.assertEqual(answered.status_code, 200, answered.text)
            self.assertEqual(answered.json()["question"]["prompt"], followup.prompt)
            self.assertEqual(next_turn.await_args.args[0][0].selected, ["大二"])
            completed = self.send(answered.json(), text="我学过数据库 SQL 查询。")
            self.assertEqual(completed.status_code, 200, completed.text)
            state = completed.json()
            self.assertIsNone(state["question"])
            self.assertEqual(state["profile"]["academic_background"]["year"], "大二")
            self.assertEqual(state["profile"]["knowledge_base"][0]["subject"], "数据库")
            self.assertEqual([turn.text for turn in finish.await_args.args[0]], ["", "我学过数据库 SQL 查询。"])
            database.assert_not_called()

    def test_early_finish_uses_existing_answers_and_restart_is_empty(self) -> None:
        first = question("你现在读几年级？", "大二", "大三")
        followup = question("你平时喜欢什么材料？", "图解", "短文", dimension="resource_preferences")
        with (
            patch("app.profile_demo.router.next_question", side_effect=[first, followup, first]),
            patch("app.profile_demo.router.generate_profile", return_value=ProfileResult()) as generate,
        ):
            state = self.start()
            self.assertEqual(self.send(state, option_ids=["stale"]).status_code, 422)
            response = self.send(state, text="我是大二。")
            self.assertEqual(response.status_code, 200, response.text)
            result = self.client.post(f"{self.base}/{state['id']}/finish")
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(generate.await_args.args[0][0].text, "我是大二。")
            self.assertEqual(result.json()["profile"]["schema_version"], 1)
            fresh = self.start()
            self.assertNotEqual(state["id"], fresh["id"])
            self.assertEqual(fresh["history"], [])

    def test_failed_followup_can_retry_same_answer(self) -> None:
        first = question("你现在读几年级？", "大二", "大三")
        followup = question("你想补哪方面？", "专业基础", "准备竞赛", dimension="learning_goals")
        with patch("app.profile_demo.router.next_question", side_effect=[first, HTTPException(502, "重试"), followup]):
            state = self.start()
            rejected = self.send(state, option_ids=["1"])
            self.assertEqual(rejected.status_code, 502)
            accepted = self.send(state, option_ids=["1"])
            self.assertEqual(accepted.status_code, 200, accepted.text)
            self.assertEqual(len(accepted.json()["history"]), 1)

    def test_saves_and_clears_academic_background_in_the_completed_session(self) -> None:
        opening = question("你读什么专业？", "软件工程", "计算机科学与技术")
        generated = ProfileResult.model_validate({
            "academic_background": {"major": "软件工程", "tools": "VS Code"},
            "evidence": [{"turn": 1, "quote": "软件工程", "dimension": "academic_background"}],
        })
        with (
            patch("app.profile_demo.router.next_question", side_effect=[opening, None]),
            patch("app.profile_demo.router.generate_profile", return_value=generated) as generate,
        ):
            state = self.start()
            path = f"{self.base}/{state['id']}/profile/academic-background"
            edit = {"major": "计算机科学与技术", "year": " 大三 ", "tools": None}
            self.assertEqual(self.client.put(path, json=edit).status_code, 409)
            self.assertEqual(self.send(state, option_ids=["1"]).status_code, 200)

            saved = self.client.put(path, json=edit)
            self.assertEqual(saved.status_code, 200, saved.text)
            saved_profile = saved.json()["profile"]
            self.assertEqual(saved_profile["academic_background"], {**edit, "year": "大三"})
            self.assertEqual(saved_profile["evidence"], generated.model_dump()["evidence"])
            self.assertEqual(self.client.put(path, json={**edit, "year": " "}).status_code, 422)
            self.assertEqual(self.client.post(f"{self.base}/{state['id']}/finish").json()["profile"], saved_profile)
            generate.assert_awaited_once()

    def test_missing_key_is_actionable(self) -> None:
        with patch("app.profile_demo.qwen.get_settings", return_value=SimpleNamespace(dashscope_api_key=None)):
            response = self.client.post(self.base)
        self.assertEqual(response.status_code, 503)
        self.assertIn(".env", response.json()["detail"])

    def test_assistant_text_and_unselected_options_are_not_evidence(self) -> None:
        turn = Turn(
            question=question("你偏好科研案例吗？", "科研案例", "生活场景", dimension="application_interests"),
            selected=["生活场景"],
            text="我是大二。",
            skipped=False,
        )
        generated = GeneratedProfile.model_validate({
            "profile": Profile.model_validate({
                "academic_background": {"year": "大二"},
                "application_interests": {"themes": ["科研案例"]},
            }),
            "evidence": [
                {"dimension": "academic_background", "turn": 1, "quote": "大二"},
                {"dimension": "application_interests", "turn": 1, "quote": "科研案例"},
            ],
        })
        profile = grounded_profile(generated, [turn])
        self.assertEqual(profile.academic_background.year, "大二")
        self.assertEqual(profile.application_interests.themes, [])
        self.assertEqual(len(profile.evidence), 1)

    def test_only_course_names_and_clock_slots_do_not_become_foundation_or_budget(self) -> None:
        history = [
            Turn(
                question=question("哪些课程基础最扎实？", "操作系统", "数据库原理", dimension="knowledge_base"),
                selected=["操作系统"],
                text="",
                skipped=False,
            ),
            Turn(
                question=question("什么时段适合学习？", "早上（8–12点）", "下午（14–17点）", dimension="learning_time"),
                selected=["早上（8–12点）", "下午（14–17点）"],
                text="",
                skipped=False,
            ),
        ]
        generated = GeneratedProfile.model_validate({
            "profile": {
                "knowledge_base": [{"subject": "操作系统"}],
                "learning_time": {"minutes": 240, "period": "每天"},
            },
            "evidence": [
                {"dimension": "knowledge_base", "turn": 1, "quote": "操作系统"},
                {"dimension": "learning_time", "turn": 2, "quote": "早上（8–12点）"},
            ],
        })
        profile = grounded_profile(generated, history)
        self.assertEqual(profile.knowledge_base, [])
        self.assertIsNone(profile.learning_time.minutes)
        self.assertEqual(profile.evidence, [])

    def test_keeps_course_gap_with_scope_and_regular_duration_with_evidence(self) -> None:
        history = [
            Turn(
                question=question("你最近想补哪门课？", "算法设计与分析", "操作系统", dimension="learning_goals"),
                selected=["算法设计与分析"],
                text="",
                skipped=False,
            ),
            Turn(
                question=question(
                    "算法设计与分析有哪些知识点卡住了？", "复杂度分析", "动态规划",
                    dimension="learning_difficulties",
                ),
                selected=["复杂度分析"],
                text="能写出循环，但不会推导时间复杂度。",
                skipped=False,
            ),
            Turn(
                question=question("通常一次能投入多久？", "15 分钟", "30 分钟", dimension="learning_time"),
                selected=["30 分钟"],
                text="",
                skipped=False,
            ),
        ]
        generated = GeneratedProfile.model_validate({
            "profile": {
                "learning_difficulties": {"course_gaps": [
                    {
                        "subject": subject,
                        "topic": "复杂度分析",
                        "blocker": "不会推导时间复杂度",
                        "evidence": {"turn": 2, "quote": "不会推导时间复杂度"},
                    }
                    for subject in ["算法设计与分析", "操作系统"]
                ]},
                "learning_time": {"minutes": 30, "period": "每次"},
            },
            "evidence": [{"dimension": "learning_time", "turn": 3, "quote": "30 分钟"}],
        })
        profile = grounded_profile(generated, history)
        self.assertEqual([gap.subject for gap in profile.learning_difficulties.course_gaps], ["算法设计与分析"])
        self.assertEqual(profile.learning_time.minutes, 30)
        self.assertEqual(len(profile.evidence), 2)

    def test_current_courses_remain_separate_from_general_interests_and_preferences(self) -> None:
        history = [
            Turn(
                question=question("目前希望补哪些课程？", "数据结构与算法", "操作系统", dimension="learning_goals"),
                selected=["数据结构与算法", "操作系统"],
                text="也想补专业基础。",
                skipped=False,
            ),
            Turn(
                question=question("平时希望先用哪类资源？", "图解", "短文", dimension="resource_preferences"),
                selected=["图解"],
                text="这门课希望看带注释代码。",
                skipped=False,
            ),
            Turn(
                question=question("平时对哪些应用方向感兴趣？", "教育科技", "真实项目", dimension="application_interests"),
                selected=[],
                text="我长期对教育科技感兴趣。这次想用游戏AI寻路学图。",
                skipped=False,
            ),
        ]
        generated = GeneratedProfile.model_validate({
            "profile": {
                "learning_goals": {
                    "current_courses": ["数据结构与算法", "操作系统", "数据库"],
                    "selected": ["补专业基础", "数据结构与算法"],
                    "priority": "数据结构与算法",
                },
                "resource_preferences": {"formats": ["图解", "带注释代码"]},
                "application_interests": {"themes": ["教育科技", "游戏AI寻路"]},
            },
            "evidence": [
                {"dimension": "learning_goals", "turn": 1, "quote": quote}
                for quote in ["数据结构与算法", "操作系统", "补专业基础"]
            ] + [
                {"dimension": "resource_preferences", "turn": 2, "quote": "图解"},
                {"dimension": "resource_preferences", "turn": 2, "quote": "带注释代码"},
                {
                    "dimension": "application_interests",
                    "turn": 3,
                    "quote": "我长期对教育科技感兴趣。这次想用游戏AI寻路学图",
                },
                {"dimension": "application_interests", "turn": 3, "quote": "游戏AI寻路"},
            ],
        })
        profile = grounded_profile(generated, history)
        self.assertEqual(profile.learning_goals.current_courses, ["数据结构与算法", "操作系统"])
        self.assertEqual(profile.learning_goals.selected, ["补专业基础"])
        self.assertIsNone(profile.learning_goals.priority)
        self.assertEqual(profile.application_interests.themes, ["教育科技"])
        self.assertEqual(profile.resource_preferences.formats, ["图解"])

    def test_short_interest_quote_resolves_against_the_right_sentence(self) -> None:
        history = [Turn(
            question=question("平时对哪些应用方向感兴趣？", "教育科技", "真实项目", dimension="application_interests"),
            selected=[],
            text="我长期对教育科技感兴趣。这次想用游戏AI寻路学图。",
            skipped=False,
        )]
        result = GeneratedProfile.model_validate({
            "profile": {"application_interests": {"themes": ["教育科技", "游戏AI寻路"]}},
            "evidence": [
                {"dimension": "application_interests", "turn": 1, "quote": quote}
                for quote in ["教育科技", "游戏AI寻路"]
            ],
        })
        self.assertEqual(grounded_profile(result, history).application_interests.themes, ["教育科技"])

    def test_only_selected_options_restore_omitted_goals_and_knowledge(self) -> None:
        goals = question("近期想提升什么？", dimension="learning_goals")
        goals.options = [
            Option(id="1", label="人工智能/机器学习入门", goal_type="goal"),
            Option(id="2", label="数据库原理", goal_type="course"),
        ]
        knowledge = question("哪些课程和进度符合你的情况？", dimension="knowledge_base")
        foundation = FoundationOption(subject="数据结构", stage="学过基础")
        other = FoundationOption(subject="数据库原理", stage="做过练习")
        knowledge.options = [
            Option(id="1", label=foundation.label, foundation=foundation),
            Option(id="2", label=other.label, foundation=other),
        ]
        history = [
            Turn(question=goals, selected=["人工智能/机器学习入门"], text="", skipped=False),
            Turn(question=knowledge, selected=[foundation.label], text="", skipped=False),
        ]
        result = grounded_profile(GeneratedProfile(profile=Profile(), evidence=[]), history)
        self.assertEqual(result.learning_goals.selected, ["人工智能/机器学习入门"])
        self.assertEqual(result.learning_goals.current_courses, [])
        self.assertIsNone(result.learning_goals.priority)
        self.assertEqual([(course.subject, course.stage) for course in result.knowledge_base], [("数据结构", "学过基础")])
        self.assertEqual(result.knowledge_base[0].self_reported_level, "basic")
        self.assertEqual(result.knowledge_base[0].studied_topics, [])
        self.assertEqual({item.quote for item in result.evidence}, {"人工智能/机器学习入门", foundation.label})

    def test_course_progress_and_self_reported_level_are_grounded_separately(self) -> None:
        mastered = "我已经学完了数据结构的课程，算是掌握"
        completed = "数据库也学完了，但我还没掌握"
        history = [Turn(
            question=question("不同课程学到什么程度了？", dimension="knowledge_base"),
            selected=[], text=f"{mastered}。{completed}。", skipped=False,
        )]
        draft = GeneratedProfile.model_validate({
            "profile": {"knowledge_base": [
                {"subject": "数据结构", "stage": "已学完课程", "self_reported_level": "proficient"},
                {"subject": "数据库", "stage": "已学完课程"},
                {"subject": "操作系统", "self_reported_level": "advanced"},
            ]},
            "evidence": [
                {"dimension": "knowledge_base", "turn": 1, "quote": text}
                for text in (mastered, completed, "操作系统已经掌握")
            ],
        })

        result = grounded_profile(draft, history)
        self.assertEqual(
            [(item.subject, item.stage, item.self_reported_level) for item in result.knowledge_base],
            [("数据结构", "已学完课程", "proficient"), ("数据库", "已学完课程", None)],
        )
        self.assertEqual({item.quote for item in result.evidence}, {mastered, completed})

    def test_goal_option_does_not_override_later_free_text_revision(self) -> None:
        goals = question("近期想补哪些课程？", dimension="learning_goals")
        goals.options = [Option(id="1", label="数据结构", goal_type="course")]
        revision = "把数据结构换成数据库原理"
        history = [
            Turn(question=goals, selected=["数据结构"], text="", skipped=False),
            Turn(question=question("平时有什么困难？", dimension="learning_difficulties"), selected=[], text=revision, skipped=False),
        ]
        result = grounded_profile(GeneratedProfile.model_validate({
            "profile": {"learning_goals": {"current_courses": ["数据库原理"]}},
            "evidence": [{"dimension": "learning_goals", "turn": 2, "quote": revision}],
        }), history)
        self.assertEqual(result.learning_goals.current_courses, ["数据库原理"])

    def test_recent_goals_cap_counts_courses_and_directions_after_merging_choices(self) -> None:
        courses = ["数据结构", "操作系统", "数据库", "计算机网络", "高等数学"]
        opening = question("你读什么专业？", "软件工程", "计算机科学与技术")
        goals = question("近期想学什么？", dimension="learning_goals")
        goals.options = [Option(id=str(index), label=name, goal_type="course") for index, name in enumerate(courses)]
        priority = "软件工程。近期优先备战算法竞赛，也想了解科研入门。"
        history = [
            Turn(question=opening, selected=[], text=priority, skipped=False),
            Turn(question=goals, selected=courses, text="", skipped=False),
        ]
        draft = GeneratedProfile.model_validate({
            "profile": {"learning_goals": {"selected": ["算法竞赛"], "priority": "算法竞赛", "other": "科研入门"}},
            "evidence": [{"dimension": "learning_goals", "turn": 1, "quote": priority}],
        })

        result = grounded_profile(draft, history).learning_goals
        self.assertEqual(result.current_courses, courses[:4])
        self.assertEqual(result.selected, ["算法竞赛"])
        self.assertEqual(result.priority, "算法竞赛")
        self.assertIsNone(result.other)


def model_question(dimension: str, prompt: str, *options: str) -> NextTurn:
    if dimension == "learning_goals":
        choices = [{"label": label, "goal_type": "course"} for label in options]
    elif dimension == "knowledge_base":
        choices = [{"subject": label, "stage": "学过基础"} for label in options]
    else:
        choices = list(options)
    return NextTurn.model_validate({
        "question": {"dimension": dimension, "prompt": prompt, "options": choices, "multiple": False},
    })


class ProfileGenerationTests(IsolatedAsyncioTestCase):
    async def test_retries_invalid_or_truncated_profile_without_losing_answers(self) -> None:
        opening = question("你读什么专业？", "软件工程", "计算机科学与技术")
        history = [Turn(question=opening, selected=["软件工程"], text="", skipped=False)]
        valid = GeneratedProfile.model_validate({
            "profile": {"academic_background": {"major": "软件工程"}},
            "evidence": [{"dimension": "academic_background", "turn": 1, "quote": "软件工程"}],
        }).model_dump_json()

        def reply(content: str, reason: str) -> SimpleNamespace:
            return SimpleNamespace(choices=[SimpleNamespace(
                finish_reason=reason, message=SimpleNamespace(content=content),
            )])

        for content, reason, hint, retry_budget in (
            ('{"profile":{},"private-field":"private-value"}', "stop", "evidence (missing)", 2400),
            (valid, "length", "输出超过长度上限", 4800),
        ):
            with (
                self.subTest(reason=reason),
                patch("app.profile_demo.qwen.get_settings", return_value=Settings(dashscope_api_key="test-key")),
                patch("app.profile_demo.qwen.AsyncOpenAI") as client,
                self.assertLogs("app.profile_demo.qwen", level="WARNING") as logs,
            ):
                completions = client.return_value.__aenter__.return_value.chat.completions
                completions.create = AsyncMock(side_effect=[reply(content, reason), reply(valid, "stop")])
                profile = await generate_profile(history)
                self.assertEqual(profile.academic_background.major, "软件工程")
                self.assertEqual(profile.evidence[0].quote, "软件工程")
                first, retry = (call.kwargs for call in completions.create.await_args_list)
                self.assertEqual(retry["messages"][1], first["messages"][1])
                self.assertIn(hint, retry["messages"][0]["content"])
                self.assertEqual(retry["max_tokens"], retry_budget)
                self.assertNotIn("private-field", logs.output[0])
                self.assertNotIn("private-value", logs.output[0])


class QuestionPolicyTests(IsolatedAsyncioTestCase):
    async def test_knowledge_question_retries_plain_course_labels(self) -> None:
        history = [Turn(
            question=question("你读什么专业？", "计算机科学与技术", "金融学"),
            selected=["计算机科学与技术"],
            text="",
            skipped=False,
        )]
        vague = NextTurn.model_validate({
            "question": {
                "dimension": "knowledge_base",
                "prompt": "你最近学过哪些课程或方向？",
                "options": ["数据结构（线性表/栈队列/树/图）", "数据库原理"],
                "multiple": True,
            },
        })
        with patch("app.profile_demo.qwen.request_json", side_effect=[
            vague,
            model_question("knowledge_base", "哪些课程和进度符合你的情况？", "数据结构", "数据库原理"),
        ]) as model:
            following = await next_question(history, 7)
        self.assertEqual(model.await_count, 2)
        self.assertEqual(following.options[0].label, "数据结构 · 学过基础")
        self.assertEqual(following.options[0].foundation.stage, "学过基础")

    async def test_retries_strength_question_and_allows_gap_wording(self) -> None:
        history = [Turn(
            question=question("你读什么专业？", "软件工程", "金融学"),
            selected=["软件工程"],
            text="大三",
            skipped=False,
        )]
        with patch("app.profile_demo.qwen.request_json", side_effect=[
            model_question("knowledge_base", "在你最近学的几门课里，哪一门你觉得基础最扎实？", "操作系统", "数据结构"),
            model_question("learning_goals", "哪门课的基础还不够扎实，你想先补一下？", "操作系统", "数据结构"),
        ]) as model:
            following = await next_question(history, 7)
        self.assertEqual(model.await_count, 2)
        self.assertEqual(following.dimension, "learning_goals")
        self.assertIn("不够扎实", following.prompt)
        self.assertTrue(following.multiple)

    async def test_retries_reworded_dimension_and_clock_slot_question(self) -> None:
        history = [Turn(
            question=question("最近最想补哪门课？", "算法设计与分析", "操作系统", dimension="learning_goals"),
            selected=["算法设计与分析"],
            text="",
            skipped=False,
        )]
        with patch("app.profile_demo.qwen.request_json", side_effect=[
            model_question("learning_goals", "除此之外还想学哪一门？", "数据库原理", "数据结构"),
            model_question("learning_difficulties", "平时学习不同课程时经常遇到哪些困难？", "理解原理", "动手实现"),
        ]):
            following = await next_question(history, 7)
        self.assertEqual(following.dimension, "learning_difficulties")
        with patch("app.profile_demo.qwen.request_json", side_effect=[
            model_question("learning_time", "你在哪个时段适合学习？", "早上（8–12点）", "下午（14–17点）"),
            model_question("learning_time", "平时一次能安排多久？", "15 分钟", "30 分钟"),
        ]):
            following = await next_question(history, 7)
        self.assertEqual([option.label for option in following.options], ["15 分钟", "30 分钟"])

    async def test_course_goal_is_hidden_from_question_writer_and_topic_question_is_rejected(self) -> None:
        history = [Turn(
            question=question("目前希望补哪些课程？", "数据结构与算法", "操作系统", dimension="learning_goals"),
            selected=["数据结构与算法"],
            text="图的遍历和最短路径。",
            skipped=False,
        )]
        with patch("app.profile_demo.qwen.request_json", side_effect=[
            model_question("application_interests", "数据结构与算法这门课想尝试什么？", "游戏AI寻路", "网络路由"),
            model_question("application_interests", "平时比较感兴趣的应用方向有哪些？", "教育科技", "软件产品"),
        ]) as model:
            following = await next_question(history, 7)
        context = model.await_args.args[1]["conversation"]
        self.assertEqual(context, [{"turn": 1, "dimension": "learning_goals", "skipped": False}])
        self.assertEqual(following.prompt, "平时比较感兴趣的应用方向有哪些？")
