"""
Mock STT / TTS / LLM providers for unit tests and local offline runs.

Activated when ``AgentSettings.mock_providers = True`` (MOCK_PROVIDERS=true).
Zero paid API calls, zero Sarvam cost.

The mocks are built from MagicMock/AsyncMock so they present the same interface
as the real providers without subclassing LiveKit's tightly-coupled streaming
internals (which require conn_options, event channels, asyncio tasks, etc.).

Usage in tests::

    from unittest.mock import MagicMock
    from agent.mock_providers import make_mock_stt, make_mock_tts, make_mock_llm

    stt  = make_mock_stt()
    tts  = make_mock_tts()
    lm   = make_mock_llm()

Usage in voice_pipeline::

    if settings.mock_providers:
        return PipelineComponents(
            stt=build_stt_fallback([make_mock_stt()]),
            ...
        )
"""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

logger = logging.getLogger("hisaab.agent.mock_providers")

# Canned utterances returned by MockSTT in round-robin
_CANNED_UTTERANCES = [
    "Aaj Sharma madam ke yahan 4 ghante kaam kiya, 500 rupaye mile.",
    "Is mahine kitna baaki hai?",
    "Sharma ji ka hisaab batao.",
]


def make_mock_stt() -> MagicMock:
    """
    Return a MagicMock that quacks like ``livekit.agents.stt.STT``.

    ``recognize()`` is an async method that returns a fake ``SpeechEvent``
    with a final-transcript alternative.
    ``streaming_supported`` returns False.
    """
    mock = MagicMock(name="MockSTT")
    mock.streaming_supported = False
    _idx = [0]

    async def _recognize(*args, **kwargs):
        from livekit.agents import stt

        text = _CANNED_UTTERANCES[_idx[0] % len(_CANNED_UTTERANCES)]
        _idx[0] += 1
        logger.debug("MockSTT | utterance: %s", text)
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="hi-IN", text=text)],
        )

    mock.recognize = AsyncMock(side_effect=_recognize)
    mock.aclose = AsyncMock()
    mock.update_options = MagicMock()
    return mock


def make_mock_tts() -> MagicMock:
    """
    Return a MagicMock that quacks like ``livekit.agents.tts.TTS``.

    ``synthesize()`` returns an async context manager that yields
    a single ``SynthesizedAudio`` frame of 50ms silence (8kHz PCM).
    """
    mock = MagicMock(name="MockTTS")
    mock.streaming_supported = False
    mock.sample_rate = 8000
    mock.num_channels = 1

    # 50ms silence at 8kHz 16-bit = 800 samples x 2 bytes
    silence = bytes(1600)

    def _synthesize(text, **kwargs):
        stream_mock = MagicMock()
        stream_mock.__aenter__ = AsyncMock(return_value=stream_mock)
        stream_mock.__aexit__ = AsyncMock(return_value=False)

        async def _aiter():
            from livekit.agents.tts import SynthesizedAudio

            yield SynthesizedAudio(request_id="mock", frame=silence)

        stream_mock.__aiter__ = lambda self: _aiter()
        logger.debug("MockTTS | synthesizing (silence) for: %r", text[:30])
        return stream_mock

    mock.synthesize = MagicMock(side_effect=_synthesize)
    mock.aclose = AsyncMock()
    mock.update_options = MagicMock()
    return mock


def make_mock_llm() -> MagicMock:
    """
    Return a MagicMock that quacks like ``livekit.agents.llm.LLM``.

    ``chat()`` returns an async context manager that yields a single
    ``ChatChunk`` with a canned ``log_wage_entry`` tool call.
    """
    mock = MagicMock(name="MockLLM")

    canned_args = (
        '{"employer":"Sharma madam","date":"today","hours":4,'
        '"amount_earned":500,"amount_paid":0,"amount_pending":500,"notes":""}'
    )

    def _chat(**kwargs):
        stream_mock = MagicMock()
        stream_mock.__aenter__ = AsyncMock(return_value=stream_mock)
        stream_mock.__aexit__ = AsyncMock(return_value=False)

        async def _aiter():
            from livekit.agents import llm

            yield llm.ChatChunk(
                request_id="mock",
                choices=[
                    llm.Choice(
                        delta=llm.ChoiceDelta(
                            role="assistant",
                            tool_calls=[
                                llm.ToolCall(
                                    id="mock_tc_1",
                                    type="function",
                                    function=llm.ToolCallFunction(
                                        name="log_wage_entry",
                                        arguments=canned_args,
                                    ),
                                )
                            ],
                        )
                    )
                ],
            )

        stream_mock.__aiter__ = lambda self: _aiter()
        logger.debug("MockLLM | emitting canned log_wage_entry tool call")
        return stream_mock

    mock.chat = MagicMock(side_effect=_chat)
    mock.aclose = AsyncMock()
    return mock


# Type aliases used in voice_pipeline.py
MockSTT = MagicMock
MockTTS = MagicMock
MockLLM = MagicMock
