"""Gemini (free tier) calls: live trend research, then the script + per-platform post copy."""
import json
import os
import random
import re
import time
from datetime import date

import httpx
import requests
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

from .config import CLAUDE_BIN, CLAUDE_MODEL, USE_CLAUDE, GEMINI_API_KEY, GEMINI_API_KEY_2, GROQ_API_KEY, INWORLD_API_KEY, MODEL

class _KeyFallbackModels:
    """Same call as client.models.generate_content, but when a key hits its limit (429) for a model, the backup key
    (GEMINI_API_KEY_2, from another Google project with its own free allowance) is used for that model from then on."""

    def __init__(self, clients: list[genai.Client]):
        self._clients = clients
        self._spent: set[tuple[int, str]] = set()  # (key number, model) that hit their limit this run

    def generate_content(self, *, model: str, **kwargs):
        last = len(self._clients) - 1
        for i, c in enumerate(self._clients):
            if (i, model) in self._spent and i < last:
                continue
            try:
                return c.models.generate_content(model=model, **kwargs)
            except errors.APIError as e:
                if e.code != 429 or i == last:
                    raise
                self._spent.add((i, model))
                print(f"    {model}: Gemini key {i + 1} reached its limit, switching to key {i + 2}...")


class _KeyFallbackClient:
    def __init__(self, keys: list[str]):
        # A time limit, so a request that never answers moves on to the next model or backup instead of hanging.
        self.models = _KeyFallbackModels([genai.Client(api_key=k, http_options=types.HttpOptions(timeout=120_000))
                                          for k in keys])


client = _KeyFallbackClient([k for k in (GEMINI_API_KEY, GEMINI_API_KEY_2) if k] or [GEMINI_API_KEY])
YOUTUBE_ONLY_TAGS = re.compile(r"#(?:youtube)?shorts?(?:feed|video)?\b", re.IGNORECASE)

