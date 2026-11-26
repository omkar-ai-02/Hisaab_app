"""
Live Probe 3(b): Sarvam STT + TTS comparison probe.
- TTS: bulbul:v3 vs bulbul:v4-flash (with Marathi voice), plus codec streaming TTFA comparison.
- STT: saaras:v3 vs saaras:v4, mode='transcribe' vs mode='codemix', on Hindi, Marathi, Hinglish.
Saves generated audio under scripts/probes/output/ (gitignored).
Run manually (NOT in CI):
    services/agent/.venv/Scripts/python.exe scripts/probes/probe_sarvam.py
Never prints secrets.
"""

from __future__ import annotations

import asyncio
import io
import json
import sys
import time
import wave
from pathlib import Path

import aiohttp
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "agent"))

from livekit import agents, rtc  # noqa: E402
from livekit.plugins import sarvam  # noqa: E402
from livekit.plugins.sarvam.models import BULBUL_V4_FLASH_SPEAKERS  # noqa: E402

from agent.config import load_agent_settings  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent / "output"
OUT_DIR.mkdir(parents=True, exist_ok=True)

PHRASES = {
    "hi": ("hi-IN", "नमस्ते, आज शर्मा मैडम के यहाँ चार घंटे काम के दो हज़ार रुपये बाकी हैं।"),
    "mr": ("mr-IN", "नमस्कार, आज शर्मा मॅडमकडे चार तास कामाचे दोन हजार रुपये बाकी आहेत."),
    "hinglish": ("hi-IN", "Aaj Sharma madam ke yahan 4 ghante kaam kiya, 2000 baaki hai."),
}


def _frames_to_wav(frames: list[rtc.AudioFrame], path: Path) -> tuple[float, int]:
    """Write LiveKit AudioFrames to a WAV file and return (duration_sec, sample_rate)."""
    if not frames:
        return 0.0, 0
    sr = frames[0].sample_rate
    ch = frames[0].num_channels
    pcm = b"".join(bytes(f.data) for f in frames)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm)
    dur = len(pcm) / (2 * ch * sr)
    return dur, sr


def _resample_to_16k(frames: list[rtc.AudioFrame]) -> rtc.AudioFrame:
    """Concatenate frames and downsample/resample to 16kHz mono AudioFrame for STT."""
    sr = frames[0].sample_rate
    pcm = np.frombuffer(b"".join(bytes(f.data) for f in frames), dtype=np.int16).astype(np.float32)
    if sr != 16000:
        new_len = int(len(pcm) * 16000 / sr)
        x_old = np.linspace(0, 1, len(pcm), endpoint=False)
        x_new = np.linspace(0, 1, new_len, endpoint=False)
        pcm = np.interp(x_new, x_old, pcm)
    out_bytes = np.clip(pcm, -32768, 32767).astype(np.int16).tobytes()
    return rtc.AudioFrame(
        data=out_bytes,
        sample_rate=16000,
        num_channels=1,
        samples_per_channel=len(out_bytes) // 2,
    )


async def probe_tts(api_key: str, session: aiohttp.ClientSession) -> dict[str, list[rtc.AudioFrame]]:
    print("\n=== TTS Probe: bulbul:v3 vs bulbul:v4-flash + Codecs ===")
    print("Available Marathi v4-flash speakers:", [s for s in BULBUL_V4_FLASH_SPEAKERS if "_mr_" in s])

    configs = [
        # (name, model, lang, speaker, codec, phrase_key)
        ("v3_hi_pooja_mp3", "bulbul:v3", "hi-IN", "pooja", "mp3", "hi"),
        ("v3_hi_pooja_linear16", "bulbul:v3", "hi-IN", "pooja", "linear16", "hi"),
        ("v3_hi_pooja_wav", "bulbul:v3", "hi-IN", "pooja", "wav", "hi"),
        ("v3_mr_pooja_linear16", "bulbul:v3", "mr-IN", "pooja", "linear16", "mr"),
        ("v4_mr_ishita_linear16", "bulbul:v4-flash", "mr-IN", "ishita_mr_conversational", "linear16", "mr"),
        ("v4_mr_nilesh_linear16", "bulbul:v4-flash", "mr-IN", "nilesh_mr_conversation", "linear16", "mr"),
        ("v4_hi_ritu_linear16", "bulbul:v4-flash", "hi-IN", "ritu_hi_conversation", "linear16", "hi"),
        ("v3_hinglish_pooja_linear16", "bulbul:v3", "hi-IN", "pooja", "linear16", "hinglish"),
        ("v4_hinglish_ritu_linear16", "bulbul:v4-flash", "hi-IN", "ritu_hi_conversation", "linear16", "hinglish"),
    ]

    saved_frames: dict[str, list[rtc.AudioFrame]] = {}
    for name, model, lang, speaker, codec, pkey in configs:
        _, text = PHRASES[pkey]
        tts = sarvam.TTS(
            target_language_code=lang,
            model=model,
            speaker=speaker,
            output_audio_codec=codec,
            api_key=api_key,
            http_session=session,
        )
        t0 = time.perf_counter()
        ttfa_ms: float | None = None
        frames: list[rtc.AudioFrame] = []
        err: str | None = None
        try:
            stream = tts.stream()
            stream.push_text(text)
            stream.flush()
            stream.end_input()
            async for ev in stream:
                if ev.frame:
                    if ttfa_ms is None:
                        ttfa_ms = (time.perf_counter() - t0) * 1000
                    frames.append(ev.frame)
            await stream.aclose()
        except Exception as exc:
            err = f"{type(exc).__name__}: {str(exc)[:180]}"
        finally:
            await tts.aclose()

        total_ms = (time.perf_counter() - t0) * 1000
        out_path = OUT_DIR / f"{name}.wav"
        dur, sr = _frames_to_wav(frames, out_path) if frames else (0.0, 0)
        if frames:
            saved_frames[name] = frames
        print(
            f"  {name:30s} | ttfa={str(round(ttfa_ms,1))+'ms' if ttfa_ms else 'ERR':>8s} "
            f"| total={total_ms:6.1f}ms | audio={dur:4.2f}s@{sr}Hz | file={out_path.name if frames else '-'} "
            f"{'| err=' + err if err else ''}"
        )
    return saved_frames


