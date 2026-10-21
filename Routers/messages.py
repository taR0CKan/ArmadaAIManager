
from aiogram.types import Message
from aiogram import F, Router
import logging

from ai import AIAddressing
from ai.blocking import is_passive_reading_blocked

messageRouter = Router()
logger = logging.getLogger(__name__)
IGNORED_MESSAGES = {
    "ок",
    "окей",
    "хорошо",
    "понял",
    "понятно",
    "спасибо",
    "да",
    "нет",
    "+",
    "принято",
}

@messageRouter.message(F.text)
async def message_handler(message: Message):
    if is_passive_reading_blocked(message.chat.id):
        return
    m_text = (message.text or "").strip()
    if not m_text or m_text.startswith("/"):
        return
    if m_text.lower() in IGNORED_MESSAGES:
        print(f"{m_text} from {message.chat.title} ignored: in ignored list")
        return
    speaker = message.from_user.full_name if message.from_user else "Неизвестный пользователь"
    print(
        f"[{message.chat.id}] "
        f"{message.chat.title or message.chat.username or 'Private'}: "
        f"{speaker}: "
        f"{message.text}"
    )
    try:
        await AIAddressing.enqueue_incoming_message(
            chat_id=message.chat.id,
            message_id=message.message_id,
            speaker=speaker,
            text=m_text,
            sent_at=message.date,
            sender_id=message.from_user.id if message.from_user else None,
        )
    except Exception:
        logger.exception("Failed to process incoming message for chat %s", message.chat.id)
        raise
    return m_text
