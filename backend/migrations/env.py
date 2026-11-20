from alembic import context

from app.database import get_engine


def run_migrations() -> None:
    engine = get_engine()
    if context.is_offline_mode():
        context.configure(url=engine.url, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
