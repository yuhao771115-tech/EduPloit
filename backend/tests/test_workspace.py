from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.profile_demo.accounts import COOKIE_NAME
from app.profile_demo.assessment import PlanStep, ScoredEvidence, evaluate
from app.profile_demo.models import Option, ProfileResult, Question
from postgres_support import use_postgres


class WorkspaceTests(TestCase):
    def setUp(self) -> None:
        self.engine = use_postgres(self)

    def test_remember_login_expires_at_three_days(self) -> None:
        client = self.enterContext(TestClient(app))
        stale_client = self.enterContext(TestClient(app))
        api = "/api/profile-demo"
        credentials = {"username": "remember-test", "password": "test-only-password"}
        self.assertEqual(client.post(api + "/register", json=credentials).status_code, 204)

        regular = client.post(api + "/login", json=credentials)
        self.assertEqual(regular.status_code, 204)
        self.assertIn("Max-Age=28800", regular.headers["set-cookie"])
        stale_client.cookies.set(COOKIE_NAME, client.cookies.get(COOKIE_NAME), path=api)

        remembered = client.post(api + "/login", json={**credentials, "remember_login": True})
        self.assertEqual(remembered.status_code, 204)
        cookie = remembered.headers["set-cookie"]
        self.assertIn("Max-Age=259200", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertNotIn(credentials["password"], cookie)
        self.assertEqual(stale_client.get(api + "/me").status_code, 401)
        self.assertEqual(client.get(api + "/me").status_code, 200)

        with self.engine.begin() as connection:
            session = connection.execute(text("""
                SELECT token_hash, extract(epoch FROM expires_at - created_at) AS lifetime
                FROM auth_sessions WHERE revoked_at IS NULL
            """)).one()
            self.assertEqual(session.lifetime, 259200)
            self.assertNotEqual(session.token_hash, client.cookies.get(COOKIE_NAME))
            connection.execute(text("""
                UPDATE auth_sessions SET created_at = now() - interval '4 days', expires_at = now() - interval '1 second'
                WHERE revoked_at IS NULL
            """))
        self.assertEqual(client.get(api + "/me").status_code, 401)

    def test_onboarding_resumes_and_completed_profile_is_private_to_the_account(self) -> None:
        client = self.enterContext(TestClient(app))
        visitor = self.enterContext(TestClient(app))
        api = "/api/profile-demo"
        credentials = {"username": "student-01", "password": "testing-only"}
        self.assertEqual(client.get(api + "/me").status_code, 401)
        self.assertEqual(client.post(api + "/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(api + "/register", json={**credentials, "username": "STUDENT-01"}).status_code, 409)
        self.assertEqual(client.post(api + "/login", json={**credentials, "password": "wrong-password"}).status_code, 401)
        login = client.post(api + "/login", json=credentials)
        self.assertEqual(login.status_code, 204)
        self.assertIn("HttpOnly", login.headers["set-cookie"])
        self.assertIsNone(client.get(api + "/me").json()["interview"])

        question = Question(
            id=uuid4(), dimension="academic_background", message="", prompt="你的专业是什么？",
            options=[Option(id="1", label="软件工程")], multiple=False,
        )
        profile = ProfileResult.model_validate({"academic_background": {"major": "软件工程"}})
        follow_up = question.model_copy(update={"id": uuid4(), "dimension": "learning_goals", "prompt": "最近想学什么？"})
        with (
            patch("app.profile_demo.router.next_question", side_effect=[question, follow_up, None]) as next_turn,
            patch("app.profile_demo.router.generate_profile", return_value=profile),
        ):
            started = client.post(api + "/onboarding").json()
            self.assertEqual(client.post(api + "/logout").status_code, 204)
            self.assertEqual(client.get(api + "/me").status_code, 401)
            self.assertEqual(client.post(api + "/login", json=credentials).status_code, 204)
            self.assertEqual(client.get(api + "/me").json()["interview"], started)

            session_path = f"{api}/sessions/{started['id']}"
            self.assertEqual(visitor.post(session_path + "/finish").status_code, 404)
            another = {**credentials, "username": "student-02"}
            self.assertEqual(visitor.post(api + "/register", json=another).status_code, 204)
            self.assertEqual(visitor.post(api + "/login", json=another).status_code, 204)
            self.assertIsNone(visitor.get(api + "/me").json()["interview"])
            self.assertEqual(visitor.post(session_path + "/finish").status_code, 404)

            draft = client.post(session_path + "/answers", json={"question_id": str(question.id), "option_ids": ["1"]})
            self.assertEqual(draft.status_code, 200, draft.text)
            self.assertEqual(client.get(api + "/me").json()["interview"], draft.json())
            self.assertEqual(client.post(session_path + "/answers", json={"question_id": str(question.id), "option_ids": ["1"]}).status_code, 409)
            response = client.post(session_path + "/answers", json={"question_id": str(follow_up.id), "text": "想学数据库"})
            self.assertEqual(response.status_code, 200, response.text)
            completed = response.json()
            self.assertIsNotNone(completed["profile"])
            self.assertEqual(client.post(api + "/onboarding").json(), completed)
            edited = client.put(session_path + "/profile/academic-background", json={"major": "软件工程", "year": "大三"})
            self.assertEqual(edited.status_code, 200, edited.text)
            pref = client.put(session_path + "/profile/feedback-preference", json={"preference": "hint_first"})
            self.assertEqual(pref.status_code, 200, pref.text)
            self.assertEqual(client.post(api + "/logout").status_code, 204)
            self.assertEqual(client.post(api + "/login", json=credentials).status_code, 204)
            self.assertEqual(client.get(api + "/me").json()["interview"], pref.json())
            self.assertEqual(pref.json()["profile"]["academic_background"]["year"], "大三")
            self.assertEqual(pref.json()["profile"]["feedback_preference"], "hint_first")
            self.assertEqual(next_turn.await_count, 3)

        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM profile_versions")), 3)
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM profile_answers")), 2)

        axes = client.get(api + "/assessment").json()["axes"]
        self.assertEqual(len(axes), 6)
        self.assertTrue(all(axis["status"] == "pending" and axis["score"] is None for axis in axes))


class AssessmentTests(TestCase):
    def test_scores_use_valid_distinct_evidence_and_change_as_windows_move(self) -> None:
        now = datetime(2026, 11, 21, tzinfo=UTC)
        yesterday = now - timedelta(days=1)
        evidence = [
            ScoredEvidence("1", "concept_understanding", "graph", yesterday, 1, 1, True),
            ScoredEvidence("1", "concept_understanding", "graph", now, 0, 1, True),
            ScoredEvidence("2", "concept_understanding", "graph", now, 1, 1, True),
            ScoredEvidence("3", "concept_understanding", "tree", now, 0, 1, True),
            ScoredEvidence("4", "concept_understanding", "tree", now, 1, 1, False),
            ScoredEvidence("5", "concept_understanding", "tree", now - timedelta(days=31), 1, 1, True),
            ScoredEvidence("6", "problem_solving", "tree", now, 1, 1, True),
            ScoredEvidence("7", "practical_application", "tree", now, 0, 1, True),
            ScoredEvidence("8", "practical_application", "tree", now, 0, 1, True),
            ScoredEvidence("9", "retention", "tree", yesterday, 1, 1, True, now - timedelta(days=7)),
            ScoredEvidence("10", "retention", "tree", now, 0, 1, True, now - timedelta(days=7)),
            ScoredEvidence("11", "retention", "graph", now, 0, 1, True, yesterday),
        ]
        steps = [PlanStep("1", yesterday, yesterday), PlanStep("2", yesterday, now), PlanStep("3", now),
                 PlanStep("4", now + timedelta(days=2))]
        scores = {axis.axis: axis for axis in evaluate(evidence, steps, now).axes}
        concept = scores["concept_understanding"]
        self.assertEqual((concept.score, concept.samples), (59, 3))
        self.assertAlmostEqual(concept.skills[0].weight, 2 ** 0.5 / (2 ** 0.5 + 1))
        self.assertEqual(scores["problem_solving"].status, "insufficient")
        self.assertEqual(scores["practical_application"].score, 0)
        self.assertEqual(scores["transfer"].status, "pending")
        self.assertEqual((scores["retention"].status, scores["retention"].samples), ("insufficient", 1))
        self.assertEqual(scores["plan_execution"].score, 33)
        self.assertTrue(all(axis.score is None for axis in evaluate(evidence, steps, now + timedelta(days=40)).axes))
