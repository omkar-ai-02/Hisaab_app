"""
Compatibility shim for shared schemas when `services/agent` is built standalone
(e.g., `lk agent create` / `lk agent deploy` Docker context = `services/agent`).
"""

from __future__ import annotations

try:
    from packages.shared.schemas import Language
except ModuleNotFoundError:
    from enum import Enum

    class Language(str, Enum):  # type: ignore[no-redef]
        HINDI = "hi"
        MARATHI = "mr"
        ENGLISH = "en"
        HINGLISH = "hi-mix"


__all__ = ["Language"]
