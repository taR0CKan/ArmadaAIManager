"""Per-process switches for passive message ingestion, keyed by Telegram chat."""

_blocked_chat_ids: set[int] = set()


def toggle_passive_reading(chat_id: int) -> bool:
    """Toggle passive ingestion and return the new blocked state."""
    if chat_id in _blocked_chat_ids:
        _blocked_chat_ids.remove(chat_id)
        return False
    _blocked_chat_ids.add(chat_id)
    return True


def is_passive_reading_blocked(chat_id: int) -> bool:
    return chat_id in _blocked_chat_ids
