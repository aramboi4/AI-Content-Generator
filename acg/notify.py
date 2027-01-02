"""Send each finished video + its captions to your phone via a free Telegram bot."""
from __future__ import annotations

import html
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import requests

from .config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

if TYPE_CHECKING:  # a broken writer import must not stop failure alerts from being sent
    from .writer import VideoPackage

MAX_VIDEO_BYTES = 49 * 1024 * 1024  # bot upload limit is 50 MB


# Ads go only to the product's Facebook page (not YouTube, Instagram or TikTok), posted by hand from the phone.
FB_POSTING_GUIDE = """🇵🇭 <b>Before posting this ad on the logexpense.site Facebook page</b>
1. Post it from the <b>Facebook phone app</b>, switched to the page, as a <b>Reel</b>, from the PH, with no VPN.
2. Paste the caption. On Facebook the logexpense.site link in it is clickable.
3. Turn on the <b>AI label</b> (Add AI label / AI info) before posting.
4. Add a location if Facebook offers it (e.g. Manila or your city).
5. Reply to the first comments within the first hour. It helps the post spread.
6. Paid "Boost" is the only way to pick a country. Skip it until you're monetized."""


def facebook_caption(pkg: VideoPackage, website: str) -> str:
    """The Instagram caption, with "link in bio" swapped for the real link, since links work on Facebook."""
    import re
    text = re.sub(r"(?i)[ \t]*\blink (sa|in) (bio|profile)\b[.!]?", "", pkg.instagram.full_caption())
    if f"//{website}" in text:
        return text
    bare = re.compile(rf"(?<![/\w.]){re.escape(website)}\b")
    if bare.search(text):  # the site is already named: make that mention the link
        return bare.sub(f"https://{website}", text, count=1)
    return text.replace("\n\n", f"\n👉 https://{website}\n\n", 1) if "\n\n" in text else f"{text}\n👉 https://{website}"


def compress_for_telegram(video: Path, out: Path, target_mb: float = 45) -> Path | None:
    """Re-encodes to fit under Telegram's 50 MB bot limit (bitrate sized to the duration)."""
    from .media import FFMPEG, probe_duration

    dur = max(probe_duration(video), 1)
    v_kbps = int(target_mb * 8 * 1024 / dur) - 230  # leave room for the 192k audio + container
    # The audio is copied as-is: re-encoding it again here lowered the quality of what gets posted.
    proc = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
                           "-c:v", "libx264", "-preset", "medium", "-b:v", f"{v_kbps}k", "-maxrate", f"{v_kbps}k",
                           "-bufsize", f"{v_kbps * 2}k", "-pix_fmt", "yuv420p", "-c:a", "copy",
                           "-movflags", "+faststart", str(out)], capture_output=True, text=True)
    return out if proc.returncode == 0 and out.exists() else None


def enabled() -> bool:
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


def _api(method: str, **kwargs) -> dict:
    r = requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}", timeout=300, **kwargs)
    body = r.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {body.get('description')}")
    return body["result"]


def _send_text(text: str) -> None:
    _api("sendMessage", data={"chat_id": TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML",
                              "disable_web_page_preview": "true"})


def send_video(video: Path, pkg: VideoPackage, youtube_url: str | None = None, when: str | None = None,
               note: str | None = None, posting_guide: str | None = None, facebook_caption: str | None = None) -> None:
    """facebook_caption: an ad for the Facebook page only - just that caption is sent, no TikTok/Instagram ones."""
    title = html.escape(pkg.tiktok.on_screen_title)
    yt = f"\nYouTube: {youtube_url}" + (f" (goes public {when})" if when else " (public now)") if youtube_url else ""
    run = _run_link()
    source = (f'\nMade by: <a href="{run}">daily GitHub run</a>' if run
              else "\nMade by: a test on the laptop (not a scheduled run)")
    where = "the Facebook page" if facebook_caption else "TikTok/Instagram"
    post = (f"\n📅 <b>Post on {where}: {html.escape(when)}</b>" if when
            else f"\n📅 <b>Post on {where}: now</b>" if youtube_url or (facebook_caption and run)
            else "\n📅 Not scheduled (test video) - don't post unless you want to")
    header = f"🎬 <b>{title}</b>{post}\n{html.escape(pkg.topic)}{html.escape(yt)}{source}"
    send = video
    if video.stat().st_size > MAX_VIDEO_BYTES:
        # Too big for a Telegram bot: send a compressed copy now, and the full-quality download link
        # (the GitHub run's artifact) follows from the workflow once it's uploaded.
        mb = video.stat().st_size / 1024 / 1024
        link = ("the full-quality download link follows in the next message" if os.getenv("GITHUB_RUN_ID")
                else f"full-quality file: {video}")
        header += f"\n⚠️ The video is {mb:.0f} MB (Telegram's limit is 50 MB) - this is a compressed copy; {link}."
        send = compress_for_telegram(video, video.with_name("video_telegram.mp4"))
        (video.parent.parent / ".telegram_oversize").write_text(f"{mb:.0f}", encoding="utf-8")
    if send and send.stat().st_size <= MAX_VIDEO_BYTES:
        with open(send, "rb") as f:
            _api("sendVideo", data={"chat_id": TELEGRAM_CHAT_ID, "caption": header, "parse_mode": "HTML",
                                    "supports_streaming": "true", "width": 1080, "height": 1920},
                 files={"video": (send.name, f, "video/mp4")})
    else:
        _send_text(header)
    # Each caption in its own message inside <code>, so one tap copies it.
    if facebook_caption:
        _send_text(f"📘 <b>Facebook caption</b> (tap to copy)\n<code>{html.escape(facebook_caption)}</code>")
        _send_text("✅ Cover: pick the first frame (title is on it). Turn on the AI label."
                   + (f"\n{html.escape(note)}" if note else ""))
    else:
        _send_text(f"📱 <b>TikTok caption</b> (tap to copy)\n<code>{html.escape(pkg.tiktok.full_caption())}</code>")
        _send_text(f"📸 <b>Instagram caption</b> (tap to copy)\n<code>{html.escape(pkg.instagram.full_caption())}</code>")
        _send_text("✅ Cover: pick the first frame (title is on it). Turn on the AI-content label on both apps."
                   + (f"\n{html.escape(note)}" if note else ""))
    if posting_guide:  # already HTML
        _send_text(posting_guide)


