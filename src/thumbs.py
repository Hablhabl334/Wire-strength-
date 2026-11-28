"""Code-only thumbnail composer. NO AI/LLM calls anywhere.


Every episode gets a unique 1280x720 thumbnail built by PIL from the
episode's own banked spec (meta["thumb"]):
  asset  - hero Ren artwork for this episode (fresh per video)
  big    - the giant hook element: the test number ("40s", "x2.3", "3 MIN")
  hook   - 2-4 words max ("HOW LONG?", "NOT MUSCLE", "YOUR NUMBER LIES")
  accent - category color key (see ACCENTS)
Grammar copied from the measured winners of the niche: character large
on one side, one giant number, almost no words, dark background, one
accent color. Fallbacks derive a spec from badge/scenes so even an
episode without an explicit thumb spec still gets a valid thumbnail.
"""
import json, os
from PIL import Image, ImageDraw, ImageFont, ImageEnhance

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
W, H = 1280, 720

ACCENTS = {
    "cyan": (0, 229, 255),
    "gold": (255, 196, 0),
    "red": (255, 70, 60),
    "green": (64, 255, 140),
    "violet": (178, 102, 255),
}
CATEGORY_ACCENT = {
    "grip": "cyan", "tendons": "gold", "pain": "red", "healing": "green",
    "nerves": "violet", "isometrics": "violet", "bones": "gold",
    "skinnyfat": "red", "experiment": "green", "whathappens": "cyan",
}


def _font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except Exception:
        return ImageFont.load_default()


def _fit(draw, text, max_w, start):
    """Largest font size (<= start) whose rendered text fits max_w."""
    size = start
    while size > 20:
        f = _font(size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 6
    return _font(20)


def _wrap(draw, text, max_w, size):
    words, lines, cur = text.split(), [], ""
    f = _font(size)
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=f) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def derive_spec(meta):
    spec = dict(meta.get("thumb", {}))
    if not spec.get("asset"):
        for sc in meta.get("scenes", []):
            if sc.get("poses"):
                spec["asset"] = sc["poses"][0]
                break
            if sc.get("asset"):
                spec["asset"] = sc["asset"]
                break
    if not spec.get("hook"):
        spec["hook"] = meta.get("badge", "").split("-", 1)[-1].strip()[:24] or "THE TEST"
    if not spec.get("accent"):
        spec["accent"] = CATEGORY_ACCENT.get(meta.get("category", ""), "cyan")
    return spec


LAST_THUMB = None  # asset actually used by the latest make_thumbnail call

_THEME_FAMS = {
    "ankle": {"calf", "shin", "balance"},
    "balance": {"calf", "shin", "balance"},
    "grip": {"grip", "hang"},
    "hang": {"hang", "grip"},
    "knee": {"calf", "hip", "jump"},
    "shoulder": {"pushup", "hang"},
    "elbow": {"grip", "pushup"},
}


def _recent_thumb_assets():
    """(recent_art, hero_history) from state.json. recent_art = every
    picture shown by the last 3 episodes (their in-video art + their
    thumbnail heroes) - a new thumbnail must never repeat any of it.
    hero_history = every thumbnail hero ever used - a hero that already
    sold a click once is only a last resort."""
    recent, heroes = set(), set()
    try:
        state = json.load(open(os.path.join(ROOT, "state.json")))
        pubs = state.get("published", [])
        for entry in pubs:
            hero = entry.get("thumb")
            if not hero and entry.get("script"):
                prev = json.load(open(os.path.join(ROOT, "bank", entry["script"])))
                hero = (prev.get("thumb") or {}).get("asset")
            if hero:
                heroes.add(hero)
        for entry in pubs[-3:]:
            if entry.get("thumb"):
                recent.add(entry["thumb"])
            recent.update(entry.get("art") or [])
            if entry.get("script"):
                prev = json.load(open(os.path.join(ROOT, "bank", entry["script"])))
                a = (prev.get("thumb") or {}).get("asset")
                if a:
                    recent.add(a)
    except Exception:
        pass
    return recent, heroes


