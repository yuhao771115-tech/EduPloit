from datetime import date, timedelta
from unittest import TestCase

from fastapi.testclient import TestClient

from app.main import app
from postgres_support import use_postgres


API = "/api/profile-demo"
PLAN_API = f"{API}/plan-checklist"
TODAY = date(2026, 11, 25)


class PlanChecklistTests(TestCase):
    def setUp(self) -> None:
        use_postgres(self)
        self.client = self.sign_in("planner")

    def sign_in(self, username: str) -> TestClient:
        client = self.enterContext(TestClient(app))
        credentials = {"username": username, "password": "test-only-password"}
        self.assertEqual(client.post(f"{API}/register", json=credentials).status_code, 204)
        self.assertEqual(client.post(f"{API}/login", json=credentials).status_code, 204)
        return client

    def create_task(self, days_away: int, title: str) -> dict:
        response = self.client.post(PLAN_API, json={
            "title": title, "due_on": (TODAY + timedelta(days=days_away)).isoformat(), "notes": "复习笔记",
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def reminders(self, today: date = TODAY) -> list[dict]:
        response = self.client.get(f"{PLAN_API}/reminders", params={"today": today.isoformat()})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def mark_read(self, client: TestClient, *tasks: dict) -> None:
        response = client.post(f"{PLAN_API}/reminders/read", json={
            "today": TODAY.isoformat(),
            "tasks": [{"id": task["id"], "due_on": task["due_on"]} for task in tasks],
        })
        self.assertEqual(response.status_code, 204, response.text)

    def test_reminder_window_read_state_and_rescheduling(self) -> None:
        self.create_task(-1, "昨天")
        today = self.create_task(0, "今天")
        in_seven_days = self.create_task(7, "七天后")
        in_eight_days = self.create_task(8, "八天后")
        self.assertEqual(self.reminders(), [today, in_seven_days])
        self.assertEqual(self.reminders(TODAY + timedelta(days=1)), [in_seven_days, in_eight_days])

        task_path = f"{PLAN_API}/{in_seven_days['id']}"
        self.mark_read(self.client, in_seven_days, in_eight_days)
        self.assertTrue(self.reminders()[1]["reminder_read"])
        self.assertFalse(self.reminders(TODAY + timedelta(days=1))[1]["reminder_read"])

        edit = {"title": "改名", "due_on": in_seven_days["due_on"], "notes": "再做两题"}
        updated = self.client.put(task_path, json=edit)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertTrue(updated.json()["reminder_read"])
        complete = self.client.patch(task_path, json={"completed": True})
        self.assertEqual(complete.status_code, 200, complete.text)
        self.assertEqual(self.reminders(), [today])
        reopened = self.client.patch(task_path, json={"completed": False})
        self.assertFalse(reopened.json()["reminder_read"])
        self.assertEqual(self.reminders()[1], reopened.json())

        self.mark_read(self.client, in_seven_days)
        moved = self.client.put(task_path, json={**edit, "due_on": (TODAY + timedelta(days=2)).isoformat()})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.mark_read(self.client, in_seven_days)
        self.assertEqual(self.reminders()[1], moved.json())
        self.assertFalse(moved.json()["reminder_read"])
        self.assertEqual(self.client.delete(task_path).status_code, 204)
        self.assertEqual(self.reminders(), [today])

    def test_calendar_and_task_changes_are_private_to_the_account(self) -> None:
        task = self.create_task(0, "我的计划")
        other = self.sign_in("another-planner")
        day = TODAY.isoformat()
        task_path = f"{PLAN_API}/{task['id']}"
        calendar = {"start": day, "end": day}
        self.assertEqual(self.client.get(PLAN_API, params=calendar).json(), [task])
        self.assertEqual(other.get(PLAN_API, params=calendar).json(), [])
        self.assertEqual(other.get(f"{PLAN_API}/reminders", params={"today": day}).json(), [])
        self.assertEqual(other.put(task_path, json={"title": "修改", "due_on": day}).status_code, 404)
        self.assertEqual(other.patch(task_path, json={"completed": True}).status_code, 404)
        self.assertEqual(other.delete(task_path).status_code, 404)
        self.mark_read(other, task)
        self.assertEqual(self.reminders(), [task])
        self.assertEqual(self.client.get(PLAN_API, params={"start": day, "end": (TODAY + timedelta(days=42)).isoformat()}).status_code, 422)
        self.assertEqual(self.client.post(PLAN_API, json={"title": "   ", "due_on": day}).status_code, 422)
        self.assertEqual(self.client.post(f"{API}/logout").status_code, 204)
        self.assertEqual(self.client.get(PLAN_API, params=calendar).status_code, 401)
        self.assertEqual(self.client.post(f"{API}/login", json={"username": "planner", "password": "test-only-password"}).status_code, 204)
        self.assertEqual(self.client.get(PLAN_API, params=calendar).json(), [task])
