from datetime import date, timedelta
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.checklist_study_plan import PlanDetails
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
        self.assertEqual(self.client.get(task_path).json(), moved.json())
        self.mark_read(self.client, in_seven_days)
        self.assertEqual(self.reminders()[1], moved.json())
        self.assertFalse(moved.json()["reminder_read"])
        self.assertEqual(self.client.delete(task_path).status_code, 204)
        self.assertEqual(self.client.get(task_path).status_code, 404)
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
        self.assertEqual(other.get(task_path).status_code, 404)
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

    def test_study_plan_reads_all_pending_dates_and_grounds_model_steps(self) -> None:
        far = self.create_task(65, "数据结构期末复习")
        now = self.create_task(0, "完成链表题")
        overdue = self.create_task(-2, "补交栈的习题")
        soon = self.create_task(7, "复习二分查找")
        done = self.create_task(1, "完成图论题")
        completed = self.client.patch(f"{PLAN_API}/{done['id']}", json={"completed": True})
        self.assertEqual(completed.status_code, 200)
        other = self.sign_in("other-learner")
        self.assertEqual(other.post(PLAN_API, json={"title": "别人的任务", "due_on": now["due_on"]}).status_code, 201)

        draft = PlanDetails.model_validate({
            "tasks": [{"position": position, "steps": [f"任务 {position} 的第一步", "核对结果"]} for position in (3, 1, 4, 2)],
        })
        with patch("app.checklist_study_plan.request_json", return_value=draft) as model:
            response = self.client.post(f"{PLAN_API}/study-plan", json={"today": TODAY.isoformat()})
        self.assertEqual(response.status_code, 200, response.text)
        plan = response.json()
        self.assertEqual(plan["detail_status"], "ready")
        items = plan["items"]
        expected = [overdue, now, soon, far]
        self.assertEqual([item["id"] for item in items], [task["id"] for task in expected])
        self.assertEqual([item["days_until_due"] for item in items], [-2, 0, 7, 65])
        self.assertEqual([item["start_on"] for item in items], [
            (TODAY + timedelta(days=days)).isoformat() for days in (0, 0, 5, 63)
        ])
        self.assertEqual([item["steps"][0] for item in items], [f"任务 {position} 的第一步" for position in range(1, 5)])
        model.assert_awaited_once()
        sent = model.call_args.args[1]["tasks"]
        self.assertEqual([item["title"] for item in sent], [task["title"] for task in expected])
        self.assertTrue(all(item["notes"] == "复习笔记" and "id" not in item for item in sent))

        self.assertEqual(other.get(f"{PLAN_API}/study-plan").json(), {"plan": None, "tasks_changed": False})
        self.assertEqual(self.client.post(f"{API}/logout").status_code, 204)
        self.assertEqual(self.client.get(f"{PLAN_API}/study-plan").status_code, 401)
        self.assertEqual(self.client.post(f"{API}/login", json={"username": "planner", "password": "test-only-password"}).status_code, 204)
        self.assertEqual(self.client.get(f"{PLAN_API}/study-plan").json(), {"plan": plan, "tasks_changed": False})
        self.mark_read(self.client, now)
        self.assertEqual(self.client.get(f"{PLAN_API}/study-plan").json(), {"plan": plan, "tasks_changed": False})
        self.assertEqual(self.client.patch(f"{PLAN_API}/{now['id']}", json={"completed": True}).status_code, 200)
        self.assertEqual(self.client.get(f"{PLAN_API}/study-plan").json(), {"plan": plan, "tasks_changed": True})

    def test_study_plan_handles_empty_checklists_and_model_failures(self) -> None:
        url = f"{PLAN_API}/study-plan"
        data = {"today": TODAY.isoformat()}
        with patch("app.checklist_study_plan.request_json") as model:
            empty = self.client.post(url, json=data)
            self.assertEqual(empty.status_code, 200, empty.text)
            self.assertEqual(empty.json(), {"today": data["today"], "items": [], "detail_status": "empty"})
            model.assert_not_awaited()

        item = self.create_task(1, "复习动态规划")
        unrelated = PlanDetails.model_validate({"tasks": [{"position": 2, "steps": ["第一步", "第二步"]}]})
        for model_result in (HTTPException(503, "服务繁忙"), unrelated):
            with self.subTest(model_result=model_result), patch(
                "app.checklist_study_plan.request_json",
                side_effect=model_result if isinstance(model_result, Exception) else None,
                return_value=model_result,
            ):
                response = self.client.post(url, json=data)
                self.assertEqual(response.status_code, 200, response.text)
                plan = response.json()
                self.assertEqual(plan["detail_status"], "unavailable")
                self.assertEqual(plan["items"], [{
                    "id": item["id"], "title": item["title"], "due_on": item["due_on"], "days_until_due": 1,
                    "start_on": data["today"], "steps": [],
                }])

        self.assertEqual(self.client.post(f"{API}/logout").status_code, 204)
        self.assertEqual(self.client.post(url, json=data).status_code, 401)
