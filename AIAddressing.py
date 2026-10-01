import json
import os
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


MAX_HISTORY_MESSAGES = 50
MAX_HISTORY_CHARS = 12000
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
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


def ask_openrouter(question: str, chat_id: int | None = None) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured")

    messages = [
        {"role": "system", "content": "Ты полезный ИИ-помощник. Отвечай на языке пользователя. Не используй фолрматирование как в своем чате,"
        "твои ответы пойдут в сообщение мессенджера"}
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
    messages.append({"role": "user", "content": question})

    payload = json.dumps(
        {
            "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"),
            "messages": messages,
            "max_tokens": 1024,
        }
    ).encode("utf-8")
    request = Request(
        OPENROUTER_API_URL,
        data=payload,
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
