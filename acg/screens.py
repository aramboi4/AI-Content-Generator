"""Real app screens for ads: screenshots of the product's pages, placed onto the phone or laptop screen in an
AI scene image. The page shown is the one the scene's narration talks about."""
import re
from pathlib import Path

from .config import ROOT

SAVED = ROOT / "ads" / "screens" / "mobile"  # phone screenshots, added by hand (ads/screens/README.md)
DESKTOP = ROOT / "ads" / "screens" / "desktop"  # the same pages on a desktop browser, for laptop scenes
LANDING = "landing-page"  # files in SAVED with this in the name are the landing page: the fallback when the
                          # live site can't be screenshotted; all the others are screens from inside the app
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
PHONE = {"width": 390, "height": 844}  # iPhone-sized viewport: same shape as a phone screen
INSET = 0.04  # shrink the detected screen outline by this share so the screenshot stays inside the bezel


def capture(website: str, out_dir: Path) -> list[Path]:
    """Fresh phone screenshots of the site (top of the page, then one screen further down). Falls back to the
    saved copies in ads/screens if the browser isn't installed or the site doesn't load."""
    try:
        from playwright.sync_api import sync_playwright

        shots = []
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True)
            page.goto(f"https://{website}", wait_until="networkidle", timeout=60_000)
            page.wait_for_timeout(1500)
            page.mouse.move(PHONE["width"] / 2, PHONE["height"] / 2)
            seen = set()
            for i in range(2):  # the top of the page, then one screen further down
                if i:  # a wheel scroll works whether the page or an inner box scrolls
                    page.mouse.wheel(0, PHONE["height"] * 0.8)
                    page.wait_for_timeout(800)
                data = page.screenshot()
                if data in seen:  # didn't scroll: keep just the one screen
                    break
                seen.add(data)
                path = out_dir / f"app_screen_{i}.png"
                path.write_bytes(data)
                shots.append(path)
            browser.close()
        return shots
    except Exception as e:
        saved = [p for p in _images() if LANDING in p.name]
        print(f"    couldn't screenshot {website} ({type(e).__name__}: {str(e)[:80]}) - "
              f"using {len(saved)} saved screen(s)")
        return saved


def _images(folder: Path = SAVED) -> list[Path]:
    return [p for p in sorted(folder.glob("*")) if p.suffix.lower() in IMAGE_TYPES]


def page_name(path: Path) -> str:
    """The page a screenshot shows, from its file name: "05-payments-transactions-desktop.png" ->
    "payments-transactions"."""
    name = re.sub(r"[\s_]+", "-", path.stem.lower())
    return re.sub(r"-desktop$", "", re.sub(r"^\d+-*", "", name))


def page_names() -> list[str]:
    """The app pages there are screenshots of (for the script writer)."""
    return sorted({page_name(p) for p in _images() + _images(DESKTOP)})


def catalog(site_shots: list[Path] = ()) -> dict[str, dict[str, Path]]:
    """{page: {"phone": screenshot, "laptop": screenshot}}. A fresh screenshot of the live landing page replaces
    the saved phone copy."""
    pages: dict[str, dict[str, Path]] = {}
    for device, folder in (("phone", SAVED), ("laptop", DESKTOP)):
        for p in _images(folder):
            pages.setdefault(page_name(p), {})[device] = p
    live = [p for p in site_shots if p.parent != SAVED]
    if live:
        pages.setdefault(LANDING, {})["phone"] = live[0]
    return pages


def pick_page(narration: str, device: str, pages: dict[str, dict[str, Path]], suggested: str = "") -> str | None:
    """The page that shows what the line talks about (asked of the script writer's model, using the final
    narration). Falls back to the writer's own pick, then the landing page."""
    from .writer import ScreenPick, _structured

    names = [n for n, shots in pages.items() if device in shots]
    if not names:
        return None
    try:
        pick = _structured(
            f"A short ad shows a {device} with the app open while the voiceover says:\n\"{narration}\"\n"
            "Which app page must be on the screen so it shows exactly what this line talks about? The pages "
            "are named after what they show (e.g. a line about logging a payment or transaction -> the "
            "transactions page; about subscriptions (Netflix, Spotify...) -> the monthly summary subscriptions "
            "page; about expenses or spending (gastos, groceries, bills, where the money went) -> the monthly "
            "summary living expenses page; about bank, e-wallet or cash balances -> an accounts page; about a "
            "loan or utang -> the loans page; about a budget -> the budget page; "
            "about sharing with family or roommates -> the workspace home; about getting started, setting up, or adding "
            "the cash in your wallet (Cash on Hand) -> the get-started checklist page, if there is one; about the product in general or "
            "trying it -> the landing page). Answer with one of these page names exactly: " + ", ".join(names),
            ScreenPick, claude=False).page.strip().lower()
    except Exception as e:
        print(f"    couldn't match a page to the line ({type(e).__name__}) - using the script's pick")
        pick = ""
    for name in (pick, suggested.strip().lower(), LANDING):
        if name in names:
            return name
    return names[0]