# Free-tier models get busy (503) or rate limited (429); fall back through these.
MODELS = list(dict.fromkeys([MODEL, "gemini-3.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]))


def _generate(contents, config: types.GenerateContentConfig | None = None, rounds: int = 3):
    """Calls Gemini, retrying across free models on busy/rate-limit errors and dropped connections."""
    last = None
    for attempt in range(rounds):
        for model in MODELS:
            try:
                return client.models.generate_content(model=model, contents=contents, config=config)
            except errors.APIError as e:
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                last = e
                print(f"    {model} unavailable ({e.code}), trying next model...")
            except (httpx.TransportError, ConnectionError) as e:  # e.g. "Server disconnected without a response"
                last = e
                print(f"    {model} connection dropped ({type(e).__name__}), trying again...")
        if attempt + 1 < rounds:
            time.sleep(20 * (attempt + 1))
    raise last


# Backup writers when every Gemini model fails: free, OpenAI-compatible APIs, tried in this order.
BACKUPS = [
    ("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY,
     ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]),
    # GitHub Models works inside GitHub Actions with the workflow's own token (permissions: models: read).
    ("GitHub Models", "https://models.github.ai/inference/chat/completions", os.getenv("GITHUB_TOKEN", ""),
     ["openai/gpt-4o-mini"]),
]
LAST_WRITER = "Gemini"  # which service wrote the last script (reported in Telegram when it's a backup)
CLAUDE_FAILED = ""  # why Claude couldn't write, if it couldn't (reported in Telegram)


def _claude_program() -> str:
    import shutil
    from pathlib import Path
    if CLAUDE_BIN or shutil.which("claude"):
        return CLAUDE_BIN or shutil.which("claude")
    # On the laptop: the copy that comes with the Claude Code VS Code extension (most recently installed first)
    bundled = sorted((Path.home() / ".vscode" / "extensions").glob(
        "anthropic.claude-code-*/resources/native-binary/claude*"), key=lambda p: p.stat().st_mtime, reverse=True)
    return str(bundled[0]) if bundled else ""


def claude_available() -> bool:
    """Claude writes the scripts when the Claude Code CLI is installed and signed in to the user's Claude
    subscription: CLAUDE_CODE_OAUTH_TOKEN (GitHub runs) or a saved `claude` login (the laptop)."""
    from pathlib import Path
    signed_in = bool(os.getenv("CLAUDE_CODE_OAUTH_TOKEN")) or (Path.home() / ".claude" / ".credentials.json").exists()
    return USE_CLAUDE and signed_in and bool(_claude_program())


def _claude_json(prompt: str, schema: type[BaseModel]) -> BaseModel:
    """One non-interactive Claude Code run (no tools, nothing saved) that returns JSON matching `schema`."""
    import subprocess
    import tempfile

    cmd = [_claude_program(), "-p", "--output-format", "json",
           "--json-schema", json.dumps(schema.model_json_schema()),
           "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
           "--system-prompt", "You write scripts and captions for short vertical videos. Follow the user's rules "
                              "exactly and answer only with the requested JSON."]
    if CLAUDE_MODEL:
        cmd += ["--model", CLAUDE_MODEL]
    with tempfile.TemporaryDirectory() as empty:  # an empty folder: no project files or settings to pick up
        run = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                             timeout=600, cwd=empty)
    try:
        out = json.loads(run.stdout)
    except json.JSONDecodeError:
        raise RuntimeError((run.stderr or run.stdout or f"exit code {run.returncode}").strip()[:200]) from None
    if out.get("is_error") or "structured_output" not in out:
        raise RuntimeError(str(out.get("result") or out.get("subtype") or "no JSON in the answer")[:200])
    return schema.model_validate(out["structured_output"])


def _backup_json(url: str, key: str, model: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
    system = ("Reply with ONLY a JSON object (no markdown, no commentary) that matches this JSON schema. "
              "Include EVERY required field at every level.\n" + json.dumps(schema.model_json_schema()))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    for attempt in range(4):
        r = requests.post(url, timeout=180, headers={"Authorization": f"Bearer {key}"},
                          json={"model": model, "temperature": 0.8, "response_format": {"type": "json_object"},
                                "messages": messages})
        if r.status_code == 429 and attempt < 3:  # per-minute free limit: wait as told, then retry
            wait = min(float(r.headers.get("retry-after", 20) or 20), 60)
            print(f"    {model} rate-limited, waiting {wait:.0f}s...")
            time.sleep(wait)
            continue
        if r.status_code == 400 and "validate json" in r.text.lower() and attempt < 3:  # model emitted broken JSON
            messages = messages[:2] + [{"role": "user", "content": "Your last reply was not valid JSON. Reply with "
                                                                    "one complete, valid JSON object only."}]
            continue
        if not r.ok:
            raise RuntimeError(f"{r.status_code}: {r.text[:200]}")
        text = re.sub(r"^```(?:json)?|```$", "", r.json()["choices"][0]["message"]["content"].strip()).strip()
        try:
            return schema.model_validate_json(text)
        except Exception as e:  # missing/invalid fields: show the model exactly what to fix
            if attempt == 3:
                raise
            messages += [{"role": "assistant", "content": text},
                         {"role": "user", "content": f"That JSON is incomplete or invalid:\n{str(e)[:1500]}\n"
                                                     "Return the COMPLETE corrected JSON object with every required "
                                                     "field filled in."}]


def _structured(prompt: str, schema: type[BaseModel], claude: bool = True) -> BaseModel:
    """Asks Claude (the user's subscription) for JSON matching `schema`; if Claude can't (subscription or sign-in
    ended, usage limit reached), asks Gemini, then Groq, then GitHub Models, so an outage doesn't stop the daily
    video. claude=False skips Claude for small checks that aren't script writing."""
    global LAST_WRITER, CLAUDE_FAILED
    if claude and not CLAUDE_FAILED and claude_available():  # after one failure, Gemini for the rest of the run
        try:
            result = _claude_json(prompt, schema)
            LAST_WRITER = "Claude"
            return result
        except Exception as e:
            CLAUDE_FAILED = f"{type(e).__name__}: {str(e)[:160]}"
            print(f"    Claude couldn't write ({CLAUDE_FAILED}) - using Gemini")
    try:
        resp = _generate(prompt, types.GenerateContentConfig(response_mime_type="application/json",
                                                             response_schema=schema))
        result = resp.parsed if isinstance(resp.parsed, schema) else schema.model_validate_json(resp.text or "{}")
        LAST_WRITER = "Gemini"
        return result
    except Exception as gemini_error:
        errors_seen = [f"Gemini: {type(gemini_error).__name__}: {str(gemini_error)[:120]}"]
    for name, url, key, models in BACKUPS:
        if not key:
            continue
        for model in models:
            try:
                print(f"    Gemini failed - writing with {name} ({model})...")
                result = _backup_json(url, key, model, prompt, schema)
                LAST_WRITER = f"{name} ({model})"
                return result
            except Exception as e:
                errors_seen.append(f"{name} {model}: {type(e).__name__}: {str(e)[:120]}")
    raise RuntimeError("All script writers failed: " + " | ".join(errors_seen))


class Scene(BaseModel):
    narration: str = Field(description="What the voiceover says in this scene (1-2 short sentences)")
    visual_queries: list[str] = Field(description=(
        "2-3 stock-footage searches from specific to generic, each 1-2 common words naming something "
        "visible (noun first), e.g. ['octopus', 'coral reef', 'ocean']"))
    image_prompt: str = Field(description=(
        "One-sentence image prompt showing exactly what this scene's narration says: who/what is shown, action, "
        "setting, camera framing. If the main character appears, write 'the character' (their look is defined "
        "separately)."))
    shows_app: bool = Field(default=False, description=(
        "Ads only: true when a person is using the product's app on a smartphone or laptop in this scene"))
    device: str = Field(default="phone", description="Ads only, when shows_app: 'phone' or 'laptop'")
    app_screen: str = Field(default="", description=(
        "Ads only, when shows_app: the app page on the screen, the one this line talks about"))


class YouTubePost(BaseModel):
    title: str = Field(description=(
        "Max 90 chars, curiosity-driven, ends with #Shorts; asks only a question the script answers"))
    description: str = Field(description="2-3 lines + hashtags on the last line")
    tags: list[str] = Field(description="10-15 search tags, no '#'")


class SocialPost(BaseModel):
    on_screen_title: str = Field(description=(
        "Max 6 words, shown over the first 3 seconds and used as the cover: a curiosity hook, not a topic label"))
    caption: str = Field(description="Full post caption, ending with the hashtags (they must appear in this text)")
    hashtags: list[str] = Field(description="The hashtags used, each starting with '#'")

    def full_caption(self) -> str:
        """Caption ready to paste: appends any hashtags the model left out of the caption text."""
        caption = YOUTUBE_ONLY_TAGS.sub("", self.caption)  # #shorts etc. look out of place on TikTok/IG
        caption = re.sub(r"[ \t]{2,}", " ", caption).strip()
        present = {w.lower().rstrip(".,!?") for w in caption.split() if w.startswith("#")}
        tags = [t if t.startswith("#") else f"#{t}" for t in self.hashtags]
        missing = [t for t in tags if t.lower() not in present and not YOUTUBE_ONLY_TAGS.fullmatch(t)]
        return f"{caption}\n\n{' '.join(missing)}" if missing else caption


class VideoPackage(BaseModel):
    topic: str
    subject: str = Field(default="", description=(
        "What this video is about, as identifying facts: the named people or animals, the place and the year of the "
        "story or event (e.g. 'Nan Hauser, humpback whale, tiger shark, Cook Islands, 2017'), or the main subject "
        "of the facts (e.g. 'deep ocean trenches: Mariana Trench, pressure, anglerfish'). For ads: the situation "
        "and characters (e.g. 'siblings Carla and Mark repaying Tita Lorna')."))
    character: str = Field(description=(
        "Visual description of the main recurring character (exact age, hair, face, outfit colors), 1-2 sentences. "
        "Always state a number or range for the age (e.g. 'a man in his early 20s'). A 'young' person is a late teen "
        "or early-20s adult, never a child; make them a child or baby only when the story explicitly says so. "
        "For fact videos with no character, describe a friendly narrator character (e.g. a curious woman in her "
        "early 20s)."))
    scenes: list[Scene]
    youtube: YouTubePost
    tiktok: SocialPost
    instagram: SocialPost
    best_posting_times: str = Field(description="Recommended posting windows per platform, with timezone")
    trend_notes: str = Field(description="Trending sounds/formats/hashtags worth using and why; flag anything unverified")


def research_trends(niche: str, topic: str | None) -> str:
    """Ask Gemini to search Google for what's trending now. Returns "" if search grounding isn't available."""
    focus = f'the topic "{topic}"' if topic else "a strong video topic"
    prompt = (
        f"Today is {date.today().isoformat()}. I make faceless short-form videos in the niche: {niche}.\n"
        f"Search the web for what is trending RIGHT NOW to help me pick {focus} and write post copy.\n\n"
        "Report concisely:\n"
        "1. Trending/high-performing hashtags for this niche on TikTok, Instagram Reels and YouTube Shorts "
        "(separate lists; note which are broad vs niche).\n"
        "2. Current trending sounds or formats relevant to this niche, if any.\n"
        "3. Current platform rules that affect captions (hashtag limits, caption length, AI-content labels).\n"
        "4. If no topic was given: 5 topic ideas currently getting attention in this niche.\n"
        "Only report what your searches support; say when something is unverified."
    )
    try:
        resp = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
        )  # no fallback loop: search quota is all-or-nothing per account
        return (resp.text or "").strip()
    except Exception as e:  # free-tier quota or grounding not enabled: carry on without it
        print(f"    Web search research unavailable ({type(e).__name__}: {str(e)[:120]}) - continuing without it.")
        return ""


STYLE_RULES = {
    "facts": """- 7-10 scenes, about {words} words of narration total.
- Scene 1 is the hook and must stop the scroll within 2 seconds (hook type for this video is given below).
- One fact per scene, building to the most surprising one last. Early on (scene 1 or 2), promise that the last
  fact is the strangest, in natural words, and keep that promise.
- Facts must be accurate and widely verifiable; skip anything you are unsure of.
- {ending}""",
    "story": """- 7-11 scenes, about {words} words of narration total, told as one short story.
- Scene 1 is the hook and must pull the viewer in within 2 seconds (hook type for this video is given below).
- Structure: setup -> struggle -> turning point -> lesson. Keep the lesson to one sentence at the end.
  Hold back how it turned out until the turning point, so the viewer has to stay to find out.
- Warm, simple, emotional language; no cliches like "little did they know".
- If it's about a real person or event, every detail must be true and well documented. Never invent dramatic
  moments, weather, dangers or dialogue for effect; the true events are the story.
  If it's a parable or fictional, the narration must make that clear within the first two scenes, in natural,
  varied wording (e.g. "Legend says...", "As the parable goes...", "In a village somewhere, the tale says..."),
  and topic must start with "Parable:". Never present an invented story as true.
- {ending}""",
    "ad": """- 6-8 scenes, about {words} words of narration total: a short ad for the product in the brief below.
- Structure: hook (a relatable money problem, in the viewer's own words, in the first 2 seconds) -> make it
  sting with one specific, familiar moment -> the product as the simple fix, on screen by scene 3 or 4,
  showing 1-2 specific features from the brief -> the concrete result (what's different now: no more
  arguing, everyone sees the same numbers, the due date isn't missed) -> a payoff line.
- The viewer should feel "that's me" in scene 1. Never open with the product name or with "Introducing". The spoken call to action (website) is added
  automatically after your last scene, so don't say the website or "link in bio" yourself.
- Pick ONE angle for this ad (a specific audience + problem + feature) and put it in `topic`, e.g.
  "Ad: roommates arguing over who paid the electric bill -> shared workspace".
- Only claim what the brief lists as available. Never invent statistics, reviews, user counts, or prices.
  Mention it's free to start. Never mention features the brief lists as not available yet.
- Talk to the viewer ("you"), conversational, like a friend recommending it - not a TV announcer.
- In 1-2 scenes where the product is shown, set shows_app true and set app_screen to the app page that
  shows what that scene's line talks about, one of: {screens}. The line must clearly be about that page
  (logging a payment -> the transactions page, subscriptions or expenses -> the matching monthly summary
  page, a loan -> the loans page, and so on).
  Set device "phone" and make image_prompt a person holding a smartphone upright with its screen facing the
  camera, the phone large and clearly visible in the frame, the screen plain, bright and blank. Or, at most
  once, when the scene fits a desk (working from home, an office, studying), set device "laptop" and make
  image_prompt an over-the-shoulder view from behind a person at a laptop, looking past their shoulder at
  the open laptop, its screen facing the camera, large and clearly visible, plain, bright and blank (from the
  front, the camera would only see the laptop's back). The real app screen is added onto it afterwards.
  All other scenes: shows_app false, and their image_prompt must not show any phone, laptop or computer
  screen.""",
}
# How the script must end; the matching call to action is added afterwards in code.
ENDING_RULES = {
    "facts": {
        "question": "The final scene is a short, specific question to the viewer about the facts (it must end with "
                    "'?'). Don't mention comments - that's added automatically.",
        "statement": "The final scene is a short, punchy payoff line (a statement, NOT a question). A follow-for-more "
                     "call to action is added after it automatically.",
    },
    "story": {
        "question": "End with the lesson in one sentence, then a final short question that asks viewers how it "
                    "applies to their life (it must end with '?'). Don't mention comments - that's added automatically.",
        "statement": "The final scene is the lesson itself, stated as a strong, memorable line - NOT a question. "
                     "A follow-for-more call to action is added after it automatically.",
    },
}
WORDS_PER_SECOND = {"facts": 2.6, "story": 2.3, "ad": 2.5}


HOOKS = {
    "facts": [
        "a bold claim that sounds impossible but is true",
        "a direct question to the viewer about something they think they know",
        "a 'stop doing X' or 'you've been doing X wrong' line",
        "a striking number or comparison",
        "a challenge: 'bet you didn't know this one'",
        "start mid-fact, with no intro - the most surprising detail first",
        "a 'what would happen if...' scenario",
        "a myth the viewer believes, then 'that's wrong'",
    ],
    "story": [
        "drop the viewer into the most tense moment, then rewind",
        "open with a line of dialogue",
        "open with the ending or the twist, then explain how it happened",
        "a vivid sensory detail of one small moment",
        "a question the main character faced",
        "a surprising fact about a real person before their story",
        "a short, striking statement about life that the story will prove",
        "a time-and-place opener: a specific year, place, and person",
    ],
    "ad": [
        "a relatable 'POV:' moment (e.g. 'POV: it's rent day and nobody remembers who paid last month')",
        "a direct question about a money problem the viewer has",
        "a short, overheard-style line of dialogue in an argument about money",
        "a 'stop doing X' line about tracking money in group chats or notebooks",
        "a surprising, everyday money moment the viewer recognizes",
        "a 'here's how we finally stopped fighting about money' opener",
    ],
}


# Keeping viewers watching to the end: Shorts and TikTok show a video to more people when most viewers stay.
RETENTION_RULES = {
    "en": """- Keep viewers to the end (they swipe away in the first 2 seconds, and again whenever nothing new
  happens):
  - Scene 1 (the hook) is at most 12 words and opens a question the viewer wants answered. Answer it only near
    the end. No intro, greeting or background before the hook.
  - Every 2-3 scenes, end a scene with a short re-hook that raises the stakes or promises something better
    ahead (e.g. "But that's not even the strange part.", "Then it got worse.", "Wait for the last one.").
    Vary the wording; never use the same one twice in a video.
  - Every scene adds something new: no filler, no repeating what was already said.
  - The final scene pays off the hook, so the ending feels earned and leads naturally back to the start.
  - The hook, on_screen_title and YouTube title all promise the SAME answer, and the script gives exactly that
    answer, stated plainly. If the title asks "Why did X happen?", the ending says why X happened, not a
    different fact about the topic. Write the ending first, then the title and hook that lead to it.
  - on_screen_title (shown over the first 3 seconds) is a curiosity line that makes the viewer want the answer
    (e.g. "He was 14. Nobody believed him.", "This one sounds fake"), not a plain topic label, and not the
    same words as the first line.
""",
    "tl": """- Keep viewers to the end (they swipe away in the first 2 seconds, and again whenever nothing new
  happens):
  - Scene 1 (the hook) is at most 12 words and opens a question the viewer wants answered. Answer it only near
    the end. No intro, greeting or background before the hook.
  - Every 2-3 scenes, end a scene with a short re-hook in natural Taglish that raises the stakes or promises
    something better ahead (e.g. "Pero teka, may mas malala pa.", "Dito na nagbago ang lahat.", "Hintayin
    mo 'yung huli."). Vary the wording; never use the same one twice in a video.
  - Every scene adds something new: no filler, no repeating what was already said.
  - The final scene pays off the hook, so the ending feels earned.
  - The hook, on_screen_title and YouTube title all promise the SAME answer, and the script gives exactly that
    answer, stated plainly. If the title asks "Bakit...?", the ending says exactly why.
  - on_screen_title (shown over the first 3 seconds) is a curiosity line in Taglish that makes the viewer want
    the answer, not a plain topic label, and not the same words as the first line.
""",
}


FORMATS = {"facts": "fun facts", "story": "short inspiring story", "ad": "short product ad"}
# `--niche auto` picks one of these at random for each video (niche -> extra writing rules).
TOPIC_MIX = {
    "facts": {
        "fun facts": "",
        "feel-good science": (
            "Feel-good science: real, well-established research on how kindness, gratitude, nature, friendship, "
            "laughter, music, sleep or helping others lifts people's mood and wellbeing. Say 'studies suggest' or "
            "'researchers found' instead of overclaiming. Keep to mood, stress, focus and social connection: no "
            "claims about pain, immunity, disease, lifespan or other physical health, and no medical advice, "
            "diagnoses, cures or supplements."),
    },
    "story": {
        "short inspiring stories": "",
        "kind animals": (
            "Kind animals: a true, well-documented story or behavior of animals showing kindness, loyalty, care or "
            "cooperation, toward each other or toward people (e.g. elephants comforting a grieving herd member). "
            "The animal is the main character. Every detail must be documented; never invent events. "
            "Prefer animals helping each other or adults: skip stories about injured or endangered children. "
            "It's not a parable, so the topic must not start with 'Parable:'."),
        "kindness traditions around the world": (
            "Kindness traditions around the world: one real tradition of kindness from a specific culture, told as a "
            "short story of how it works and why it matters (e.g. Filipino bayanihan, neighbors carrying a house "
            "together; Italy's caffe sospeso, a coffee paid ahead for a stranger). About one time in three, pick a "
            "tradition from the Philippines. Clothes, places and customs must be accurate; no stereotypes. "
            "It's not a parable, so the topic must not start with 'Parable:'."),
    },
}
PRIVACY_CHANCE = 0.4  # share of ads that include the brief's privacy reassurance
# Words per second relative to the Microsoft voice; set to ~1.3 by the CLI when the faster Inworld voice
# (Clive/Dennis) will be used, so videos come out near the target length for the actual voice.
VOICE_PACE = 1.0


_CTA_SENTENCE = re.compile(r"[^.!?]*\b(follow|subscribe|like and share|hit the bell|in the comments)\b[^.!?]*[.!?]\s*$",
                           re.IGNORECASE)


def fix_narration(scenes: list, character: str) -> None:
    """Safety net: "the character" is image-prompt wording and must never be spoken."""
    female = re.search(r"\b(woman|girl|female|she|her|lady|grandmother|mother)\b", character, re.IGNORECASE)
    pronoun = "she" if female else "he"
    for scene in scenes:
        scene.narration = re.sub(r"\bThe character\b", pronoun.capitalize(), scene.narration)
        scene.narration = re.sub(r"\bthe character\b", pronoun, scene.narration, flags=re.IGNORECASE)


def strip_cta(text: str) -> str:
    """Removes a trailing follow/subscribe/comments sentence the model added on its own."""
    stripped = _CTA_SENTENCE.sub("", text).strip()
    return stripped or text


class RepeatCheck(BaseModel):
    repeat_of: str = Field(description="The number of the posted video it repeats; empty if it's new")


def find_repeat(pkg: VideoPackage, style: str, past: list[str]) -> str:
    """Returns the past video this one retells (same real story, person, animal or event, or the same facts subject),
    even under a reworded title or told from another angle; "" if it's new. Raises if no writer is available."""
    if not past:
        return ""
    same = ("the same real story, person, animal, event or parable. A retelling with other details, another "
            "angle (the rescuer's side instead of the rescued one's), a new title or new pictures still counts "
            if style == "story" else "mostly the same subject or the same headline facts ")
    script = " ".join(s.narration for s in pkg.scenes)
    numbered = [f"{i}. {t}" for i, t in enumerate(past, 1)]
    prompt = (f'New video:\n  topic: "{pkg.topic}"\n  about: "{pkg.subject}"\n  script: "{script}"\n\n'
              "Videos already posted (facts and stories):\n" + "\n".join(numbered)
              + f"\n\nDoes the new video tell {same}as one of the posted videos? Judge by who and what it is about "
                "(names, animals, place, year, event), not the wording. If yes, set repeat_of to that video's number "
                "only (e.g. \"12\"); if no, leave repeat_of empty.")
    global LAST_WRITER
    writer = LAST_WRITER  # keep reporting who wrote the script, not who did this check
    try:
        found = _structured(prompt, RepeatCheck).repeat_of.strip().rstrip(".")
    finally:
        LAST_WRITER = writer
    m = re.match(r"\d+", found)
    if m and 1 <= int(m.group()) <= len(past):
        return past[int(m.group()) - 1]
    return found if found in past else next((t for t in past if found and found.lower() in t.lower()), "")


class PayoffCheck(BaseModel):
    pays_off: bool = Field(description="True if the script clearly answers what the titles and hook promise")
    problem: str = Field(default="", description="If not: what is promised and what the script answers instead")
    youtube_title: str = Field(default="", description="If not: a new YouTube title the script does answer")
    on_screen_title: str = Field(default="", description="If not: a new on-screen title (max 6 words)")


def fix_payoff(pkg: VideoPackage, language: str = "en") -> str:
    """Checks that the script answers the question its titles and hook raise (a title asking "Why trains came
    before bicycles" with a script explaining why the bicycle was invented doesn't). If it doesn't, the titles
    are changed to promise what the script does answer (the narration is left alone).
    Returns what was wrong, or "" if it was fine. Raises if no writer is available."""
    lines = "\n".join(f"  {i}. {s.narration}" for i, s in enumerate(pkg.scenes, 1))
    prompt = (f'YouTube title: "{pkg.youtube.title}"\nOn-screen title (first 3 seconds): '
              f'"{pkg.tiktok.on_screen_title}"\nScript, one line per scene:\n{lines}\n\n'
              "A viewer reads the titles and hears the first line, then watches to the end for the answer. "
              "Does the script actually give the answer the titles and first line promise, stated clearly (the same "
              "question, not a related fact about the same topic)? Be strict. If yes, set pays_off true and leave the "
              "rest empty. If not, explain the gap in problem, and write a new youtube_title (max 90 chars, curiosity-"
              "driven, ending with #Shorts) and on_screen_title (max 6 words, no emojis) that promise exactly what the "
              "script answers. "
              + ("Write in the same natural Filipino (Taglish) as the script." if language == "tl" else ""))
    global LAST_WRITER
    writer = LAST_WRITER  # keep reporting who wrote the script, not who did this check
    try:
        check = _structured(prompt, PayoffCheck)
    finally:
        LAST_WRITER = writer
    if check.pays_off:
        return ""
    if check.youtube_title.strip():
        title = check.youtube_title.strip()
        pkg.youtube.title = title if title.endswith("#Shorts") else f"{title} #Shorts"
    if check.on_screen_title.strip():
        pkg.tiktok.on_screen_title = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F]", "",
                                            check.on_screen_title).strip()
    return check.problem.strip() or "the titles promised something the script didn't answer"


