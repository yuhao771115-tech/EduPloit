from os import environ
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app import database


def use_postgres(test: TestCase) -> Engine:
    if environ.get("EDUPLOIT_TEST_POSTGRES") != "1":
        test.skipTest("Set EDUPLOIT_TEST_POSTGRES=1 to run PostgreSQL integration tests.")
    base = database.get_engine()
    schema = f"eduploit_test_{uuid4().hex}"
    with base.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))

    def drop_test_schema() -> None:
        with base.begin() as connection:
            connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))

    test.addCleanup(drop_test_schema)
    engine = create_engine(base.url, connect_args={"options": f"-csearch_path={schema},public"}, hide_parameters=True)
    test.addCleanup(engine.dispose)
    config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
    with engine.begin() as connection:
        config.attributes.update(connection=connection, version_table_schema=schema)
        command.upgrade(config, "head")
    test.enterContext(patch.object(database, "get_engine", return_value=engine))
    return engine
