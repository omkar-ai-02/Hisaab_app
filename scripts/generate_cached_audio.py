"""
Pre-generate fixed Sarvam TTS WAV phrases into `services/agent/agent/audio_cache/`.

Idempotent: skips any phrase whose `.wav` file already exists (>44 bytes).
Uses Sarvam REST TTS (`output_audio_codec="wav"`, `speech_sample_rate=22050`)
with the exact per-language models/speakers configured in `AgentSettings`.

Usage:
    services/agent/.venv/Scripts/python.exe scripts/generate_cached_audio.py
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "agent"))

from agent.audio_cache import AUDIO_CACHE_DIR, CACHED_PHRASES  # noqa: E402
from agent.config import load_agent_settings  # noqa: E402
from agent.voice_pipeline import tts_profile_for_language  # noqa: E402

SARVAM_TTS_REST_URL = "https://api.sarvam.ai/text-to-speech"


def synthesize_wav(
    client: httpx.Client,
    *,
    api_key: str,
    text: str,
    bcp47_lang: str,
    model: str,
    speaker: str,
) -> bytes:
    payload = {
        "text": text,
        "target_language_code": bcp47_lang,
        "model": model,
        "speaker": speaker,
        "speech_sample_rate": 22050,
        "output_audio_codec": "wav",
        "enable_preprocessing": True,
    }
    resp = client.post(
        SARVAM_TTS_REST_URL,
        headers={
            "api-subscription-key": api_key,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30.0,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Sarvam TTS HTTP {resp.status_code}: {resp.text[:200]}")
    audios = resp.json().get("audios") or []
    if not audios:
        raise RuntimeError("Sarvam TTS response missing 'audios'")
    return base64.b64decode(audios[0])


def main() -> None:
    settings = load_agent_settings()
    generated = 0
    skipped = 0
    total_chars = 0

    with httpx.Client() as client:
        for lang, phrases in CACHED_PHRASES.items():
            bcp47, model, speaker = tts_profile_for_language(settings, lang)
            lang_dir = AUDIO_CACHE_DIR / lang
            lang_dir.mkdir(parents=True, exist_ok=True)

            for key, text in phrases.items():
                out_path = lang_dir / f"{key}.wav"
                if out_path.is_file() and out_path.stat().st_size > 44:
                    skipped += 1
                    continue

                wav_bytes = synthesize_wav(
                    client,
                    api_key=settings.sarvam_api_key,
                    text=text,
                    bcp47_lang=bcp47,
                    model=model,
                    speaker=speaker,
                )
                out_path.write_bytes(wav_bytes)
                generated += 1
                total_chars += len(text)
                print(
                    f"  [OK] {lang}/{key}.wav ({len(wav_bytes) // 1024} KB, "
                    f"model={model}, speaker={speaker})"
                )

    print(
        f"\nDone: generated={generated}, skipped={skipped}, "
        f"chars_synthesized={total_chars}, output_dir={AUDIO_CACHE_DIR}"
    )


if __name__ == "__main__":
    main()