def similar_ad(pkg: VideoPackage, past_scripts: list[str]) -> str:
    """The earlier ad script this one copies too closely (same opening line, or mostly the same words); ""
    if it's fresh. A plain text comparison, so it works without any AI service."""
    import difflib

    def norm(t: str) -> str:
        return re.sub(r"[^\w ]", "", t.lower())
    script = norm(" ".join(s.narration for s in pkg.scenes))
    first = norm(pkg.scenes[0].narration) if pkg.scenes else ""
    for old in past_scripts:
        o = norm(old)
        if (first and o.startswith(first)) or difflib.SequenceMatcher(None, script, o, autojunk=False).ratio() > 0.5:
            return old
    return ""


FILIPINO_RULES = """- Language: natural, conversational Filipino, the way people in Metro Manila actually talk and post online:
  everyday Tagalog mixed with the English words Filipinos normally say in English (Taglish), e.g.
  "Ubos na naman ang sweldo bago mag-kinsenas?", "I-track mo lahat ng gastos ninyo sa isang app."
  Write it the way a Filipino copywriter would from scratch. Never translate an English draft word for word.
- Avoid deep or formal Tagalog nobody says in daily life (e.g. "salapi", "nais", "mangyaring", "kasangkapan",
  "talaan ng gastusin", "pamamahala ng pananalapi"). Use common words and spellings (sweldo, gastos, utang,
  ipon, bayarin, padala). Keep in English: brand names, the website, feature names from the brief, and words
  like budget, expenses, bills, app, workspace, loan, track.
- narration, on_screen_title, the YouTube title and description, and the captions are all in this Filipino.
  image_prompt and visual_queries stay in English (they go to image and stock-search tools).
- Short sentences, no emojis, no stage directions."""
SPOKEN = {"en": "plain spoken English", "tl": "natural conversational Filipino (Taglish), never word-for-word translated"}