def _pick_hero(meta, spec):
    """Choose the thumbnail hero under Habl's HARD RULE (2026-11-27):
    NEVER a repeated picture. The hero must not appear anywhere in the
    last 3 episodes (thumbnail or in-video) while any fresh picture
    exists, and a picture that was already a thumbnail hero once is a
    last resort. Chain: the authored picture, the episode's own Ren
    poses, same-family poses, subject-theme poses, any own picture.
    Anatomy plates sit at the end of the chain - the character sells
    the click, exactly like the model channel."""
    authored = spec.get("asset")
    recent, heroes = _recent_thumb_assets()
    try:
        man = {it["file"]: it for it in
               json.load(open(os.path.join(ROOT, "assets", "manifest.json")))["images"]}
    except Exception:
        man = {}

    def is_pose(f):
        return f in man and man[f].get("role") in ("still", "cycle", "closeup")

    own = []
    for sc in meta.get("scenes", []):
        for a in (sc.get("poses") or []) + ([sc["asset"]] if sc.get("asset") else []):
            if a not in own:
                own.append(a)
    chain = []
    def add(f):
        if f and f not in chain and os.path.exists(os.path.join(ROOT, "assets", f)):
            chain.append(f)
    add(authored)
    for a in own:
        if is_pose(a):
            add(a)
    fams = {man[a].get("family") for a in own if a in man}
    for f in man:
        if man[f].get("family") in fams and is_pose(f):
            add(f)
    theme_fams = set()
    text = (meta.get("title", "") + " " + meta.get("badge", "")).lower()
    for token, fs in _THEME_FAMS.items():
        if token in text:
            theme_fams.update(fs)
    for f in man:
        if man[f].get("family") in theme_fams and is_pose(f):
            add(f)
    for a in own:
        add(a)
    if not chain:
        return authored
    clean = [f for f in chain if f not in recent]
    if clean:
        for f in clean:
            if f not in heroes:
                return f
        return clean[0]
    for f in chain:
        if f not in heroes:
            return f
    return chain[0]


VERSUS_ASSET = "big_vs_lean_jump.webp"

def _pick_grammar(meta, ep_n):
    """Deterministic per-episode grammar rotation (VERDICT Gap 11:
    the model's thumbnail grammar is a FAMILY - the primary 2-word
    frame, the lowercase parenthetical, and the big-vs-skinny VERSUS
    frame all recur, the versus on ~1 in 3 of their audited thumbs,
    including their two biggest videos). ep % 3: 1 = versus,
    2 = parenthetical, 0 = primary. The versus slot is GATED by the
    no-repeat ban: the pool holds a single versus plate, so it may
    only appear when it is absent from the last 3 episodes' art and
    heroes; otherwise the episode falls back to primary. With one
    plate that caps versus at ~1 in 6 episodes - the model's ~1-in-3
    rate would need more versus art in the pool."""
    if not ep_n:
        return "primary"
    r = ep_n % 3
    if r == 1:
        recent, _heroes = _recent_thumb_assets()
        return "versus" if VERSUS_ASSET not in recent else "primary"
    if r == 2:
        return "paren"
    return "primary"

