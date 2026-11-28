"""
HisaabAgent — LiveKit voice `Agent` subclass.

Phase 3 behaviour:
  - Greet the user by name in their configured language (Hindi, Marathi, English, or Hinglish)
  - Hard-gated ledger tools (`propose_entry`, `correct_draft`, `cancel_draft`,
    `confirm_entry`, `get_dues`, `list_entries`) wired via `HisaabTools`
  - Captures `last_user_transcript` & detected language BEFORE tool calls execute so
    number grounding & confirmation lexicon checks are 100% deterministic
  - Enforces compact prompt + max 6 turns of history (`ChatContext.truncate`)
"""

from __future__ import annotations

import logging
from typing import Any

from livekit.agents import llm
from livekit.agents.llm.tool_context import find_function_tools
from livekit.agents.voice import Agent

from agent._schemas import Language
from agent.audio_cache import say_cached_or_tts
from agent.config import AgentSettings
from agent.nlp.language_detector import detect_language
from agent.rag.retriever import redact_sensitive_ids
from agent.tools import HisaabTools, LedgerSessionState, build_compact_tools_prompt
from agent.voice_pipeline import to_bcp47, tts_profile_for_language

logger = logging.getLogger("hisaab.agent.core")

GREETINGS: dict[str, str] = {
    "hi": "नमस्ते, बोलिए।",
    "mr": "नमस्कार, सांगा.",
    "en": "Hello, go ahead.",
    "hi-mix": "नमस्ते, बोलिए।",
}


def build_system_instructions(
    display_name: str,
    initial_language: str,
    employer_names: list[str] | None = None,
) -> str:
    """Compact (<200 tokens) prompt with injection-safe DATA boundary for employers/notes."""
    return build_compact_tools_prompt(employer_names or [], initial_language)


class HisaabAgent(Agent):
    """Voice-first assistant subclass with hard-gated Phase 3 ledger tools."""

    def __init__(
        self,
        *,
        settings: AgentSettings,
        display_name: str = "Dost",
        initial_language: str = "hi",
        primary_sarvam_stt: Any = None,
        primary_sarvam_tts: Any = None,
        tools_state: LedgerSessionState | None = None,
        employer_names: list[str] | None = None,
        tools: list[llm.Tool | llm.Toolset] | None = None,
    ) -> None:
        attached_tools = tools
        if attached_tools is None and tools_state is not None:
            attached_tools = find_function_tools(HisaabTools(tools_state))

        super().__init__(
            instructions=build_system_instructions(
                display_name, initial_language, employer_names=employer_names
            ),
            tools=attached_tools or [],
        )
        self._settings = settings
        self.display_name = display_name
        self.current_language = initial_language
        self._primary_sarvam_stt = primary_sarvam_stt
        self._primary_sarvam_tts = primary_sarvam_tts
        self.tools_state = tools_state
        self.transcript_turns: list[dict[str, str]] = []
        self.active_tts_model = tts_profile_for_language(settings, initial_language)[1]
        self.should_greet: bool = True
        self.greeted: bool = False

    def greeting_text(self) -> str:
        return GREETINGS.get(self.current_language, GREETINGS["hi"])

    async def maybe_play_greeting(self) -> bool:
        """Play the cached 2-3 word greeting at most once when allowed (`greet != 'false'`)."""
        if self.greeted or not self.should_greet:
            return False
        self.greeted = True
        await say_cached_or_tts(
            self.session,
            "greeting_default",
            self.greeting_text(),
            self.current_language,
            allow_interruptions=True,
        )
        return True

    async def on_enter(self) -> None:
        """Speak cached greeting only on explicit first mic tap (never on prewarm/greet=false)."""
        await self.maybe_play_greeting()

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """Trim history, update hard-gate transcript context, and follow language switches."""
        max_items = max(2, self._settings.llm_max_history_turns * 2)
        turn_ctx.truncate(max_items=max_items)

        text = new_message.text_content or ""
        if not text.strip():
            return

        detected: Language = detect_language(text)
        if self.tools_state is not None:
            self.tools_state.last_user_transcript = text
            self.tools_state.language = detected.value

        self.transcript_turns.append({"role": "user", "text": redact_sensitive_ids(text)})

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