class FilipinoPolish(BaseModel):
    narrations: list[str] = Field(description="Every narration line, same count and order as given")
    on_screen_title: str
    youtube_title: str
    tiktok_caption: str
    instagram_caption: str


def polish_filipino(pkg: VideoPackage, brief: str = "") -> int:
    """A second pass by a 'native Manila copywriter' that rewrites lines that sound translated, formal or
    unnatural. Changes pkg in place; returns how many narration lines changed (0 if the check failed)."""
    data = {"narrations": [s.narration for s in pkg.scenes], "on_screen_title": pkg.tiktok.on_screen_title,
            "youtube_title": pkg.youtube.title, "tiktok_caption": pkg.tiktok.caption,
            "instagram_caption": pkg.instagram.caption}
    prompt = (
        "You are a native Filipino copywriter from Metro Manila who writes viral TikTok ads. Review this ad copy. "
        "Rewrite any phrase that sounds like Google Translate, textbook or formal (malalim) Tagalog, or awkward, "
        "into what a Filipino would actually say: natural everyday Tagalog with common English words mixed in "
        "(Taglish). The TikTok and Instagram captions must be Filipino too: rewrite any English-only sentence "
        "in them (e.g. \"Free to start! Link in bio.\" -> \"Libreng magsimula! Link sa bio.\"). Leave lines "
        "that already sound natural unchanged.\n"
        "Rules: keep the meaning, every claim and every peso amount; add no new claims; keep each line about the "
        "same length; keep brand names, the website and hashtags exactly as they are; keep the YouTube title "
        "ending with #Shorts; no emojis in on_screen_title; return exactly the same number of narration lines in "
        "the same order.\n"
        + (f"Also check every claim against the product brief below. Rewrite any line that claims something the "
           f"brief says is not available or must not be said (e.g. instant or real-time updates) so it only says "
           f"what the brief allows.\n<brief>\n{brief}\n</brief>\n" if brief else "")
        + "\n" + json.dumps(data, ensure_ascii=False, indent=2))
    fixed = _structured(prompt, FilipinoPolish)
    if len(fixed.narrations) != len(pkg.scenes) or not all(n.strip() for n in fixed.narrations):
        return 0
    changed = 0
    for scene, line in zip(pkg.scenes, fixed.narrations):
        changed += scene.narration.strip() != line.strip()
        scene.narration = line.strip()
    pkg.tiktok.on_screen_title = fixed.on_screen_title or pkg.tiktok.on_screen_title
    # The title-card fonts have no emoji, so they'd show as empty boxes.
    pkg.tiktok.on_screen_title = re.sub(r"[\U0001F000-\U0001FFFF☀-➿️]", "",
                                        pkg.tiktok.on_screen_title).strip()
    if fixed.youtube_title.rstrip().endswith("#Shorts"):
        pkg.youtube.title = fixed.youtube_title
    pkg.tiktok.caption = fixed.tiktok_caption or pkg.tiktok.caption
    pkg.instagram.caption = fixed.instagram_caption or pkg.instagram.caption
    return changed


