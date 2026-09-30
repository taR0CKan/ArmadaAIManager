from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
commandRouter = Router()


@commandRouter.message(Command("register"))
async def register_handler(message: Message):
    await message.answer("Команда /register получена")