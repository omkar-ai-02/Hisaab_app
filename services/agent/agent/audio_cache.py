"""
Pre-generated WAV phrase cache helper for zero-cost Sarvam TTS playback.

Fixed system phrases (budget limits, idle/session timeouts, default greetings,
error messages) are pre-rendered to `services/agent/agent/audio_cache/{lang}/{key}.wav`
by `scripts/generate_cached_audio.py` and streamed directly via LiveKit
`AgentSession.say(text, audio=...)` without hitting Sarvam TTS at runtime.
"""

from __future__ import annotations

import logging
import wave
from collections.abc import AsyncIterable
from pathlib import Path

from livekit import rtc

logger = logging.getLogger("hisaab.agent.audio_cache")

AUDIO_CACHE_DIR = Path(__file__).resolve().parent / "audio_cache"

# Canonical fixed phrases (single source of truth shared with generate_cached_audio.py)
CACHED_PHRASES: dict[str, dict[str, str]] = {
    "hi": {
        "greeting_default": "नमस्ते दोस्त जी, मैं हिसाब हूँ। आज किस काम का हिसाब लिखना है?",
        "daily_limit": "आज की आवाज़ सीमा पूरी हो गई है। कृपया कल फिर आइए।",
        "already_active": "आपका एक कॉल पहले से चालू है। कृपया पुराना कॉल बंद करें।",
        "service_busy": "अभी सभी लाइनें व्यस्त हैं। कृपया थोड़ी देर बाद कोशिश करें।",
        "idle_timeout": "कोई आवाज़ नहीं मिली, मैं अभी सत्र बंद कर रही हूँ। जरूरत हो तो फिर बोलिए।",
        "jwt_expired": "आपका सत्र समाप्त हो गया है। कृपया ऐप को फिर से खोलें।",
        "max_session_length": "इस कॉल का अधिकतम समय पूरा हो गया है। नया कॉल शुरू करने के लिए माइक दबाएँ।",
        "tts_cap_reached": "इस कॉल की आवाज़ सीमा पूरी हो गई है। बाकी जानकारी ऐप स्क्रीन पर देखें।",
        "error_generic": "माफ़ कीजिए, कुछ तकनीकी दिक्कत आ गई। कृपया थोड़ी देर बाद फिर बोलें।",
    },
    "mr": {
        "greeting_default": "नमस्कार मित्र, मी हिशोब बोलतोय. आज कोणत्या कामाची नोंद करायची आहे?",
        "daily_limit": "आजची आवाज मर्यादा संपली आहे. कृपया उद्या पुन्हा या.",
        "already_active": "तुमचा एक कॉल आधीच सुरू आहे. कृपया जुना कॉल बंद करा.",
        "service_busy": "सध्या सर्व लाईन्स व्यस्त आहेत. कृपया थोड्या वेळाने प्रयत्न करा.",
        "idle_timeout": "काही आवाज आला नाही, मी आता सत्र बंद करत आहे. गरज असल्यास पुन्हा बोला.",
        "jwt_expired": "तुमचे सत्र संपले आहे. कृपया ॲप पुन्हा उघडा.",
        "max_session_length": "या कॉलची कमाल वेळ संपली आहे. नवीन कॉलसाठी माइक दाबा.",
        "tts_cap_reached": "या कॉलची आवाज मर्यादा संपली आहे. पुढील माहिती ॲप स्क्रीनवर पहा.",
        "error_generic": "माफ करा, तांत्रिक अडचण आली आहे. कृपया थोड्या वेळाने पुन्हा बोला.",
    },
    "en": {
        "greeting_default": (
            "Hello friend, I am Hisaab. What work or wage would you like to record today?"
        ),
        "daily_limit": "Your daily voice limit is reached. Please try again tomorrow.",
        "already_active": "You already have an active voice session. Please close it first.",
        "service_busy": "All voice lines are busy right now. Please try again in a moment.",
        "idle_timeout": (
            "I did not hear anything, so I am ending this session. Tap the mic anytime."
        ),
        "jwt_expired": "Your session has expired. Please reopen the app to continue.",
        "max_session_length": (
            "This session reached its maximum length. Tap the mic to start a new session."
        ),
        "tts_cap_reached": (
            "This session reached its speech limit. Please check your screen for details."
        ),
        "error_generic": "Sorry, something went wrong. Please try again in a moment.",
    },
}


def normalize_cache_lang(lang: str) -> str:
    """Map internal language code ('hi', 'hi-mix', 'mr', 'en') to cache folder name."""
    val = (lang or "hi").lower()
    if val.startswith("mr"):
        return "mr"
    if val.startswith("en"):
        return "en"
    return "hi"


def get_cached_wav_path(phrase_key: str, lang: str) -> Path | None:
    """Return path to cached WAV if it exists and is non-empty, else None."""
    norm = normalize_cache_lang(lang)
    path = AUDIO_CACHE_DIR / norm / f"{phrase_key}.wav"
    if path.is_file() and path.stat().st_size > 44:
        return path
    return None


def iter_cached_wav_frames(
    phrase_key: str,
    lang: str,
    *,
    chunk_ms: int = 20,
) -> AsyncIterable[rtc.AudioFrame] | None:
    """
    Return an AsyncIterable[rtc.AudioFrame] for a pre-generated WAV phrase,
    or None if no cached WAV exists for (phrase_key, lang).
    """
    wav_path = get_cached_wav_path(phrase_key, lang)
    if wav_path is None:
        return None

    async def _frames() -> AsyncIterable[rtc.AudioFrame]:
        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            num_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            if sampwidth != 2:
                logger.warning("Unexpected WAV sample width %d in %s", sampwidth, wav_path.name)
                return
            samples_per_chunk = max(1, int(sample_rate * chunk_ms / 1000))
            while True:
                raw = wf.readframes(samples_per_chunk)
                if not raw:
                    break
                samples = len(raw) // (num_channels * sampwidth)
                if samples <= 0:
                    break
                yield rtc.AudioFrame(
                    data=raw,
                    sample_rate=sample_rate,
                    num_channels=num_channels,
                    samples_per_channel=samples,
                )

    return _frames()


async def say_cached_or_tts(
    session,
    phrase_key: str,
    text: str,
    lang: str,
    *,
    allow_interruptions: bool = False,
) -> bool:
    """
    Play pre-generated WAV audio via `session.say(text, audio=...)` if cached,
    saving Sarvam TTS cost; otherwise fall back to `session.say(text)`.
    Returns True if cached audio was used.
    """
    audio_iter = iter_cached_wav_frames(phrase_key, lang)
    if audio_iter is not None:
        logger.debug("Playing cached WAV key=%s lang=%s", phrase_key, normalize_cache_lang(lang))
        await session.say(text, audio=audio_iter, allow_interruptions=allow_interruptions)
        return True
    await session.say(text, allow_interruptions=allow_interruptions)
    return False
