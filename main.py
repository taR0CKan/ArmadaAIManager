import asyncio
import os

from aiogram import Bot, Dispatcher
from dotenv import load_dotenv

from Routers.commands import commandRouter as command_router
from Routers.messages import messageRouter as message_router


load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
bot = Bot(token=BOT_TOKEN)

dp = Dispatcher()

dp.include_router(command_router)
dp.include_router(message_router)

async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())