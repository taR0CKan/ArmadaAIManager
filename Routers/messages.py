
from aiogram.types import Message
from aiogram import F, Router

import AIAddressing

messageRouter = Router()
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
    m_text  = message.text.strip()
    if len(m_text) <= 5:
        print(f"{m_text} from {message.chat.title} ignored: too short")
        return
    elif m_text.lower() in IGNORED_MESSAGES:
        print(f"{m_text} from {message.chat.title} ignored: in ignored list")
        return
    print(
        f"[{message.chat.id}] "
        f"{message.chat.title or message.chat.username or 'Private'}: "
        f"{message.from_user.full_name}: "
        f"{message.text}"
    )
    AIAddressing.remember_message(
        chat_id=message.chat.id,
        speaker=message.from_user.full_name,
        text=m_text,
    )
    return m_text
