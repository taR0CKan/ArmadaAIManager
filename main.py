import asyncio
import os

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from ai import AIAddressing
from Database.database import close_database, init_database
from Routers.commands import commandRouter as command_router
from Routers.messages import messageRouter as message_router


load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
bot = Bot(token=BOT_TOKEN)

dp = Dispatcher()

dp.include_router(command_router)
dp.include_router(message_router)

async def main():
    await init_database()
    try:
        await AIAddressing.start_message_workers()
        # Process each Telegram update through the DB insert before polling the next one.
        # This keeps Telegram's update offset from advancing past a message whose inbox
        # transaction has not committed yet. AI batch processing still runs concurrently
        # in the background worker pool.
        await dp.start_polling(bot, handle_as_tasks=False, drop_pending_updates=False)
    finally:
        try:
            await AIAddressing.stop_message_workers()
        finally:
            await close_database()


if __name__ == "__main__":
    print("Бот запущен")
    asyncio.run(main())
