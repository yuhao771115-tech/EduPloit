from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import StringConstraints
from sqlalchemy import text

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import Shape


router = APIRouter(prefix="/api/profile-demo/custom-agents", tags=["custom-agents"])
SignedInAccount = Annotated[Account, Depends(require_account)]
CUSTOM_AGENT_LIMIT = 3


class AgentInput(Shape):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
    role_prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    greeting: Annotated[str, StringConstraints(strip_whitespace=True, max_length=280)] = ""


class AgentView(AgentInput):
    id: UUID
    updated_at: datetime


def load_agent(agent_id: UUID, user_id: UUID) -> AgentView:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT id, name, role_prompt, greeting, updated_at FROM custom_agents
            WHERE id = :id AND user_id = :user_id
        """), {"id": agent_id, "user_id": user_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这个自定义智能体。")
    return AgentView.model_validate(dict(row))


@router.get("")
def list_agents(account: SignedInAccount) -> list[AgentView]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT id, name, role_prompt, greeting, updated_at FROM custom_agents
            WHERE user_id = :user_id ORDER BY created_at, id
        """), {"user_id": account.id}).mappings()
        return [AgentView.model_validate(dict(row)) for row in rows]


@router.post("", status_code=201)
def create_agent(data: AgentInput, account: SignedInAccount) -> AgentView:
    with database.get_engine().begin() as connection:
        # Serialize the quota check and insert for the same account.
        connection.execute(text("SELECT id FROM users WHERE id = :user_id FOR UPDATE"), {"user_id": account.id})
        count = connection.scalar(text("SELECT count(*) FROM custom_agents WHERE user_id = :user_id"), {"user_id": account.id})
        if count >= CUSTOM_AGENT_LIMIT:
            raise HTTPException(409, f"每个账号最多创建 {CUSTOM_AGENT_LIMIT} 个自定义智能体。")
        row = connection.execute(text("""
            INSERT INTO custom_agents (user_id, name, role_prompt, greeting)
            VALUES (:user_id, :name, :role_prompt, :greeting)
            RETURNING id, name, role_prompt, greeting, updated_at
        """), {"user_id": account.id, **data.model_dump()}).mappings().one()
    return AgentView.model_validate(dict(row))


@router.get("/{agent_id}")
def get_agent(agent_id: UUID, account: SignedInAccount) -> AgentView:
    return load_agent(agent_id, account.id)


@router.put("/{agent_id}")
def update_agent(agent_id: UUID, data: AgentInput, account: SignedInAccount) -> AgentView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            UPDATE custom_agents SET name = :name, role_prompt = :role_prompt, greeting = :greeting, updated_at = now()
            WHERE id = :id AND user_id = :user_id
            RETURNING id, name, role_prompt, greeting, updated_at
        """), {"id": agent_id, "user_id": account.id, **data.model_dump()}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这个自定义智能体。")
    return AgentView.model_validate(dict(row))
