import asyncio
import json
import os
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import MODEL_SEMAPHORE, OPENROUTER_API_URL, OPENROUTER_MODEL


MAX_HISTORY_MESSAGES = 50
MAX_HISTORY_CHARS = 12000
_chat_history: dict[int, list[dict[str, str]]] = {}
_history_lock = threading.Lock()


def remember_message(chat_id: int, speaker: str, text: str) -> None:
    """Keep recent chat text as context for the next explicit /ask request."""
    with _history_lock:
        history = _chat_history.setdefault(chat_id, [])
        history.append({"speaker": speaker, "text": text})

        while len(history) > MAX_HISTORY_MESSAGES or sum(
            len(item["speaker"]) + len(item["text"]) for item in history
        ) > MAX_HISTORY_CHARS:
            history.pop(0)


def _history_snapshot(chat_id: int) -> list[dict[str, str]]:
    with _history_lock:
        return list(_chat_history.get(chat_id, []))




def _request_json(request: Request) -> dict:
    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        details = ""
        try:
            error_body = json.loads(error.read().decode("utf-8"))
            details = error_body.get("error", {}).get("message", "")
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            pass
        if error.code == 429:
            raise RuntimeError("Превышен лимит запросов ИИ. Попробуйте позже.") from error
        suffix = f" Детали: {details[:500]}" if details else ""
        raise RuntimeError(f"API ИИ вернул ошибку HTTP {error.code}.{suffix}") from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Не удалось подключиться к OpenRouter. Проверьте интернет и доступность API.") from error


def ask_openrouter(
    question: str,
    chat_id: int | None = None,
    task_context: list[dict[str, str | int | None]] | None = None,
) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured")

    messages = [
        {
            "role": "system",
            "content": (
                "Ты помощник в Telegram. Отвечай кратко, на языке пользователя, форматируй как в мессенджере, без лишней разметки. "
                "Если спрашивают о конкретной задаче или объекте из переписки, используй только факты из "
                "контекста переписки и переданных записей БД текущего чата. Не добавляй общие знания, "
                "предположения или детали, которых нет в этих источниках. Если нужного факта нет, прямо "
                "скажи, что он не указан. Если подходящих задач несколько и определить нужную нельзя, "
                "кратко попроси уточнить. На общие вопросы, не относящиеся к задачам или объектам переписки, "
                "можно отвечать обычным образом."
            ),
        }
    ]
    if chat_id is not None:
        history = _history_snapshot(chat_id)
        if history:
            transcript = "\n".join(f"{item['speaker']}: {item['text']}" for item in history)
            messages.append(
                {
                    "role": "system",
                    "content": "Контекст сообщений текущего чата. Используй его для ответа на вопрос пользователя:\n"
                    + transcript,
                }
            )
    if task_context is not None:
        messages.append(
            {
                "role": "system",
                "content": (
                    "Записи таблицы задач текущего чата (единственный источник сведений о сохранённых задачах):\n"
                    + json.dumps(task_context, ensure_ascii=False)
                ),
            }
        )
    messages.append({"role": "user", "content": question})

    payload = json.dumps(
        {
            "model": OPENROUTER_MODEL,
            "messages": messages,
            "max_tokens": 1024,
        }
    ).encode("utf-8")
    request = Request(
        OPENROUTER_API_URL,
        data=memoryview(payload),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    result = _request_json(request)

    try:
        return result["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise RuntimeError("Не удалось прочитать ответ ИИ.") from error


async def ask_openrouter_limited(
    question: str,
    chat_id: int,
    task_context: list[dict[str, str | int | None]],
) -> str:
    """Run /ask through the same global concurrency limit as background batches."""

    async def run_with_limit() -> str:
        async with MODEL_SEMAPHORE:
            return await asyncio.to_thread(ask_openrouter, question, chat_id, task_context)

    try:
        return await asyncio.wait_for(run_with_limit(), timeout=90)
    except asyncio.TimeoutError as error:
        raise RuntimeError("Истекло время ожидания ответа ИИ. Попробуйте задать вопрос позже.") from error
