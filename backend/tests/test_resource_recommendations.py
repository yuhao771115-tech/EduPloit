from unittest import TestCase

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.profile_demo.models import LearningGoals, ProfileResult, ResourcePreferences
from app.profile_demo.onboarding_store import write_profile
from postgres_support import use_postgres


class ResourceRecommendationTests(TestCase):
    def test_catalog_is_seeded_and_feed_changes_with_learner_evidence(self) -> None:
        engine = use_postgres(self)
        base = "/api/profile-demo"
        path = base + "/resource-recommendations"
        with TestClient(app) as client:
            self.assertEqual(client.get(path).status_code, 401)
            credentials = {"username": "recommendation-learner", "password": "test-password-2026"}
            self.assertEqual(client.post(base + "/register", json=credentials).status_code, 204)
            self.assertEqual(client.post(base + "/login", json=credentials).status_code, 204)
            cold = client.get(path)
            self.assertEqual(cold.status_code, 200)
            self.assertEqual(cold.headers["Cache-Control"], "private, no-store")
            self.assertFalse(cold.json()["personalized"])
            resources = cold.json()["resources"]
            self.assertEqual(len({item["course"] for item in resources}), 5)
            self.assertEqual({item["kind"] for item in resources}, {"video", "reading", "interactive", "exercise"})
            self.assertTrue(all(item["cover_url"].startswith("https://") for item in resources if item["kind"] == "video"))

            with engine.begin() as connection:
                user_id = connection.scalar(text("SELECT id FROM users WHERE display_name = :name"),
                                            {"name": credentials["username"]})
                write_profile(connection, user_id, ProfileResult(
                    learning_goals=LearningGoals(current_courses=["数据库"]),
                    resource_preferences=ResourcePreferences(first_choice="图文讲义"),
                ), "测试推荐")
            ranked = client.get(path).json()
            self.assertTrue(ranked["personalized"])
            self.assertEqual((ranked["resources"][0]["course"], ranked["resources"][0]["kind"]), ("数据库系统", "reading"))

            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO learning_attempts (
                        user_id, request_id, answer_payload, skill_key, rubric_version, assessment_axis,
                        first_independent_attempt, evaluated_at, score, maximum_score
                    ) VALUES (
                        :owner, gen_random_uuid(), '{}'::jsonb, :skill, 'test-recommendations', 'concept_understanding',
                        true, now(), 0, 1
                    )
                """), {"owner": user_id, "skill": "计算机网络·三次握手"})
            updated = client.get(path).json()["resources"]
            self.assertEqual(updated[0]["course"], "计算机网络")
            self.assertIn("三次握手", updated[0]["reason"])