def _versus_thumbnail(meta, out_path):
    """VERSUS grammar: one composite frame - a huge muscular guy
    straining on the left, the skinny hero calm and effortless on the
    right - on black, a <=2-word contrast hook, one red arrow pointing
    at the hero's ease. The contrast hook is the channel thesis
    ('NOT MUSCLE') unless the episode's own hook already carries a
    muscle contrast, in which case its last two words win."""
    global LAST_THUMB
    spec = derive_spec(meta)
    LAST_THUMB = VERSUS_ASSET
    RED = (255, 59, 48)
    img = Image.new("RGB", (W, H), (5, 5, 7))
    art = Image.open(os.path.join(ROOT, "assets", VERSUS_ASSET)).convert("RGB")
    scale = max(W / art.width, H / art.height)
    art = art.resize((int(art.width * scale) + 1, int(art.height * scale) + 1))
    art = ImageEnhance.Brightness(art).enhance(1.22)
    art = ImageEnhance.Color(art).enhance(1.10)
    img.paste(art, ((W - art.width) // 2, (H - art.height) // 2))
    d = ImageDraw.Draw(img, "RGBA")
    hook = (spec.get("hook") or "").upper()
    words = hook.split()[-2:] if "MUSCLE" in hook else ["NOT", "MUSCLE"]
    size = 150
    while size > 60:
        f = _font(size)
        if d.textlength(" ".join(words), font=f) <= 640:
            break
        size -= 8
    f = _font(size)
    x, y = 44, 40
    for i, w in enumerate(words):
        d.text((x, y), w, font=f, fill=(255, 255, 255) if i == 0 else RED,
               stroke_width=7, stroke_fill=(0, 0, 0))
        x += d.textlength(w + " ", font=f)
    # one hand-drawn red arrow: text -> the hero's ease (right side)
    ay = y + int(size * 1.04) + 54
    pts = [(120, ay + 30), (330, ay + 4), (540, ay - 52)]
    d.line(pts, fill=RED, width=15, joint="curve")
    hx, hy = 540, ay - 52
    d.polygon([(hx, hy - 26), (hx + 56, hy + 14), (hx - 8, hy + 38)], fill=RED)
    img.save(out_path, "JPEG", quality=90)
    return out_path

def make_thumbnail(meta, out_path):
    """GAP 9 thumbnail discipline (measured on Rep Theory): black
    background, ONE huge bright pose, at most 2 lines of huge tease
    text (white, then red), ONE hand-drawn red arrow. No number, no
    badge chip, no brand bar - one idea only."""
    global LAST_THUMB
    try:
        ep_n = int(str(meta.get("id", "")).strip() or 0)
    except (TypeError, ValueError):
        ep_n = 0
    if _pick_grammar(meta, ep_n) == "versus":
        return _versus_thumbnail(meta, out_path)
    spec = derive_spec(meta)
    spec["asset"] = _pick_hero(meta, spec)
    LAST_THUMB = spec.get("asset")
    RED = (255, 59, 48)
    img = Image.new("RGB", (W, H), (5, 5, 7))

    # --- hero art: large, BRIGHT, right side, left edge faded out ---
    art_path = os.path.join(ROOT, "assets", spec.get("asset", ""))
    if spec.get("asset") and os.path.exists(art_path):
        art = Image.open(art_path).convert("RGB")
        scale = (H * 1.04) / art.height
        art = art.resize((int(art.width * scale) + 1, int(art.height * scale) + 1))
        art = ImageEnhance.Brightness(art).enhance(1.28)
        art = ImageEnhance.Color(art).enhance(1.12)
        ax = W - art.width + 60
        if ax < W // 3:  # very wide art: anchor right edge instead
            ax = W - art.width
        img.paste(art, (ax, -8))
        import numpy as np
        fx = max(ax, 0)
        fw = min(200, W - fx)
        if fw > 0:
            alpha = np.tile(np.linspace(255, 0, fw, dtype=np.uint8), (H, 1))
            img.paste(Image.new("RGB", (fw, H), (5, 5, 7)), (fx, 0),
                      Image.fromarray(alpha, "L"))
    d = ImageDraw.Draw(img, "RGBA")

    # --- tease text: EXACTLY the model channel's grammar - at most 2
    # words (the hook's punch lands last, so the last 2 words), ONE
    # line, first word white, second word red ---
    hook = (spec.get("hook") or "THE TEST").upper()
    words = hook.split()[-2:]
    if ep_n and ep_n % 3 == 2:
        # v6.3 ALTERNATE grammar (VERDICT Gap 11: the model's thumbnail
        # grammar is a FAMILY, not one template - the lowercase
        # parenthetical is one of its verified members): one short
        # lowercase phrase in parentheses, white, same hero, same
        # arrow, same black field. Chosen by the deterministic
        # grammar rotation in _pick_grammar (ep % 3 == 2).
        phrase = "(" + " ".join(words).lower() + ")"
        size = 190
        while size > 60:
            f = _font(size)
            if d.textlength(phrase, font=f) <= 720:
                break
            size -= 8
        f = _font(size)
        y = (H - int(size * 1.04)) // 2 - 10
        d.text((52, y), phrase, font=f, fill=(255, 255, 255),
               stroke_width=7, stroke_fill=(0, 0, 0))
        lh = int(size * 1.04)
    else:
        size = 196
        while size > 60:
            f = _font(size)
            if d.textlength(" ".join(words), font=f) <= 700:
                break
            size -= 8
        f = _font(size)
        y = (H - int(size * 1.04)) // 2 - 10
        x = 52
        for i, w in enumerate(words):
            d.text((x, y), w, font=f, fill=(255, 255, 255) if i == 0 else RED,
                   stroke_width=7, stroke_fill=(0, 0, 0))
            x += d.textlength(w + " ", font=f)
        lh = int(size * 1.04)

    # --- one hand-drawn red arrow: text -> character ---
    ay = H // 2 + lh // 2 + 64
    pts = [(150, ay + 26), (300, ay + 6), (452, ay + 18)]
    d.line(pts, fill=RED, width=15, joint="curve")
    hx, hy = 452, ay + 18
    d.polygon([(hx, hy - 30), (hx + 58, hy + 8), (hx - 6, hy + 40)], fill=RED)

    img.save(out_path, "JPEG", quality=90)
    return out_path


if __name__ == "__main__":
    import json, sys
    meta = json.load(open(sys.argv[1]))
    print(make_thumbnail(meta, sys.argv[2] if len(sys.argv) > 2 else "out/thumbnail.jpg"))
