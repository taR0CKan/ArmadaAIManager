import asyncio

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

import AIAddressing

commandRouter = Router()

@commandRouter.message(Command("register"))
async def register_handler(message: Message):
    await message.answer("Команда /register получена")


@commandRouter.message(Command("ask"))
async def ask_handler(message: Message, command: CommandObject):
    question = (command.args or "").strip()
    if not question:
        await message.answer("Напишите вопрос после команды, например: /ask Почему небо голубое?")
        return

    waiting_message = await message.answer("Думаю…")
    try:
        answer = await asyncio.to_thread(AIAddressing.ask_openrouter, question, message.chat.id)
    except RuntimeError as error:
        if str(error) == "OPENROUTER_API_KEY is not configured":
            response = "ИИ пока не настроен: добавьте OPENROUTER_API_KEY в файл .env."
        else:
            response = str(error)
        await waiting_message.edit_text(response)
        return
    except Exception:
        await waiting_message.edit_text("Не удалось получить ответ от ИИ. Попробуйте позже.")
        return

    if not answer:
        answer = "ИИ вернул пустой ответ. Попробуйте переформулировать вопрос."
    await waiting_message.edit_text(answer[:4096])
