import asyncio
import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

import AIAddressing

commandRouter = Router()
logger = logging.getLogger(__name__)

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

    async def build_answer() -> str:
        task_context = await AIAddressing.get_chat_tasks(message.chat.id)
        return await AIAddressing.ask_openrouter_limited(
            question,
            message.chat.id,
            task_context,
        )

    try:
        answer = await asyncio.wait_for(build_answer(), timeout=90)
    except asyncio.TimeoutError:
        await waiting_message.edit_text(
            "Не удалось получить ответ за отведённое время. Попробуйте задать вопрос позже."
        )
        return
    except RuntimeError as error:
        if str(error) == "OPENROUTER_API_KEY is not configured":
            response = "ИИ пока не настроен: добавьте OPENROUTER_API_KEY в файл .env."
        else:
            response = str(error)
        await waiting_message.edit_text(response)
        return
    except Exception:
        logger.exception("Failed to answer /ask for chat %s", message.chat.id)
        await waiting_message.edit_text("Не удалось получить ответ от ИИ. Попробуйте позже.")
        return

    if not answer:
        answer = "ИИ вернул пустой ответ. Попробуйте переформулировать вопрос."
    await waiting_message.edit_text(answer[:4096])