def write_package(niche: str, topic: str | None, research: str, target_seconds: int, style: str = "facts",
                  avoid: list[str] = (), avoid_hooks: list[str] = (), brief: str = "",
                  website: str = "", ending: str = "statement", not_again: list[str] = (),
                  avoid_scripts: list[str] = (),
                  language: str = "en") -> VideoPackage:
    """ending: "question" (last line asks viewers something) or "statement" (last line is the lesson/payoff)."""
    hook = random.choice(HOOKS[style])
    recent = "\n".join(f"  - {h}" for h in avoid_hooks)
    # Inworld's Clive/Dennis speak noticeably faster than the Microsoft voice, so ask for more words.
    words = int(target_seconds * WORDS_PER_SECOND[style] * VOICE_PACE)
    screens = ""
    if style == "ad":
        from .screens import page_names
        screens = ", ".join(page_names()) or "landing-page"
    product = f"""
Product brief (the only source of truth for claims):
<brief>
{brief}
</brief>
""" if brief else ""
    privacy = ("- Include the privacy message from the brief as one short scene near the end, before the payoff.\n"
               if style == "ad" and random.random() < PRIVACY_CHANCE else "")
    ad_copy = f"""{privacy}- Follow the brief's Target audience section (situations, currency, hashtags).
- This is an ad for the product's own channel: in every caption and description, say it's free to start
  ({'"Libreng magsimula" or "Libre lang magsimula"' if language == "tl" else '"free to start"'}).
- YouTube description: first line must include {website}.
- TikTok/Instagram captions can't have clickable links: end the caption text with
  {'"Link sa bio"' if language == "tl" else '"Link in bio"'} and mention the site name ({website}) once.
{'''- The TikTok caption, Instagram caption and YouTube description are written in the same natural Filipino
  (Taglish) as the narration: no English-only sentences. The Instagram call to action is Filipino too
  (e.g. "I-save mo 'to para di mo makalimutan!", "I-share sa kasama mo sa bahay!").''' if language == "tl" else ""}
""" if style == "ad" else ""
    prompt = f"""Write a faceless short-form video (vertical, ~{target_seconds}s) for the niche: {niche}.
Format: {FORMATS[style]}
{TOPIC_MIX.get(style, {}).get(niche, "")}
Topic: {topic or ("pick a fresh angle from the brief" if style == "ad" else "pick the best topic from the research below")}
{("Already covered - pick a clearly different angle (different audience or problem or feature): " + "; ".join(avoid)) if style == "ad" and avoid and not topic else ""}
{("Every video already posted is listed below. Never tell the same real story, person, animal or event again, "
  "not even from another angle or with a new title (e.g. a story about a whale that shielded a diver from a shark "
  "is the same story whether it's told as the whale's or the diver's). For facts, pick a subject not covered "
  "below. Already posted:" + chr(10) + chr(10).join("  - " + a for a in avoid)) if style != "ad" and avoid and not topic else ""}
{("Earlier ads (don't reuse their situation, characters, names, hook or lines; write a fresh script):" + chr(10)
  + chr(10).join("  - " + a for a in avoid_scripts)) if avoid_scripts else ""}
{"IMPORTANT: your previous draft retold a video we already posted. Do NOT write about any of these or anything close to them (same story, person or subject, even with a new title): " + "; ".join(not_again) if not_again else ""}
{product}
Trend research (collected today):
<research>
{research or "No research available - rely on evergreen best practices and say so in trend_notes."}
</research>

Script rules:
{STYLE_RULES[style].format(words=words, ending=ENDING_RULES.get(style, {}).get(ending, ''), screens=screens)}
- Hook type for this video: {hook}.
{RETENTION_RULES.get(language, RETENTION_RULES["en"])}- Never open with "Did you know", "There's an old story", "Have you ever", "Imagine", or "Think again".
{"- Recent openings - don't reuse their wording or sentence pattern:" + chr(10) + recent if recent else ""}
{FILIPINO_RULES if language == "tl" else "- Plain spoken English, short sentences, no emojis, no stage directions."}
- No "in this video".
- In `narration`, refer to people naturally by name or as he/she. The words "the character" are ONLY for
  image_prompt and must never appear in narration, titles or captions.
- Never add calls to action yourself (follow, subscribe, like, share, comment) - they are added automatically.
- image_prompt: the exact moment this scene's narration describes, so a viewer could guess the line from the
  picture: the same subject, action, emotion, quantity and setting (many rabbits chasing a man, not one rabbit;
  a valley flooded with glowing lava, not a lake). Name every visible object and person. Vary framing across
  scenes: close-up, medium, wide. The art style is added automatically - don't mention style. Never ask
  for signs, labels, writing or anything with lettering, because image models garble text. Name the country or
  region in the prompt whenever the story has one, so buildings and clothes fit. Whenever the main character appears, write exactly "the character" (never a name or a
  description; their look is supplied separately). Describe anyone else in full each time, always with an
  explicit age (e.g. "a woman in her early 20s", "a man in his 60s"). AGES: a "young" person (young carpenter, young
  nurse, young man/woman) is a late teen or early-20s adult - never a child. Show a child, kid or baby ONLY when the
  narration explicitly says so (child, kid, boy/girl of school age, baby, toddler, or an age under 16), and keep
  that same age in every scene; otherwise everyone shown is an adult. For fun facts,
  show the fact's real subject; only use the character when the line is about a person.
  Show the line's main EVENT and its emotional meaning, not just its setting or background. When a line has
  several ideas, draw the human moment that matters: for "famine forced him to drop out of school", show the sad
  teenager looking back at his school from outside while classmates in uniform go in, with dry fields around, not
  just dry land. Use concrete visual clues (school, uniform, books, classmates) to make the event obvious.
  Keep every picture believable: realistic scale and physics (a small spark stays small, never lightning, unless
  the narration really says so), calm natural poses with hands clearly holding things, and accurate period,
  place and objects (a scrap-built windmill in a Malawian village, not a Dutch one). Avoid dangerous stunts.
- visual_queries: simple, literal words a stock site (Pixabay/Pexels) would tag - objects, animals, places,
  people doing common actions. No abstract ideas ("hope", "mistake") and no names.
  The FIRST query must name the scene's key visual exactly as described in the narration, keeping the
  substance and quantity (e.g. "lava flow" for lava - never "lake"; "rabbits running" for many rabbits;
  "volcano eruption", "crowd cheering"). Later queries can be broader but must still fit the line.

Post copy rules:
- Use hashtags from the research where they genuinely fit; mix broad + niche tags.
- Respect current platform hashtag limits found in the research (Instagram allows at most 5 per post).
- Never use YouTube-only tags (#shorts, #youtubeshorts) on TikTok or Instagram.
- TikTok: punchy caption under 150 chars before hashtags, 3-5 hashtags.
- Instagram: 1-3 line caption with a call to action (save/share/comment), then hashtags.
- YouTube: title must end with #Shorts; description ends with 3-5 hashtags.
{ad_copy}"""
    pkg = _structured(prompt, VideoPackage)
    fix_narration(pkg.scenes, pkg.character)
    return pkg


