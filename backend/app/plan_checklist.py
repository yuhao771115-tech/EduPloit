from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints
from sqlalchemy import text

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import Shape


router = APIRouter(prefix="/api/profile-demo/plan-checklist", tags=["plan-checklist"])
SignedInAccount = Annotated[Account, Depends(require_account)]
REMINDER_DAYS = 7
CALENDAR_DAYS = 42
TASK_FIELDS = "id, due_on, title, notes, completed, reminder_read"


class TaskInput(Shape):
    due_on: date
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class TaskCompletion(Shape):
    completed: bool = Field(strict=True)


class TaskView(TaskInput, TaskCompletion):
    id: UUID
    reminder_read: bool


class ReminderTask(Shape):
    id: UUID
    due_on: date


class ReadReminders(Shape):
    today: date
    tasks: list[ReminderTask]


@router.get("")
def list_tasks(start: date, end: date, account: SignedInAccount) -> list[TaskView]:
    if not 0 <= (end - start).days < CALENDAR_DAYS:
        raise HTTPException(422, "日历查询范围最多为 42 天。")
    with database.get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT {TASK_FIELDS} FROM plan_checklist_tasks
            WHERE user_id = :user_id AND due_on BETWEEN :start AND :end
            ORDER BY due_on, created_at, id
        """), {"user_id": account.id, "start": start, "end": end}).mappings()
        return [TaskView.model_validate(row) for row in rows]


def reminder_period(user_id: UUID, today: date) -> dict:
    end = today + timedelta(days=min(REMINDER_DAYS, (date.max - today).days))
    return {"user_id": user_id, "today": today, "end": end}


@router.get("/reminders")
def list_reminders(today: date, account: SignedInAccount) -> list[TaskView]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT {TASK_FIELDS} FROM plan_checklist_tasks
            WHERE user_id = :user_id AND NOT completed AND due_on BETWEEN :today AND :end
            ORDER BY due_on, created_at, id
        """), reminder_period(account.id, today)).mappings()
        return [TaskView.model_validate(row) for row in rows]


@router.post("/reminders/read", status_code=204)
def read_reminders(data: ReadReminders, account: SignedInAccount) -> None:
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            UPDATE plan_checklist_tasks AS task SET reminder_read = true
            FROM unnest(CAST(:ids AS uuid[]), CAST(:dates AS date[])) AS seen(id, due_on)
            WHERE task.user_id = :user_id AND NOT task.completed AND task.due_on BETWEEN :today AND :end
                AND task.id = seen.id AND task.due_on = seen.due_on
        """), {
            **reminder_period(account.id, data.today),
            "ids": [task.id for task in data.tasks],
            "dates": [task.due_on for task in data.tasks],
        })


@router.post("", status_code=201)
def create_task(data: TaskInput, account: SignedInAccount) -> TaskView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text(f"""
            INSERT INTO plan_checklist_tasks (user_id, due_on, title, notes)
            VALUES (:user_id, :due_on, :title, :notes)
            RETURNING {TASK_FIELDS}
        """), {"user_id": account.id, **data.model_dump()}).mappings().one()
    return TaskView.model_validate(row)


@router.put("/{task_id}")
def update_task(task_id: UUID, data: TaskInput, account: SignedInAccount) -> TaskView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text(f"""
            UPDATE plan_checklist_tasks SET due_on = :due_on, title = :title, notes = :notes,
                reminder_read = reminder_read AND due_on = :due_on
            WHERE id = :id AND user_id = :user_id
            RETURNING {TASK_FIELDS}
        """), {"id": task_id, "user_id": account.id, **data.model_dump()}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这项计划。")
    return TaskView.model_validate(row)


@router.patch("/{task_id}")
def set_task_completion(task_id: UUID, data: TaskCompletion, account: SignedInAccount) -> TaskView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text(f"""
            UPDATE plan_checklist_tasks SET completed = :completed,
                reminder_read = reminder_read AND (NOT completed OR :completed)
            WHERE id = :id AND user_id = :user_id
            RETURNING {TASK_FIELDS}
        """), {"id": task_id, "user_id": account.id, "completed": data.completed}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这项计划。")
    return TaskView.model_validate(row)


@router.delete("/{task_id}", status_code=204)
def delete_task(task_id: UUID, account: SignedInAccount) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            DELETE FROM plan_checklist_tasks WHERE id = :id AND user_id = :user_id RETURNING id
        """), {"id": task_id, "user_id": account.id})
    if deleted is None:
        raise HTTPException(404, "未找到这项计划。")
