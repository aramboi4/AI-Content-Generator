"""Adds voice-overs to the LogExpense tutorial recordings, one finished video per language.

  English  -> Kokoro "am_adam" (the Daily Cup of Goodness content voice)
  Filipino -> Gemini text-to-speech "Puck" (the LogExpense ad voice)

Each subtitle line (<name>.en.srt / <name>.fil.srt) is spoken starting at its subtitle time. A line too long
for its slot (until the next line starts) is sped up slightly to fit. Writes next to each recording:
  <name>.en.voiced.mp4 and <name>.fil.voiced.mp4  (with that language's subtitles as a selectable track)

Run from the AIContentGenerator folder with its venv:
  .venv/Scripts/python.exe tutorial-videos/recording-tools/add_voiceover.py [name ...] [--lang en|fil]
Spoken clips are cached in tutorial-videos/.voice-cache, so re-runs only voice lines that changed.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from acg.config import KOKORO_DIR, KOKORO_SPEED  # noqa: E402
from acg.media import FFMPEG, probe_duration  # noqa: E402

VIDEOS = Path(__file__).resolve().parents[1]
CACHE = VIDEOS / ".voice-cache"
SR = 48000
GAP = 0.15        # silence kept before the next line starts
MAX_SPEEDUP = 1.35  # beyond this the line would sound rushed: it's allowed to run on instead (warned)
EN_VOICE = "am_adam"
FIL_VOICE = "Puck"
FIL_STYLE = ("Say this in natural, conversational Filipino (Taglish), like a friendly Pinoy showing a friend how to "
             "use an app: warm, clear and upbeat, at a lively pace")


def read_srt(path: Path) -> list[tuple[float, float, str]]:
    def secs(t: str) -> float:
        h, m, s = t.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    lines = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        rows = block.strip().splitlines()
        start, end = (secs(x.strip()) for x in rows[1].split("-->"))
        lines.append((start, end, " ".join(r.strip() for r in rows[2:])))
    return lines


_kokoro = None


def speak_en(text: str, out: Path) -> None:
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        _kokoro = Kokoro(str(KOKORO_DIR / "kokoro-v1.0.onnx"), str(KOKORO_DIR / "voices-v1.0.bin"))
    audio, sr = _kokoro.create(text, voice=EN_VOICE, speed=KOKORO_SPEED, lang="en-us")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def speak_fil(text: str, out: Path) -> None:
    from acg import voice
    voice.GEMINI_TTS_STYLE["tl"] = FIL_STYLE
    voice._gemini_tts(text, FIL_VOICE, "tl", out)


def clip_for(lang: str, text: str) -> Path:
    """The spoken line, cached by language + voice + text, with leading/trailing silence trimmed."""
    key = hashlib.sha1(f"{lang}|{EN_VOICE if lang == 'en' else FIL_VOICE + FIL_STYLE}|{KOKORO_SPEED}|{text}"
                       .encode()).hexdigest()[:16]
    final = CACHE / f"{lang}_{key}.wav"
    if final.exists():
        return final
    CACHE.mkdir(exist_ok=True)
    raw = CACHE / f"{lang}_{key}.raw.wav"
    (speak_en if lang == "en" else speak_fil)(text, raw)
    trim = ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse")
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-af", trim,
                    "-ar", str(SR), "-ac", "1", str(final)], check=True)
    raw.unlink()
    return final


def load(path: Path, tempo: float) -> np.ndarray:
    af = f"atempo={tempo:.4f}," if tempo > 1.001 else ""
    pcm = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-af", af + "anull",
                          "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(pcm, dtype=np.float32)


def make(folder: Path, lang: str) -> None:
    name = folder.name
    video, srt = folder / f"{name}.mp4", folder / f"{name}.{lang}.srt"
    if not (video.exists() and srt.exists()):
        print(f"  skip {name} ({lang}): missing {video.name if not video.exists() else srt.name}")
        return
    total = probe_duration(video)
    lines = read_srt(srt)
    track = np.zeros(int((total + 1) * SR), dtype=np.float32)
    print(f"  {name} ({lang}): {len(lines)} lines")
    for i, (start, _end, text) in enumerate(lines):
        clip = clip_for(lang, text)
        slot = (lines[i + 1][0] if i + 1 < len(lines) else total) - start - GAP
        dur = probe_duration(clip)
        tempo = min(max(dur / slot, 1.0), MAX_SPEEDUP)
        if dur / slot > MAX_SPEEDUP:
            print(f"    ! line {i + 1} is {dur:.1f}s for a {slot:.1f}s slot - it runs into the next line")
        elif tempo > 1.001:
            print(f"    line {i + 1}: sped up {tempo:.2f}x to fit {slot:.1f}s")
        audio = load(clip, tempo)
        at = int(start * SR)
        end = min(at + len(audio), len(track))
        track[at:end] += audio[:end - at]
    track = np.clip(track[:int(total * SR)] * 0.95, -1, 1)
    wav = CACHE / f"track_{name}_{lang}.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((track * 32767).astype(np.int16).tobytes())
    out = folder / f"{name}.{lang}.voiced.mp4"
    iso = "eng" if lang == "en" else "fil"
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-i", str(wav),
                    "-i", str(srt), "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "160k", "-c:s", "mov_text", "-metadata:s:a:0", f"language={iso}",
                    "-metadata:s:s:0", f"language={iso}", "-movflags", "+faststart", str(out)],
                   check=True)
    wav.unlink()
    print(f"    -> {out.relative_to(VIDEOS)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*", help="tutorial folder names (default: all)")
    ap.add_argument("--lang", choices=["en", "fil"], action="append", help="default: both")
    args = ap.parse_args()
    folders = ([VIDEOS / n for n in args.names] if args.names else
               sorted(p for p in VIDEOS.iterdir() if p.is_dir() and (p / f"{p.name}.mp4").exists()))
    for lang in args.lang or ["en", "fil"]:
        for folder in folders:
            make(folder, lang)


if __name__ == "__main__":
    main()