class ExtraScenes(BaseModel):
    scenes: list[Scene]


EXTEND_RULES = {
    "facts": "Add {n} more fact scene(s) on the same topic, each a new, accurate, surprising fact that isn't "
             "already in the script. They are inserted just before the final scene.",
    "story": "Add {n} more scene(s) that deepen the middle of the story (more of the struggle, a vivid detail, "
             "or a setback before the turning point). They are inserted just before the last two scenes, so "
             "the turning point and the lesson stay at the end. Keep the same characters, tone and facts.",
    "ad": "Add {n} more scene(s) that show one more real feature from the brief solving the same problem. "
          "They are inserted just before the final scene.",
}


def extend_package(pkg: VideoPackage, style: str, missing_seconds: float,
                   language: str = "en") -> tuple[int, list[Scene]]:
    """Writes extra scenes when the video came out too short. Returns (insert index, new scenes)."""
    n = max(1, min(3, round(missing_seconds / 6)))
    words = int(missing_seconds * WORDS_PER_SECOND[style] * VOICE_PACE) + 5
    script = "\n".join(f"{i + 1}. {s.narration}" for i, s in enumerate(pkg.scenes))
    prompt = f"""This short video script is about {missing_seconds:.0f} seconds too short.
Topic: {pkg.topic}
Current script (one line per scene):
{script}

{EXTEND_RULES[style].format(n=n)}
Return ONLY the {n} new scene(s) - do not repeat or include any existing scene.
Write about {words} words of narration in total across the new scenes, in the same voice and style:
{SPOKEN.get(language, SPOKEN["en"])}, short sentences, no emojis, no stage directions. Each new scene needs narration,
visual_queries (simple literal stock-footage words) and image_prompt, like the existing scenes."""
    extra = _structured(prompt, ExtraScenes)
    fix_narration(extra.scenes, pkg.character)
    # The model sometimes echoes the whole script back: keep only genuinely new scenes, at most n.
    def norm(t: str) -> str:
        return re.sub(r"\W+", " ", t).strip().lower()
    existing = {norm(s.narration) for s in pkg.scenes}
    new, seen = [], set()
    for s in extra.scenes:
        k = norm(s.narration)
        if k and k not in existing and k not in seen:
            seen.add(k)
            new.append(s)
    at = max(1, len(pkg.scenes) - (2 if style == "story" else 1))
    return at, new[:n]


