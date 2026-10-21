import os

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy import inspect, text

from models import Base


load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./armada.db")
engine_options = {"connect_args": {"timeout": 30}} if DATABASE_URL.startswith("sqlite") else {}
engine = create_async_engine(DATABASE_URL, **engine_options)
SessionFactory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_database() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        columns = await connection.run_sync(
            lambda sync_connection: {
                column["name"]
                for column in inspect(sync_connection).get_columns("incoming_messages")
            }
        )
        if "reply_to_message_id" not in columns:
            await connection.execute(
                text("ALTER TABLE incoming_messages ADD COLUMN reply_to_message_id BIGINT NULL")
            )


async def close_database() -> None:
    await engine.dispose()
