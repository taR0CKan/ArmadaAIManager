import asyncio
from datetime import timezone
import logging

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from ai import AIAddressing
from ai.blocking import toggle_passive_reading
from ai.doc import process_document

commandRouter = Router()
logger = logging.getLogger(__name__)

HELP_TEXT = """
<b>Инструкция по использованию бота</b>

<b>Доступные команды:</b>

/help — показать эту инструкцию
/ask — запрос к ИИ-агенту. Поиск по существующим задачам, выдача информации, согласно запросу.
/doc — обработка файла ИИ-агентом, согласно запросу. Если в запросе явно не запрещено, поиск задач в файле.
/block — заблокировать пассивное чтение чата. Повторный вызов снова разблокирует. На случай неделовой переписки в чате.
"""

@commandRouter.message(Command("block"))
async def block_handler(message: Message):
    blocked = toggle_passive_reading(message.chat.id)
    if blocked:
        await message.answer("Пассивное чтение сообщений отключено. Обычные сообщения не будут сохраняться и обрабатываться.")
    else:
        await message.answer("Пассивное чтение сообщений возобновлено.")

@commandRouter.message(Command("help"))
async def help_handler(message: Message):
    await message.answer(HELP_TEXT,parse_mode="HTML")

@commandRouter.message(Command("doc"))
async def doc_handler(message: Message, command: CommandObject):
    request = (command.args or "").strip() or (message.caption or "").strip()
    document = message.document
    if document is None:
        await message.answer("Прикрепите файл к команде /doc и добавьте текст запроса.")
        return
    if not request:
        await message.answer("Добавьте текст запроса к документу, например: /doc Кратко перескажи документ")
        return

    waiting_message = await message.answer("Обрабатываю документ…")
    try:
        answer = await asyncio.wait_for(
            process_document(
                bot=message.bot,
                document=document,
                request=request,
                chat_id=message.chat.id,
                message_id=message.message_id,
                sent_at=message.date.replace(tzinfo=timezone.utc) if message.date.tzinfo is None else message.date,
            ),
            timeout=150,
        )
    except asyncio.TimeoutError:
        answer = "Не удалось обработать документ за отведённое время. Попробуйте позже."
    except RuntimeError as error:
        answer = str(error)
    except Exception:
        logger.exception("Failed to process /doc for chat %s", message.chat.id)
        answer = "Не удалось обработать документ. Проверьте формат файла и попробуйте позже."
    await waiting_message.edit_text(answer[:4096])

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