class ClipPick(BaseModel):
    best: int = Field(description="Number of the image that best shows the narration (1-based), or 0 if none fit")
    score: int = Field(description="How literally that image matches the narration, 0-10")
    reason: str = Field(description="One short sentence")


def pick_clip(narration: str, images: list[bytes]) -> tuple[int | None, int]:
    """Shows Gemini the candidates' preview images and returns (0-based index of the best, score),
    or (None, score) when nothing plausibly matches."""
    parts = [types.Part.from_text(text=(
        f'A short video narrator says: "{narration}"\n\n'
        f"Below are {len(images)} preview images of stock video clips, numbered 1 to {len(images)} in order. "
        "Pick the one that most literally shows what is being said: the same subject, the same action, "
        "the same quantity (one rabbit vs many rabbits) and the same substance (lava vs water, fire vs light). "
        "Prefer a literal match over a pretty but unrelated shot. If none of them could reasonably accompany "
        "this line, answer best = 0."))]
    for i, img in enumerate(images, 1):
        parts += [types.Part.from_text(text=f"Image {i}:"), types.Part.from_bytes(data=img, mime_type="image/jpeg")]
    # One quick pass over the models, no waiting: if Gemini is busy, the caller falls back to tag matching.
    resp = _generate(parts, types.GenerateContentConfig(response_mime_type="application/json",
                                                        response_schema=ClipPick), rounds=1)
    pick = resp.parsed if isinstance(resp.parsed, ClipPick) else ClipPick.model_validate_json(resp.text or "{}")
    if pick.best < 1 or pick.best > len(images) or pick.score <= 1:
        return None, pick.score
    return pick.best - 1, pick.score


