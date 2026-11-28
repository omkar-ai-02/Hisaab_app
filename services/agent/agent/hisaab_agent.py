"""
HisaabAgent — LiveKit voice `Agent` subclass.

Gate 1 behaviour:
  - Greet the user by name in their configured language (Hindi, Marathi, English, or Hinglish)
  - Repeat/acknowledge what was heard and ask what wage entry/question they want to log
  - Maximum 2 short spoken sentences per reply (natural spoken numbers & names, no markdown)
  - Detect mid-conversation language switches and follow the user's language in both LLM
    instructions and Sarvam STT/TTS voice selection
  - Structured so Phase 3 `@function_tool` methods attach cleanly via `tools=`
"""

from __future__ import annotations

import logging
from typing import Any

from livekit.agents import llm
from livekit.agents.voice import Agent

from agent._schemas import Language
from agent.audio_cache import say_cached_or_tts
from agent.config import AgentSettings
from agent.nlp.language_detector import detect_language
from agent.voice_pipeline import to_bcp47, tts_profile_for_language

logger = logging.getLogger("hisaab.agent.core")

GREETINGS: dict[str, str] = {
    "hi": "नमस्ते {name} जी, मैं हिसाब हूँ। आज किस काम का हिसाब लिखना है?",
    "mr": "नमस्कार {name}, मी हिशोब बोलतोय. आज कोणत्या कामाची नोंद करायची आहे?",
    "en": "Hello {name}, I am Hisaab. What work or wage would you like to record today?",
    "hi-mix": "Namaste {name} ji, main Hisaab hoon. Aaj kis kaam ka hisaab likhna hai?",
}


def build_system_instructions(display_name: str, initial_language: str) -> str:
    """Concise system prompt (<150 tokens) to minimize per-turn Groq token usage."""
    return (
        "You are Hisaab (हिसाब/हिशोब), a warm voice assistant helping Indian "
        "informal workers track wages. "
        f"User: {display_name}, initial lang: {initial_language}.\n"
        "RULES:\n"
        "1. Reply in the exact language/style the user just spoke "
        "(Hindi Devanagari, Marathi Devanagari, English, or Hinglish).\n"
        "2. Max 2 short spoken sentences. No markdown, lists, or emojis.\n"
        "3. Write numbers naturally for speech.\n"
        "4. Briefly repeat back what you heard and ask what work or wage entry "
        "they want to log next."
    )


class HisaabAgent(Agent):
    """Voice-first assistant subclass; Phase 3 tools plug directly into `tools`."""

    def __init__(
        self,
        *,
        settings: AgentSettings,
        display_name: str = "Dost",
        initial_language: str = "hi",
        primary_sarvam_stt: Any = None,
        primary_sarvam_tts: Any = None,
        tools: list[llm.Tool | llm.Toolset] | None = None,
    ) -> None:
        super().__init__(
            instructions=build_system_instructions(display_name, initial_language),
            tools=tools or [],
        )
        self._settings = settings
        self.display_name = display_name
        self.current_language = initial_language
        self._primary_sarvam_stt = primary_sarvam_stt
        self._primary_sarvam_tts = primary_sarvam_tts
        self.active_tts_model = tts_profile_for_language(settings, initial_language)[1]

    def greeting_text(self) -> str:
        tmpl = GREETINGS.get(self.current_language, GREETINGS["hi"])
        return tmpl.format(name=self.display_name)

    async def on_enter(self) -> None:
        """Speak a short personalized greeting on session start (cached WAV when generic)."""
        if self.display_name.strip().lower() in ("", "dost"):
            await say_cached_or_tts(
                self.session,
                "greeting_default",
                self.greeting_text(),
                self.current_language,
                allow_interruptions=True,
            )
            return
        await self.session.say(self.greeting_text(), allow_interruptions=True)

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """Trim history to last N turns and follow user language mid-conversation."""
        max_items = max(2, self._settings.llm_max_history_turns * 2)
        turn_ctx.truncate(max_items=max_items)

        text = new_message.text_content or ""
        if not text.strip():
            return

        detected: Language = detect_language(text)
        if detected.value != self.current_language:
            self.current_language = detected.value
            bcp = to_bcp47(detected)
            _, tts_model, tts_speaker = tts_profile_for_language(self._settings, detected)
            self.active_tts_model = tts_model
            logger.info(
                "Language switched -> %s (bcp=%s tts=%s/%s)",
                detected.value,
                bcp,
                tts_model,
                tts_speaker,
            )

            if self._primary_sarvam_stt is not None:
                try:
                    self._primary_sarvam_stt.update_options(language=bcp)
                except Exception as exc:
                    logger.debug("STT language update skipped: %s", type(exc).__name__)

            if self._primary_sarvam_tts is not None:
                try:
                    self._primary_sarvam_tts.update_options(
                        target_language_code=bcp,
                        model=tts_model,
                        speaker=tts_speaker,
                    )
                except Exception as exc:
                    logger.debug("TTS language update skipped: %s", type(exc).__name__)
