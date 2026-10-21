import asyncio
import json
import os

from dotenv import load_dotenv


load_dotenv()

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openrouter/free")
AI_WORKER_COUNT = 2
MODEL_SEMAPHORE = asyncio.Semaphore(AI_WORKER_COUNT)

CHAT_TIMEZONE_NAME = os.getenv("CHAT_TIMEZONE", "Asia/Novosibirsk")
CHAT_TIMEZONES = json.loads(os.getenv("CHAT_TIMEZONES", "{}"))
