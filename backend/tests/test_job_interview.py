from io import BytesIO
from json import dumps
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import wave

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.job_interview import AnswerFeedback, CareerChoice, CareerChoices, InterviewReport, JobTarget
from app.lesson_video.voice import RATE
from app.main import app
from app.media_agent.provider import ProviderFailure
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import AcademicBackground, ProfileResult
from app.profile_demo.onboarding_store import write_profile
from postgres_support import use_postgres


class JobInterviewTests(TestCase):
    base = "/api/profile-demo/job-interview"

    def setUp(self) -> None:
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def sign_in(self) -> None:
        self.enterContext(patch.dict(app.dependency_overrides, {
            require_account: lambda: Account(uuid4(), "interview-test"),
        }))

    def test_interview_requires_account_and_posted_job(self) -> None:
        self.assertEqual(self.client.post(self.base + "/question", json={"target": {}}).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.post(self.base + "/question", json={"target": {}}).status_code, 422)

    def test_interview_voice_joins_clauses_in_one_wave(self) -> None:
        self.sign_in()
        clauses = ["假设你的系统每天新增 1,000 条记录", "请说明你如何发现查询延迟的瓶颈", "你如何验证优化后没有引入新的问题？"]
        marks = ["，", "；"]
        question = f"{clauses[0]}{marks[0]}{clauses[1]}{marks[1]}{clauses[2]}"
        clips = [b"\x11\x01" * 2400, b"\x22\x02" * 2500, b"\x33\x03" * 2600]
        padding = bytes(RATE * 40 // 1000 * 2)
        guard = bytes(RATE * 8 // 1000 * 2)
        provider_clips = [clips[0] + padding, padding + clips[1] + padding, padding + clips[2]]
        with patch("app.job_interview.synthesize", side_effect=provider_clips) as synthesize:
            response = self.client.post(self.base + "/voice", json={"question": question})
        self.assertEqual(response.status_code, 200, response.text if not response.is_success else "")
        self.assertEqual(response.headers["content-type"], "audio/wav")
        self.assertEqual([call.args[1] for call in synthesize.await_args_list], clauses)
        with wave.open(BytesIO(response.content), "rb") as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()), (RATE, 1, 2))
            joined = audio.readframes(audio.getnframes())
        self.assertEqual(joined, clips[0] + guard + bytes(RATE * 260 // 1000 * 2) + guard + clips[1]
                         + guard + bytes(RATE * 320 // 1000 * 2) + guard + clips[2])

    def test_interview_voice_keeps_short_questions_and_handles_failed_audio(self) -> None:
        self.sign_in()
        question = "说说事务、隔离和回滚？"
        with patch("app.job_interview.synthesize", return_value=b"\x01\x02") as synthesize:
            response = self.client.post(self.base + "/voice", json={"question": question})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(synthesize.await_args.args[1], question)
        self.assertEqual(synthesize.await_count, 1)
        with patch("app.job_interview.synthesize", side_effect=ProviderFailure("test failure")):
            response = self.client.post(self.base + "/voice", json={"question": question})
        self.assertEqual(response.status_code, 502)

    def test_resume_contacts_are_excluded_from_model_input(self) -> None:
        self.sign_in()
        resume = "软件工程，应聘后端开发。联系方式 demo@example.com 和 13800138000"
        with patch("app.job_interview.request_json", return_value=JobTarget(position="后端开发")) as request:
            response = self.client.post(self.base + "/resume", files={"file": ("resume.txt", resume.encode())})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["text"], resume)
        self.assertEqual(response.json()["target"]["position"], "后端开发")
        provider_input = request.await_args.args[1]["resume"]
        self.assertNotIn("demo@example.com", provider_input)
        self.assertNotIn("13800138000", provider_input)

    def test_career_recommendations_use_the_signed_in_learners_profile(self) -> None:
        engine = use_postgres(self)
        credentials = {"username": "career-test", "password": "temporary-password"}
        self.assertEqual(self.client.post("/api/profile-demo/register", json=credentials).status_code, 204)
        self.assertEqual(self.client.post("/api/profile-demo/login", json=credentials).status_code, 204)
        with engine.begin() as connection:
            account_id = connection.scalar(text("SELECT id FROM users WHERE display_name = 'career-test'"))
            write_profile(connection, account_id, ProfileResult(academic_background=AcademicBackground(major="软件工程")), "test")
        choices = CareerChoices(choices=[
            CareerChoice(position=position, reason="结合已学技能") for position in ("软件开发", "测试开发", "数据运维")
        ])
        with patch("app.job_interview.request_json", return_value=choices) as request:
            response = self.client.post(self.base + "/careers", json={})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(request.await_args.args[1]["background"], {"major": "软件工程"})

    def test_observation_rejects_unstructured_mental_state_claim(self) -> None:
        self.sign_in()
        output = BytesIO()
        Image.new("RGB", (16, 16)).save(output, "JPEG")
        with patch("app.job_interview.complete_chat", return_value='{"visible_action":"焦虑"}'):
            response = self.client.post(self.base + "/observation", files={"frame": ("frame.jpg", output.getvalue())})
        self.assertEqual(response.status_code, 502, response.text)

    def test_report_rejects_incorrect_feedback_references(self) -> None:
        self.sign_in()
        assessment = InterviewReport(
            technical_score=70, technical_analysis="基本正确", communication_analysis="回答有条理",
            answers=[AnswerFeedback(question_number=2, feedback="补充例子")], practice=["重做练习"],
        )
        with patch("app.job_interview.request_json", return_value=assessment):
            response = self.client.post(self.base + "/report", json={
                "target": {"position": "后端研发"},
                "replies": [{"question": "什么是事务？", "answer": "一组原子操作。"}],
            })
        self.assertEqual(response.status_code, 502, response.text)

    def test_camera_sequence_preserves_frame_timestamps(self) -> None:
        self.sign_in()
        output = BytesIO()
        Image.new("RGB", (16, 16)).save(output, "JPEG")
        frame = dict(framing="居中", light="面部光线清楚", head="朝向镜头", visible_action="没有明显动作")
        model = {"frames": [{**frame, "number": 2, "expression": "眉毛抬起"}, {**frame, "number": 1}]}
        with patch("app.job_interview.complete_chat", return_value=dumps(model)):
            response = self.client.post(self.base + "/observations", data={"times": ["0.4", "2.1"]}, files=[
                ("frames", ("one.jpg", output.getvalue(), "image/jpeg")),
                ("frames", ("two.jpg", output.getvalue(), "image/jpeg")),
            ])
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["second"] for item in response.json()], [0.4, 2.1])
        self.assertIn("眉毛抬起", response.json()[1]["description"])

    def test_report_passes_measured_video_audio_and_self_report(self) -> None:
        self.sign_in()
        assessment = InterviewReport(
            technical_score=80, technical_analysis="能讲清回滚。", communication_analysis="回答有因果结构。",
            answers=[AnswerFeedback(question_number=1, feedback="可以补充隔离性。", improved_answer="先说原子性，再举回滚例子。")],
            practice=["补充隔离性举例。"],
        )
        reply = {
            "question": "你如何理解数据库事务？", "answer": "执行失败时回滚所有变更。",
            "speech": {"seconds": 8, "speech_seconds": 5, "pauses": 2, "pitch_variation": 3.5},
            "video": [{"second": 3.2, "description": "画面中人物居中，略微偏转。"}],
        }
        with patch("app.job_interview.request_json", return_value=assessment) as request:
            response = self.client.post(self.base + "/report", json={
                "target": {"position": "后端开发"}, "replies": [reply], "feeling": "有一点紧张",
            })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(request.await_args.args[1]["replies"], [reply])
        self.assertEqual(request.await_args.args[1]["feeling"], "有一点紧张")