async def probe_stt(
    api_key: str,
    session: aiohttp.ClientSession,
    saved_frames: dict[str, list[rtc.AudioFrame]],
) -> None:
    print("\n=== STT Probe: saaras:v3 vs saaras:v4 (transcribe vs codemix) ===")
    clips = {
        "hi": ("hi-IN", _resample_to_16k(saved_frames["v3_hi_pooja_linear16"])),
        "mr": ("mr-IN", _resample_to_16k(saved_frames["v4_mr_ishita_linear16"])),
        "hinglish": ("hi-IN", _resample_to_16k(saved_frames["v3_hinglish_pooja_linear16"])),
    }

    for pkey, (lang, frame16k) in clips.items():
        print(f"\n--- Phrase [{pkey}] ref={PHRASES[pkey][1]} ---")
        for model in ("saaras:v3", "saaras:v4"):
            for mode in ("transcribe", "codemix"):
                stt_rest = sarvam.STT(
                    language=lang,
                    model=model,
                    mode=mode,
                    api_key=api_key,
                    http_session=session,
                )
                t0 = time.perf_counter()
                err = None
                transcript = ""
                try:
                    ev = await stt_rest.recognize(frame16k)
                    transcript = ev.alternatives[0].text if ev.alternatives else ""
                except Exception as exc:
                    err = f"{type(exc).__name__}: {str(exc)[:150]}"
                finally:
                    await stt_rest.aclose()
                ms = (time.perf_counter() - t0) * 1000
                print(f"  REST     {model:10s} {mode:10s} | {ms:6.1f}ms | {transcript!r} {err or ''}")

        # Streaming WebSocket (STTRealtime)
        for model in ("saaras:v3-realtime", "saaras:v4"):
            for mode in ("transcribe", "codemix"):
                stt_ws = sarvam.STTRealtime(
                    language=lang,
                    model=model,
                    mode=mode,
                    endpointing="vad",
                    api_key=api_key,
                    http_session=session,
                )
                t0 = time.perf_counter()
                err = None
                finals: list[str] = []
                try:
                    stream = stt_ws.stream(language=lang)
                    # Push in 20ms chunks like real microphone
                    raw = bytes(frame16k.data)
                    chunk_bytes = 640  # 20ms @ 16kHz 16-bit mono
                    for off in range(0, len(raw), chunk_bytes):
                        seg = raw[off : off + chunk_bytes]
                        stream.push_frame(
                            rtc.AudioFrame(
                                data=seg,
                                sample_rate=16000,
                                num_channels=1,
                                samples_per_channel=len(seg) // 2,
                            )
                        )
                    # Pad 800ms silence to trigger server-side VAD EOT
                    silence = b"\x00" * (16000 * 2 // 10 * 8)
                    stream.push_frame(
                        rtc.AudioFrame(
                            data=silence,
                            sample_rate=16000,
                            num_channels=1,
                            samples_per_channel=len(silence) // 2,
                        )
                    )
                    stream.flush()
                    stream.end_input()
                    async for ev in stream:
                        if ev.type == agents.stt.SpeechEventType.FINAL_TRANSCRIPT:
                            if ev.alternatives:
                                finals.append(ev.alternatives[0].text)
                    await stream.aclose()
                except Exception as exc:
                    err = f"{type(exc).__name__}: {str(exc)[:150]}"
                finally:
                    await stt_ws.aclose()
                ms = (time.perf_counter() - t0) * 1000
                print(f"  REALTIME {model:18s} {mode:10s} | {ms:6.1f}ms | {' '.join(finals)!r} {err or ''}")


async def main() -> None:
    settings = load_agent_settings()
    async with aiohttp.ClientSession() as session:
        saved = await probe_tts(settings.sarvam_api_key, session)
        if saved:
            await probe_stt(settings.sarvam_api_key, session, saved)


if __name__ == "__main__":
    asyncio.run(main())