def find_chat_id() -> str | None:
    """Chat id of the most recent message sent to the bot (used once during setup)."""
    updates = _api("getUpdates")
    chats = [u["message"]["chat"] for u in updates if "message" in u]
    return str(chats[-1]["id"]) if chats else None


# ---- health alerts -------------------------------------------------------------------------

STAGES = {
    "research": "YouTube trend lookup",
    "script": "writing the script (Gemini)",
    "voice": "voiceover (Inworld / Kokoro)",
    "lengthen": "adding scenes to reach 30 seconds (Gemini)",
    "footage": "stock footage (Pixabay)",
    "render": "video rendering (FFmpeg)",
    "upload": "YouTube upload",
}


def diagnose(stage: str, exc: BaseException) -> tuple[str, str]:
    """Best guess at which service broke and what to do about it."""
    text = f"{type(exc).__name__}: {exc}".lower()
    if "invalid_grant" in text or "refresherror" in text or "token is missing or revoked" in text:
        return ("🔑 YouTube login expired or was revoked",
                "On the laptop: delete token.json, run any 'acg make ... --upload' to sign in again, then paste "
                "the new token.json into the YT_TOKEN_JSON GitHub secret.")
    if "quotaexceeded" in text or ("quota" in text and stage in ("upload", "research")):
        return ("YouTube daily API quota used up", "It resets at midnight Pacific time - the next run should work.")
    if "uploadlimitexceeded" in text:
        return ("YouTube upload limit reached for the channel", "Wait 24 hours; YouTube limits uploads per day.")
    if stage in ("script", "lengthen") or "genai" in text or "gemini" in text:
        if "disconnected" in text or "remoteprotocolerror" in text or "connecterror" in text or "timeout" in text:
            return ("Connection to Gemini dropped", "Temporary network problem - the next scheduled run should work.")
        if "429" in text or "resource_exhausted" in text:
            return ("Gemini free-tier limit reached", "Usually resets within a day. If it keeps happening, check "
                    "limits at https://aistudio.google.com")
        if "404" in text or "not_found" in text:
            return ("Gemini model retired", "Google removed the model - set ACG_MODEL to a current one (ask Claude).")
        if "api key" in text or "permission" in text or "401" in text or "403" in text:
            return ("Gemini API key rejected", "Create a new key at https://aistudio.google.com/apikey and update "
                    "GEMINI_API_KEY in .env and GitHub secrets.")
        return ("Gemini (script writer) error", "Often temporary (servers busy). If it repeats, check the log.")
    if stage == "voice":
        return ("Voice generation failed (Inworld / Kokoro / Piper)",
                "Kokoro runs on GitHub's machine, so this is unusual - send the log to Claude.")
    if stage == "footage":
        return ("Pixabay footage error", "Check the key at https://pixabay.com/api/docs/ (PIXABAY_API_KEY).")
    if stage == "render":
        return ("Video rendering (FFmpeg) failed", "Likely a code issue - send the log to Claude.")
    if stage == "upload":
        return ("YouTube upload failed", "Check YouTube Studio and the log; the video is still in the GitHub run.")
    return ("Unexpected error", "Send the log to Claude.")


def _run_link() -> str:
    import os
    if os.getenv("GITHUB_RUN_ID"):
        return f"{os.getenv('GITHUB_SERVER_URL')}/{os.getenv('GITHUB_REPOSITORY')}/actions/runs/{os.getenv('GITHUB_RUN_ID')}"
    return ""


def send_failure(what: str, stage: str, exc: BaseException) -> None:
    problem, fix = diagnose(stage, exc)
    link = _run_link()
    _send_text(f"❌ <b>{html.escape(what)} failed</b>\n"
               f"Step: {html.escape(STAGES.get(stage, stage))}\n"
               f"Problem: {html.escape(problem)}\n"
               f"Fix: {html.escape(fix)}\n\n"
               f"<code>{html.escape(f'{type(exc).__name__}: {exc}'[:500])}</code>"
               + (f"\n\n🔁 {html.escape(os.environ['ACG_RETRY_NOTE'])}" if os.getenv("ACG_RETRY_NOTE") else "")
               + (f'\n\n<a href="{link}">Open the full log</a>' if link else ""))


def send_warnings(what: str, warnings: list[str]) -> None:
    _send_text(f"⚠️ <b>{html.escape(what)}: made, with warnings</b>\n" +
               "\n".join(f"• {html.escape(w)}" for w in warnings))