def _perspective_coeffs(dst: list[tuple[float, float]], src: list[tuple[float, float]]) -> list[float]:
    """PIL perspective coefficients mapping output points (dst) back to input points (src)."""
    import numpy as np

    rows, rhs = [], []
    for (x, y), (u, v) in zip(dst, src):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs += [u, v]
    return list(np.linalg.solve(np.array(rows, float), np.array(rhs, float)))


def _area(q: list[tuple[float, float]]) -> float:
    return abs(sum(q[i][0] * q[i - 1][1] - q[i - 1][0] * q[i][1] for i in range(4))) / 2


def _convex(q: list[tuple[float, float]]) -> bool:
    signs = set()
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        signs.add((bx - ax) * (cy - by) - (by - ay) * (cx - bx) > 0)
    return len(signs) == 1


def place_on_screen(image: Path, screen: Path, device: str = "phone") -> str:
    """Finds the phone (or laptop) screen in the scene image (Gemini vision) and warps the app screenshot onto
    it. Returns "" on success, otherwise why it was skipped (the image is left unchanged)."""
    from google.genai import types
    from PIL import Image, ImageDraw, ImageFilter

    from .writer import PhoneScreen, _generate

    thing = "smartphone" if device == "phone" else "laptop or computer monitor"
    prompt = (f"Find the display screen of the {thing} in this picture (the glass area that shows content, not "
              "the device's frame or bezel). If such a screen is clearly visible and facing the camera at least "
              "partly, set found true and give its 4 corners as [y, x] on a 0-1000 scale, in this order: top-left, "
              "top-right, bottom-right, bottom-left, as the screen is oriented (top = the screen's top edge). "
              "Otherwise set found false.")
    resp = _generate([types.Part.from_text(text=prompt),
                      types.Part.from_bytes(data=image.read_bytes(), mime_type="image/jpeg")],
                     types.GenerateContentConfig(response_mime_type="application/json", response_schema=PhoneScreen),
                     rounds=1)
    found = resp.parsed if isinstance(resp.parsed, PhoneScreen) else PhoneScreen.model_validate_json(resp.text or "{}")
    if not found.found or len(found.corners) != 4 or any(len(c) != 2 for c in found.corners):
        return f"no {device} screen found"
    scene = Image.open(image).convert("RGB")
    w, h = scene.size
    quad = [(c[1] / 1000 * w, c[0] / 1000 * h) for c in found.corners]
    share = _area(quad) / (w * h)
    if not _convex(quad) or not 0.004 <= share <= (0.6 if device == "phone" else 0.8):
        return f"{device} screen outline looked wrong ({share:.1%} of the picture)"
    # Pull the corners in a little: the detected outline tends to run onto the device's frame.
    cx, cy = sum(x for x, _ in quad) / 4, sum(y for _, y in quad) / 4
    quad = [(cx + (x - cx) * (1 - INSET), cy + (y - cy) * (1 - INSET)) for x, y in quad]
    app = Image.open(screen).convert("RGB")
    sw, sh = app.size
    coeffs = _perspective_coeffs(quad, [(0, 0), (sw, 0), (sw, sh), (0, sh)])
    warped = app.transform((w, h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    # Rounded corners like a real screen, warped the same way as the screenshot.
    corners = Image.new("L", (sw, sh), 0)
    radius = int(sw * (0.09 if device == "phone" else 0.01))
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, sw - 1, sh - 1), radius=radius, fill=255)
    mask = corners.transform((w, h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    mask = mask.filter(ImageFilter.GaussianBlur(0.8))  # soften the edge so it sits in the device naturally
    scene.paste(warped, (0, 0), mask)
    scene.save(image, quality=95)
    return ""


def save_reference_copies(shots: list[Path]) -> None:
    """Keeps the latest screenshots as the saved fallback copies (used by the laptop to refresh them)."""
    SAVED.mkdir(parents=True, exist_ok=True)
    for old in [p for p in _images() if LANDING in p.name]:
        old.unlink()
    for i, p in enumerate(shots):
        (SAVED / f"01-{LANDING}{f'-{i + 1}' if i else ''}.png").write_bytes(p.read_bytes())