class ScreenPick(BaseModel):
    page: str = Field(description="One of the given page names, exactly")


class PhoneScreen(BaseModel):
    found: bool
    corners: list[list[int]] = Field(default_factory=list,
                                     description="4 [y, x] points, 0-1000: top-left, top-right, bottom-right, bottom-left")


class ImageCheck(BaseModel):
    matches_line: int = Field(description="0-10: does the picture show what the narrator says?")
    believable: int = Field(description="0-10: physically plausible, realistic scale, no exaggerated effects?")
    anatomy: int = Field(description="0-10: are bodies, arms, hands and faces drawn correctly?")
    problem: str = Field(description="The single most important thing to fix, as a drawing instruction; empty if none")


def check_image(narration: str, image: bytes, plan: str = "") -> ImageCheck:
    """Reviews a generated scene image against its narration line (one quick pass; raises if Gemini is busy)."""
    parts = [types.Part.from_text(text=(
        f'This image illustrates a short video where the narrator says: "{narration}"\n'
        f'The planned picture was: "{plan}"\n'
        "Anything the plan asks for must be clearly visible; a key element that's missing (such as the school in a "
        "line about leaving school) scores 5 or less. In `problem`, keep to the plan: say what to add or correct, "
        "never suggest a different idea. Any visible lettering or sign scores believable 4 or less (tell it to "
        "remove the text). Buildings, clothes and objects that don't fit the story's country or period score "
        "believable 6 or less. A child or baby shown when neither the narration nor the plan explicitly mentions a "
        "child, kid, baby or an age under 16 scores believable 3 or less (tell it to show an adult in their early "
        "20s, or the age the plan states).\n"
        "Review it strictly. The art style itself is fine. Score how well it shows that line (subject, action, "
        "quantity, place, period); a picture that shows only the setting and misses the line's main event scores 4 "
        "or less; whether it's believable (realistic scale, physics and objects; no exaggerated "
        "effects like huge lightning from a small device); and its anatomy (extra, missing or twisted arms, hands "
        "or fingers, limbs bending wrongly, distorted faces).")),
        types.Part.from_bytes(data=image, mime_type="image/jpeg")]
    resp = _generate(parts, types.GenerateContentConfig(response_mime_type="application/json",
                                                        response_schema=ImageCheck), rounds=1)
    return resp.parsed if isinstance(resp.parsed, ImageCheck) else ImageCheck.model_validate_json(resp.text or "{}")
