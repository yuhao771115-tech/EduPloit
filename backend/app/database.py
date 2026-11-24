from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.settings import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        connect_args={"connect_timeout": 3},
        hide_parameters=True,
        pool_pre_ping=True,
    )
