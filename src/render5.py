"""Wire Strength renderer v5. NO AI/LLM calls anywhere.
v5 = v4 + Habl's 95% note on sample #010: in the TALKING scenes, a NEW
piece of content must appear every 5-10 seconds - not just a label on
the same static picture. Two new beat kinds do that, code-only:
- "swap": {"at": phrase, "kind": "swap", "asset": "..."} swaps the
  main picture for the rest of the scene (art scenes). The picture
  itself changes, so the scene is never one static image.
- "fact": {"at": phrase, "kind": "fact", "title": ..., "lines": [...]}
  a large content card (headline + 2 lines) - a new fact/diagram
  block, not a chip.
Everything else (voice, music, cadence, HUD, one side per workout)
is inherited from v4 unchanged.
Upgrades over v3, from Habl's review + the deep top-8 measurements:
- VOICE: Kokoro-82M offline (near-human) is now the primary engine (render.tts),
  Edge second, Piper last-resort. Voice bus EQ + compression, -14 LUFS master.
- MUSIC: three real Creative Commons tracks banked in assets/music/
  (Kevin MacLeod, CC BY 4.0 - attribution auto-added to descriptions).
  Scenes pick dark/calm/drive; the bed is built per video with crossfades
  and ducked under the voice. No more synth loop.
- CADENCE: phrases are <=5 words (~1.5s each), card lines REVEAL as they are
  spoken about, a glow pulse + micro-sway keep every frame alive, and a
  section progress bar fills. Target: something new at least every ~2s.
- PAUSES: 0.22s between phrases, +0.3s after sentences, and a scene can set
  lead_pause (music-only breathing room at section changes, like theirs).
- ANGLES: anim scenes can carry several pose sets ("angles") and switch
  camera angle every few phrases (side / front / back / 45 degrees).
HUD, cards and TIMER scenes are inherited from render2/render3."""
import json, math, os, re, subprocess, sys, zlib
from collections import Counter
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render import tts, dur, run, ROOT
from render2 import hud, fit_cover, timer_segment, F
from render2 import CYAN, GOLD, RED, WHITE, GREY, DARK, W, H
from render3 import phrase_png

SR = 44100
FPS_A = 8

def phrases5(text):
    if "|" in text:
        return [p.strip() for p in text.split("|") if p.strip()]
    import re
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        words = sent.split()
        while len(words) > 5:
            cut = 5
            for i in range(5, 2, -1):
                if words[i - 1].endswith((",", ";", ":")):
                    cut = i; break
            out.append(" ".join(words[:cut])); words = words[cut:]
        if words: out.append(" ".join(words))
    return out

def _parse_bands(sub):
    """Parse a bignum card's sub line into scale bands, e.g.
    'under 15: untrained ankles - over 60: elite control' or the 3-band
    'under 5: untrained - 5 to 15: building - over 15: wired'.
    Returns [(lo, hi_or_None, label), ...] or None when the line does
    not carry a usable scale (the chart is then simply not drawn)."""
    if not sub:
        return None
    # v6.3: the bank writes most scales WITH their unit ('under 5 sec:',
    # 'under 1 min:', 'under 35 cm:') and some ranges with a dash
    # ('0-2:'). The original patterns demanded the colon right after the
    # number, so 554 of 780 bignum subs failed to parse and the band
    # steps, locked tease and route card silently never fired for those
    # episodes. Allow one optional unit word before the colon and the
    # dash range; genuinely prose subs still return None.
    unit = r"(?:\s*(?:seconds?|secs?|minutes?|mins?|cm|mm|reps?|x))?"
    bands = []
    for seg in sub.split(" - "):
        m = re.match(r"\s*under\s+(\d+)" + unit + r"\s*:\s*(.+)", seg, re.I)
        if m:
            bands.append((0, int(m.group(1)), m.group(2).strip())); continue
        m = re.match(r"\s*(\d+)\s*to\s*(\d+)" + unit + r"\s*:\s*(.+)", seg, re.I)
        if m:
            bands.append((int(m.group(1)), int(m.group(2)), m.group(3).strip())); continue
        m = re.match(r"\s*(\d+)\s*-\s*(\d+)" + unit + r"\s*:\s*(.+)", seg, re.I)
        if m:
            bands.append((int(m.group(1)), int(m.group(2)), m.group(3).strip())); continue
        m = re.match(r"\s*over\s+(\d+)" + unit + r"\s*:\s*(.+)", seg, re.I)
        if m:
            bands.append((int(m.group(1)), None, m.group(2).strip())); continue
        m = re.match(r"\s*(\d+)\s*(?:\+|\bplus\b)(?:\s*[a-z]+)?\s*:\s*(.+)", seg, re.I)
        if m:
            bands.append((int(m.group(1)), None, m.group(2).strip())); continue
        return None
    return bands if len(bands) >= 2 else None

def _draw_band_steps(d, bands, big_text):
    """GAP 4 instrument: an ascending step-chart of the card's own scale
    bands (Rep Theory's 2->5->10s staircase) with a slider track under
    it and a gold marker where the card's big number - THE LINE - falls.
    Geometry stays above y=990: the hud checklist bar owns y>=1016."""
    x0, x1, base = 140, W - 140, 950
    n = len(bands)
    cols = [(200, 60, 60), GOLD, CYAN] if n == 3 else [(200, 60, 60), CYAN]
    sw = (x1 - x0) // n
    m = re.match(r"\s*~?(\d+)", big_text or "")
    line_v = int(m.group(1)) if m else None
    for i, (lo, hi, label) in enumerate(bands):
        hgt = 64 + i * 58
        xa, xb = x0 + i * sw + 6, x0 + (i + 1) * sw - 6
        d.rounded_rectangle([xa, base - hgt, xb, base], 10, fill=(26, 26, 26), outline=cols[i], width=4)
        rng = f"UNDER {hi}" if lo == 0 else (f"OVER {lo}" if hi is None else f"{lo}-{hi}")
        d.text((xa + 22, base - hgt + 14), rng, font=F(fit_size(rng, 40, sw - 44)), fill=cols[i])
        lab = label.upper()
        lf = F(fit_size(lab, 30, sw - 44, False), False)
        if hgt >= 120:
            d.text((xa + 22, base - hgt + 66), lab, font=lf, fill=WHITE)
        else:
            # short step: the label rides above the box instead of inside
            d.text((xa + 22, base - hgt - 40), lab, font=lf, fill=cols[i])
        if line_v is not None and lo <= line_v and (hi is None or line_v < hi):
            tag = "THE LINE"
            tw = d.textlength(tag, font=F(28))
            d.text((xb - tw - 20, base - hgt + 16), tag, font=F(28), fill=GOLD)
    # slider track under the steps, gold triangle at THE LINE's value
    top = bands[-1][0]
    scale_max = max(top * 1.3, 1)
    ty = base + 22
    d.rounded_rectangle([x0, ty, x1, ty + 14], 7, fill=(40, 40, 40))
    for i, (lo, hi, label) in enumerate(bands):
        xa = x0 + (x1 - x0) * lo / scale_max
        xb = x1 if hi is None else x0 + (x1 - x0) * hi / scale_max
        d.rounded_rectangle([int(xa), ty, int(xb), ty + 14], 7, fill=cols[i])
    if line_v is not None and 0 <= line_v <= scale_max:
        mx = int(x0 + (x1 - x0) * line_v / scale_max)
        d.polygon([(mx - 11, ty - 18), (mx + 11, ty - 18), (mx, ty - 3)], fill=GOLD)

def _draw_stopwatch(d, cx, cy, r, elapsed=None):
    """v6 device (L-sit video): a stopwatch face for a number that is
    a time - white ring, tick marks, red hand, red crown button.
    v6.3: when elapsed is given the watch actually COUNTS (VERDICT
    SS7.3 - the model's test dials count 0->3s, 0->10s on screen): the
    hand sweeps with the card's elapsed time and the seconds show as
    digits under the hub. elapsed=None keeps the static v6 look."""
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=WHITE, width=9)
    d.rectangle([cx - 15, cy - r - 30, cx + 15, cy - r + 2], fill=GREY)
    d.rounded_rectangle([cx - 36, cy - r - 54, cx + 36, cy - r - 28], 6, fill=(200, 60, 60))
    for k in range(12):
        a = math.radians(k * 30)
        d.line([cx + (r - 18) * math.sin(a), cy - (r - 18) * math.cos(a),
                cx + (r - 38) * math.sin(a), cy - (r - 38) * math.cos(a)], fill=GREY, width=5)
    a = math.radians((elapsed % 60) * 6) if elapsed is not None else math.radians(50)
    d.line([cx, cy, cx + (r - 46) * math.sin(a), cy - (r - 46) * math.cos(a)], fill=(200, 60, 60), width=9)
    d.ellipse([cx - 13, cy - 13, cx + 13, cy + 13], fill=WHITE)
    if elapsed is not None:
        s = str(int(elapsed))
        d.text((cx - d.textlength(s, font=F(54)) / 2, cy + int(r * 0.28)), s,
               font=F(54), fill=WHITE)

def card_image4(scene, reveal=99, tt=None):
    im = Image.new("RGB", (W, H), DARK); d = ImageDraw.Draw(im)
    kind = scene["card"]
    if kind == "bignum":
        d.text((140, 300), scene["big"], font=F(230), fill=CYAN)
        if reveal >= 1: d.text((146, 580), scene["label"], font=F(64), fill=WHITE)
        if reveal >= 1 and re.search(r"\bSEC\b|\bSECONDS?\b",
                                     (scene.get("big", "") + " " + scene.get("label", "")).upper()):
            _draw_stopwatch(d, W - 350, 350, 140, elapsed=tt)
        if reveal >= 2:
            d.text((146, 680), scene.get("sub", ""), font=F(38, False), fill=GREY)
            bands = _parse_bands(scene.get("sub", ""))
            if bands:
                _draw_band_steps(d, bands, scene.get("big", ""))
    elif kind == "study":
        d.rounded_rectangle([240, 200, W - 240, 820], 24, fill=(24, 24, 24), outline=GREY, width=2)
        d.rectangle([240, 200, W - 240, 290], fill=RED)
        d.text((290, 224), scene["head"], font=F(40), fill=WHITE)
        y = 350
        for ln in scene["lines"][:reveal]:
            d.text((290, y), ln, font=F(44, False), fill=WHITE); y += 74
        if reveal >= len(scene["lines"]):
            d.text((290, 740), scene.get("foot", ""), font=F(32, False), fill=GOLD)
    elif kind == "layers":
        d.text((140, 130), scene["title"], font=F(64), fill=WHITE)
        y = 300
        for name, note, pct, colname in scene["layers"][:reveal]:
            col = CYAN if colname == "cyan" else (WHITE if colname == "white" else GREY)
            bw = int(1300 * pct / 100)
            d.rounded_rectangle([140, y, 140 + bw, y + 110], 16, fill=(30, 30, 30), outline=col, width=4)
            d.text((170, y + 18), name, font=F(52), fill=col)
            d.text((170, y + 122), note, font=F(32, False), fill=GREY)
            y += 220
    return im

def glow_overlay(t):
    a = int(10 + 8 * math.sin(2 * math.pi * t / 2.4))
    im = Image.new("RGBA", (W, H), (0, 229, 255, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([W // 2 - 700, H // 2 - 500, W // 2 + 700, H // 2 + 500], fill=(0, 229, 255, max(0, a)))
    return im

# ---------- visual BEATS: a new content element every 5-10s ----------
# Scene field "beats": [{"at": phrase_index, "kind": ..., ...}] - each beat
# appears when its phrase starts and stays. Kinds: chip (label), stat (big
# number + label), bars (comparison), pip (inset picture), mark (check/cross),
# swap (v5: change the main picture), fact (v5: large content card).
def _beat_xy(pos, w, h):
    return {"tr": (W - 48 - w, 128), "br": (W - 48 - w, min(H - 470, 812 - h)),
            "bl": (48, min(H - 470, 812 - h)), "mr": (W - 48 - w, 400),
            "ml": (48, 400)}.get(pos, (W - 48 - w, 128))

_fit_probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
def fit_size(text, size, max_w, bold=True):
    """Shrink the font until the text fits max_w (cards have fixed widths,
    so an unmeasured label would paint past the card edge or under a bar)."""
    s = size
    while s > 12 and _fit_probe.textlength(text, font=F(s, bold)) > max_w:
        s -= 2
    return s

def current_swap(beats, j, default_asset):
    """v5: latest swap beat at or before phrase j wins, else the scene asset."""
    asset = default_asset
    for b in beats:
        if b.get("kind") == "swap" and j >= b.get("at", 0):
            asset = b.get("asset", asset)
    return asset

# ---------- versus plates IN the video (2026-11-29) ----------
# The comparison the model channel SHOWS in frame: the fat guy at
# maximum effort next to Ren at ease. Versus plates used to feed
# thumbnails only - _POOL_ROLES excludes role "versus" from the
# semantic pool, so the in-video comparison was narration + bars and
# the big guy never appeared (ep 8 pilot defect). Now, when a bars
# (comparison) beat fires in a MIDDLE section, the main picture swaps
# to the episode's versus plate for exactly the beat's visible window
# (until two newer non-swap beats push the bars out of the visible
# pair - the same rule draw_beats uses), then the semantic picture
# resumes. Deterministic, code only; the plate obeys the same
# cross-episode ban as every picture (recent -> no swap).
def _episode_family(script):
    """The episode's exercise family: the most common manifest family
    among its scene pictures (anatomy/versus excluded), the thumbnail
    picture counting double - it is the episode's emblem."""
    man = _manifest()
    counts = Counter()
    for sc in script.get("scenes", []):
        fam = man.get(sc.get("asset"), {}).get("family")
        if fam and fam not in ("anatomy", "versus"):
            counts[fam] += 1
    tfam = man.get(script.get("thumb", {}).get("asset"), {}).get("family")
    if tfam and tfam not in ("anatomy", "versus"):
        counts[tfam] += 2
    return counts.most_common(1)[0][0] if counts else None

def _versus_plate(script):
    """The versus plate naming the episode's family
    (big_vs_lean_<family>.webp), via the manifest, or None."""
    fam = _episode_family(script)
    if not fam:
        return None
    for f, im in _manifest().items():
        if im.get("role") == "versus" and f"_{fam}" in f:
            return f
    return None

def _versus_windows(script, scene, beats):
    """[(start_phrase, end_phrase_or_None, plate)] for this scene's
    bars beats. Empty unless the scene sits in a middle section (not
    the episode's first or last section), a versus plate exists for
    the family, and the plate is fresh (not in the recent window)."""
    secs = []
    for sc in script.get("scenes", []):
        s = sc.get("section")
        if s and s not in secs:
            secs.append(s)
    if len(secs) < 3 or scene.get("section") not in secs[1:-1]:
        return []
    plate = _versus_plate(script)
    if not plate or plate in _RECENT:
        return []
    nons = sorted(b.get("at", 0) for b in beats if b.get("kind") != "swap")
    out = []
    for b in beats:
        if b.get("kind") != "bars":
            continue
        at = b.get("at", 0)
        later = [a for a in nons if a > at]
        end = later[1] if len(later) >= 2 else None  # None = scene end
        out.append((at, end, plate))
    return out

# ---------- episode art rotation ----------
# Bank scripts lean on a few favourite plates per episode (median 3 distinct
# images). The first use of any picture is the author's choice and stays;
# every REPEAT use inside the same episode is rotated to the least-used
# picture of the same role (anatomy -> anatomy, still -> still, ...),
# preferring the same family. Deterministic: manifest order breaks ties.
_MANIFEST = None
_USED = Counter()
_EP_FAMILY = None   # the episode's own exercise family (set per render)
_RECENT = set()   # pictures used by the last few episodes (from state.json)
LAST_USED = []    # pictures this episode used (main.py records them)
LAST_CHAPTERS = []  # [(start_sec, section)] on the real assembled timeline
                    # (main.py turns them into YouTube chapters)
LAST_MUSIC = []   # music titles this episode used, in order of first use
                  # (main.py passes them to upload.py for the CC BY credit)

# Music rotation (MUSIC_EXPANSION.md): a pool of 5 tracks per mood, the
# original bed at slot 0. Deterministic by episode id - every mood resolves
# to pool[int(id) % 5], the same slot across moods within one episode, so
# consecutive episodes never share a bed and a track repeats only every
# 5 episodes. Stateless: re-renders reproduce the same episode sound.
# The mix downstream is LOCKED (0.16 volume, per-scene auto-cut,
# -stream_loop -1 + atrim + 0.8s fades, -14 LUFS master) - only the file
# each mood resolves to changes.
MUSIC_POOLS = {
    # Pool rebuild 2026-11-29 (owner ear verdict): every slot must carry a
    # pulse near its mood's original. Clean Soul (pulse 0.10, beatless),
    # Stay the Course (0.45, drone) and Lightless Dawn (0.54) left the
    # rotation; Easy Lemon / Volatile Reaction / The Descent joined.
    "calm": ["bed_calm.mp3", "calm_beauty-flow.mp3", "calm_sovereign.mp3",
             "calm_sincerely.mp3", "calm_easy-lemon.mp3"],
    "drive": ["bed_drive.mp3", "drive_style-funk.mp3", "drive_got-funk.mp3",
              "drive_funkorama.mp3", "drive_loopster.mp3"],
    "dark": ["bed_dark.mp3", "dark_crypto.mp3", "dark_oppressive-gloom.mp3",
             "dark_volatile-reaction.mp3", "dark_the-descent.mp3"],
}
MUSIC_TITLES = {
    "bed_calm.mp3": "Wallpaper", "calm_sovereign.mp3": "Sovereign",
    "calm_clean-soul.mp3": "Clean Soul", "calm_sincerely.mp3": "Sincerely",
    "calm_beauty-flow.mp3": "Beauty Flow",
    "bed_drive.mp3": "Cold Funk", "drive_funkorama.mp3": "Funkorama",
    "drive_loopster.mp3": "Loopster", "drive_style-funk.mp3": "Style Funk",
    "drive_got-funk.mp3": "Got Funk",
    "bed_dark.mp3": "Deep and Dirty", "dark_crypto.mp3": "Crypto",
    "dark_stay-the-course.mp3": "Stay the Course",
    "dark_lightless-dawn.mp3": "Lightless Dawn",
    "dark_oppressive-gloom.mp3": "Oppressive Gloom",
    "calm_easy-lemon.mp3": "Easy Lemon",
    "dark_volatile-reaction.mp3": "Volatile Reaction",
    "dark_the-descent.mp3": "The Descent",
}

# Gap 3: annotation ON the picture. assets/anchors.json (authored at
# build time) maps asset file -> body part -> [fx, fy] in SOURCE-image
# fractions. At render time the point is mapped through the same
# cover-crop the picture itself gets, so the ring lands on the joint in
# frame space; points the crop hides are skipped automatically.
_ANCHORS = None
_PART_ALIAS = {"toes": "toe", "fingers": "finger", "grip": "hand",
               "grips": "hand", "tendon": "achilles", "tendons": "achilles",
               "feet": "foot", "hands": "hand", "ankles": "ankle",
               "knees": "knee", "wrists": "wrist", "elbows": "elbow",
               "shoulders": "shoulder", "hips": "hip", "calves": "calf",
               "heels": "heel", "arms": "arm"}
_PART_LABEL = {"achilles": "ACHILLES TENDON", "back": "LOWER BACK",
               "toe": "TOES", "finger": "FINGERS"}

def _anchors():
    global _ANCHORS
    if _ANCHORS is None:
        try:
            _ANCHORS = json.load(open(os.path.join(ROOT, "assets", "anchors.json")))
        except Exception:
            _ANCHORS = {}
    return _ANCHORS

# ---------- GAP 5: study citations (Rep Theory's receipt format) -------
# assets/citations.json holds REAL, verified studies (authors, year,
# journal, sample - checked against the published records at build
# time). Once per episode, the fact card whose scene best matches a
# study's topic keys grows a citation block: red STUDY pill, the cite,
# the journal, the sample pill and the study's own finding. Nothing is
# invented at render time - if no study matches, no card is extended.
_CITATIONS = None
_EP_CITE = None
_EP_CITE_SCENE = -1
_EP_CITE_AT = -1
_EP_CITE_TITLE = None

def _citations():
    global _CITATIONS
    if _CITATIONS is None:
        try:
            _CITATIONS = json.load(open(os.path.join(ROOT, "assets", "citations.json")))
        except Exception:
            _CITATIONS = []
    return _CITATIONS

def _pick_citation(script):
    global _EP_CITE, _EP_CITE_SCENE, _EP_CITE_AT, _EP_CITE_TITLE
    _EP_CITE, _EP_CITE_SCENE, _EP_CITE_AT, _EP_CITE_TITLE = None, -1, -1, None
    scenes = [sc for sc in script.get("scenes", []) if sc.get("type") != "anim"]
    # Stage 1: the EPISODE's topic picks the study - a citation must
    # belong to what the whole video is about, not win on one stray
    # word in one scene.
    best_cite, best_ep = None, 2  # require >= 3 episode-level key hits
    for cite in _citations():
        keys = set(cite.get("keys", []))
        if not keys:
            continue
        hits = 0
        for sc in scenes:
            nw = set(re.findall(r"[a-z]+", sc.get("narration", "").lower()))
            hits += len(keys & nw)
            for b in sc.get("beats", []):
                if b.get("kind") == "fact":
                    fw = set(re.findall(r"[a-z]+", (b.get("title", "") + " " +
                                 " ".join(b.get("lines", []))).lower()))
                    hits += 2 * len(keys & fw)
        if hits > best_ep:
            best_cite, best_ep = cite, hits
    if best_cite is None:
        return
    # Stage 2: inside that study's topic, the fact card whose scene
    # matches it best carries the citation.
    keys = set(best_cite.get("keys", []))
    best = None  # (score, -scene_idx, scene_idx, beat)
    for si, sc in enumerate(script.get("scenes", [])):
        if sc.get("type") == "anim":
            continue
        facts = [b for b in sc.get("beats", []) if b.get("kind") == "fact"]
        if not facts:
            continue
        narr_words = set(re.findall(r"[a-z]+", sc.get("narration", "").lower()))
        for b in facts:
            fact_words = set(re.findall(r"[a-z]+", (b.get("title", "") + " " +
                                 " ".join(b.get("lines", []))).lower()))
            score = 2 * len(keys & fact_words) + len(keys & narr_words)
            if score >= 1:
                cand = (score, -si, si, b)
                if best is None or cand[:2] > best[:2]:
                    best = cand
    if best:
        _EP_CITE = best_cite
        _EP_CITE_SCENE = best[2]
        _EP_CITE_AT = best[3].get("at", 0)
        _EP_CITE_TITLE = best[3].get("title")

def _fact_visible(beats, j):
    """True when a fact card is among the beats on screen at phrase j.
    Mirrors draw_beats exactly: swap beats are never drawn, and the 2
    most recent remaining beats stay visible. A focus ring must never
    fire under a card - the annotation would land on the card's text
    instead of the joint."""
    vis = [b for b in beats if b.get("kind") != "swap" and b.get("at", 0) <= j][-2:]
    return any(b.get("kind") == "fact" for b in vis)

def _focus_plan(phrase_tags, beats, scene, resolved, sizes, bounds):
    """phrase index -> (part, frame_x, frame_y): when the narration names
    a body part that has an anchor on the picture currently on screen,
    that joint gets annotated. At most one focus per part per scene and
    at least 5s between focuses, so it never turns into clutter."""
    plan = {}
    last_t, seen = -10.0, set()
    for j, tags in enumerate(phrase_tags):
        if bounds[j] - last_t < 5.0:
            continue
        if _fact_visible(beats, j):
            continue
        cur = resolved.get(current_swap(beats, j, scene["asset"]), scene["asset"])
        anch = _anchors().get(cur)
        if not anch:
            continue
        iw, ih = sizes.get(cur, (W, H))
        s = max(W / iw, H / ih)
        ox, oy = (iw * s - W) / 2, (ih * s - H) / 2
        for w in sorted(tags):
            part = _PART_ALIAS.get(w, w)
            if part in anch and part not in seen:
                fx, fy = anch[part]
                px, py = fx * iw * s - ox, fy * ih * s - oy
                if 60 <= px <= W - 60 and 130 <= py <= H - 210:
                    plan[j] = (part, int(px), int(py))
                    seen.add(part); last_t = bounds[j]
                    break
    return plan

def _draw_focus(fr, part, px, py, tt, age=9.0):
    # v6.1: the model's target rings brighten in over ~1s, they do not
    # snap on - scale the ink up from the dark ground while age < 0.8s.
    f = 1.0 if age >= 0.8 else max(0.15, age / 0.8)
    def C(c):
        return tuple(int(v * f) for v in c)
    d = ImageDraw.Draw(fr)
    r = 36 + int(5 * math.sin(tt * 5.0))
    d.ellipse([px - r, py - r, px + r, py + r], outline=C(RED), width=6)
    d.ellipse([px - r - 13, py - r - 13, px + r + 13, py + r + 13], outline=C(WHITE), width=2)
    d.ellipse([px - 5, py - 5, px + 5, py + 5], fill=C(RED))
    label = _PART_LABEL.get(part, part.upper())
    fnt = F(30)
    tw = d.textlength(label, font=fnt)
    left_side = px < W / 2
    lx = px + 130 if left_side else px - 130 - int(tw) - 36
    ly = max(120, py - 120)
    x0, y0 = px + (62 if left_side else -62), py - 18
    x1, y1 = lx + (0 if left_side else int(tw) + 36), ly + 24
    steps = 26
    for k in range(0, steps, 2):
        xa = x0 + (x1 - x0) * k / steps; ya = y0 + (y1 - y0) * k / steps
        xb = x0 + (x1 - x0) * (k + 1) / steps; yb = y0 + (y1 - y0) * (k + 1) / steps
        d.line([xa, ya, xb, yb], fill=C(WHITE), width=3)
    # v6: the model's annotations end in an arrow, not a bare line -
    # a bold orange arrowhead where the leader meets the ring.
    ang = math.atan2(y0 - y1, x0 - x1)
    ah = 27
    d.polygon([(x0, y0),
               (x0 - ah * math.cos(ang - 0.42), y0 - ah * math.sin(ang - 0.42)),
               (x0 - ah * math.cos(ang + 0.42), y0 - ah * math.sin(ang + 0.42))],
              fill=C((255, 140, 0)))
    d.rounded_rectangle([lx, ly, lx + tw + 36, ly + 48], 8, fill=(8, 10, 12), outline=C(CYAN), width=2)
    d.text((lx + 18, ly + 8), label, font=fnt, fill=C(WHITE))
def _manifest():
    global _MANIFEST
    if _MANIFEST is None:
        m = json.load(open(os.path.join(ROOT, "assets", "manifest.json")))
        _MANIFEST = {im["file"]: im for im in m["images"]}
    return _MANIFEST

def _intra_repeat(f):
    """FIX 3 (owner, 2026-11-29): repeats inside one video are banned
    OUTSIDE the episode's own exercise family - ep 8's pilot matched
    the same grip closeup in two different scenes for two different
    lines. Own-family pictures may cycle naturally (a plank block
    reuses plank pictures); every other file, once it has been a main
    picture this render, must not be selected again."""
    return _USED[f] >= 1 and _manifest().get(f, {}).get("family") != _EP_FAMILY

def _log_intra_fallback(f):
    print(f"INTRA-REPEAT FALLBACK (thin pool): {f} already used "
          f"x{_USED[f]} this episode - no fresh alternative exists")

def _widen_pick(context, fam, exclude):
    """Last-resort widening (mirrors the _auto_pick fix, 2026-11-27;
    extended to _rotate 2026-11-28 after the ep 7 v6.3 proof leaked
    two recent anatomy plates): when every same-role / same-family
    candidate is in _RECENT, ANY fresh picture still beats repeating
    one the last episodes showed. Least-used first, same family
    preferred, anatomy plates last. Returns None only when the whole
    fresh pool is spent - only then may a recent picture repeat."""
    man = _manifest()
    order = {f: i for i, f in enumerate(man)}
    pool = [f for f, im in man.items()
            if im.get("role") in ("still", "closeup", "cycle", "anatomy")
            and f != exclude and f not in _RECENT and _USED[f] < 2]
    if not pool:
        return None
    pool.sort(key=lambda f: (_USED[f],
                             0 if man[f].get("family") == fam else 1,
                             1 if man[f].get("role") == "anatomy" else 0,
                             -(_score(f, context) if context else 0),
                             order[f]))
    if _intra_repeat(pool[0]):
        _log_intra_fallback(pool[0])
    return pool[0]

def _rotate(asset, context=None):
    man = _manifest()
    if asset not in man:
        return asset
    if _USED[asset] == 0 and asset not in _RECENT:
        _USED[asset] += 1
        return asset
    if _USED[asset] == 0 and asset in _RECENT:
        # HARD RULE (Habl, 2026-11-27): even a FIRST use this episode is
        # a repeat if the last episodes showed it -- rotate away to a
        # fresh same-role picture, else a fresh same-family one. Only
        # when the whole family/role pool is recent does it stay.
        role, fam = man[asset].get("role"), man[asset].get("family")
        order = {f: i for i, f in enumerate(man)}
        preds = (lambda im: im.get("role") == role,
                 lambda im: im.get("family") == fam
                 and im.get("role") in ("still", "closeup", "anatomy", "cycle"),
                 lambda im: im.get("role") in ("still", "closeup", "cycle")
                 and context is not None and _score(im["file"], context) >= 2)
        for pred in preds:
            cands = [f for f, im in man.items()
                     if pred(im) and f != asset and f not in _RECENT and _USED[f] < 2]
            if cands:
                cands.sort(key=lambda f: ((1 if _intra_repeat(f) else 0),
                                          -((_score(f, context) if context else 0)),
                                          _USED[f],
                                          0 if man[f].get("family") == fam else 1,
                                          order[f]))
                pick = cands[0]
                if _intra_repeat(pick):
                    _log_intra_fallback(pick)
                _USED[pick] += 1
                print(f"art rotation (recent): {asset} -> {pick}")
                return pick
        pick = _widen_pick(context, fam, asset)
        if pick:
            _USED[pick] += 1
            print(f"art rotation (recent, widened): {asset} -> {pick}")
            return pick
        _USED[asset] += 1
        return asset
    role, fam = man[asset].get("role"), man[asset].get("family")
    order = {f: i for i, f in enumerate(man)}
    cands = [f for f, im in man.items() if im.get("role") == role and f != asset]
    # FIX 3: a non-family picture already shown this episode is not a
    # rotation target while any clean candidate exists.
    clean = [f for f in cands if not _intra_repeat(f)]
    if clean:
        cands = clean
    fresh = [f for f in cands if _USED[f] < 2]
    if fresh:
        cands = fresh
    # HARD RULE: never rotate onto a picture the last episodes showed
    # while a fresh alternative exists.
    nonrecent = [f for f in cands if f not in _RECENT]
    if nonrecent:
        cands = nonrecent
    if not nonrecent:
        # The whole same-role pool aired recently (the ep 7 anatomy-
        # plate leak): widen to any fresh picture before giving up.
        pick = _widen_pick(context, fam, asset)
        if pick:
            _USED[pick] += 1
            print(f"art rotation (widened): {asset} already used -> {pick}")
            return pick
    if not cands:
        _USED[asset] += 1
        return asset
    # Repeats rotate to the picture that best matches what the scene is
    # SAYING (context = the scene's word tags); pictures the last episodes
    # already used are penalised, least-used breaks ties.
    cands.sort(key=lambda f: (-((_score(f, context) if context else 0) - (2 if f in _RECENT else 0)),
                              _USED[f], 0 if man[f].get("family") == fam else 1, order[f]))
    pick = cands[0]
    if _intra_repeat(pick):
        _log_intra_fallback(pick)
    _USED[pick] += 1
    print(f"art rotation: {asset} already used -> {pick}")
    return pick

# ---------- opening-frame variety across episodes ----------
# Consecutive episodes often author the same scene-0 picture (episodes 1 and
# 2 both opened on the balance-test plate). If the PREVIOUS episode (by
# number) opened on the same picture, this episode's opener shifts to the
# next picture of the same family (else same role) in manifest order.
_EP_NUM = 0
def _opener_shift(asset):
    if _EP_NUM <= 1 or not asset:
        return asset
    prev_path = os.path.join(ROOT, "bank", f"{_EP_NUM - 1:03d}.json")
    if not os.path.exists(prev_path):
        return asset
    try:
        prev = json.load(open(prev_path))
        psc = prev["scenes"][0]
        prev_asset = psc.get("asset") or psc.get("art")
    except Exception:
        return asset
    if prev_asset != asset:
        return asset
    man = _manifest()
    if asset not in man:
        return asset
    role, fam = man[asset].get("role"), man[asset].get("family")
    order = list(man)
    pool = [f for f in order if man[f].get("family") == fam and f != asset] or \
           [f for f in order if man[f].get("role") == role and f != asset]
    if not pool:
        return asset
    i = order.index(asset)
    pick = min(pool, key=lambda f: (order.index(f) - i) % len(order))
    print(f"opener shift: ep {_EP_NUM} would repeat ep {_EP_NUM - 1}'s opener {asset} -> {pick}")
    return pick

def _base_resolve(asset, context=None):
    """Scene BASE pictures obey the cross-episode rule too (Habl,
    2026-11-26): if the authored base was shown by a recent episode,
    open the scene on the best-matching same-role picture that was NOT
    in a recent episode; if every alternative is recent too, keep the
    authored base (the repeat stays rare, never forced)."""
    man = _manifest()
    if asset in _RECENT and asset in man:
        role, fam = man[asset].get("role"), man[asset].get("family")
        order = {f: i for i, f in enumerate(man)}
        cands = [f for f, im in man.items()
                 if im.get("role") == role and f != asset and f not in _RECENT]
        if cands:
            cands.sort(key=lambda f: (-(_score(f, context) if context else 0),
                                      _USED[f],
                                      0 if man[f].get("family") == fam else 1,
                                      order[f]))
            pick = cands[0]
            if _intra_repeat(pick):
                _log_intra_fallback(pick)
            _USED[pick] += 1
            print(f"base obey-recent: {asset} -> {pick}")
            return pick
        # Same-role pool exhausted (e.g. every anatomy plate aired in the
        # last episodes): a fresh picture from the same FAMILY in another
        # role still beats repeating the authored base.
        fams = [f for f, im in man.items()
                if im.get("family") == fam
                and im.get("role") in ("still", "closeup", "anatomy", "cycle")
                and f != asset and f not in _RECENT and _USED[f] < 2]
        if fams:
            fams.sort(key=lambda f: (-(_score(f, context) if context else 0),
                                     _USED[f], order[f]))
            pick = fams[0]
            if _intra_repeat(pick):
                _log_intra_fallback(pick)
            _USED[pick] += 1
            print(f"base obey-recent (family): {asset} -> {pick}")
            return pick
    return _rotate(asset, context)

def _auto_pick(cur, shown):
    """Least-used same-role picture != cur and not yet shown this scene
    (auto-refresh target). Same family preferred, manifest order breaks ties."""
    man = _manifest()
    if cur not in man:
        return None
    role, fam = man[cur].get("role"), man[cur].get("family")
    order = {f: i for i, f in enumerate(man)}
    cands = [f for f, im in man.items()
             if im.get("role") == role and f != cur and f not in shown]
    if not cands:
        return None
    # FIX 3: auto-refresh never re-selects a non-family picture that
    # already played this episode while a clean candidate exists.
    clean = [f for f in cands if not _intra_repeat(f)]
    if clean:
        cands = clean
    nonrecent = [f for f in cands if f not in _RECENT]
    if nonrecent:
        cands = nonrecent
    else:
        # HARD RULE: every same-role candidate is a repeat from the last
        # episodes (the anatomy role runs dry exactly like this - all 11
        # plates appeared in eps 1-3). Widen to ANY fresh picture before
        # ever repeating a recent one; plates stay last resort inside the
        # widened pool.
        wide = [f for f, im in man.items()
                if im.get("role") in ("still", "closeup", "cycle", "anatomy")
                and f != cur and f not in shown and f not in _RECENT]
        wide_clean = [f for f in wide if not _intra_repeat(f)]
        if wide_clean:
            wide = wide_clean
        if wide:
            wide.sort(key=lambda f: (_USED[f],
                                     0 if man[f].get("family") == fam else 1,
                                     1 if man[f].get("role") == "anatomy" else 0,
                                     order[f]))
            return wide[0]
    cands.sort(key=lambda f: (1 if f in _RECENT else 0, _USED[f], 0 if man[f].get("family") == fam else 1, order[f]))
    if _intra_repeat(cands[0]):
        _log_intra_fallback(cands[0])
    return cands[0]

# ---------- semantic picture matching ----------
# Every picture carries word tags (from its filename + family + a small hand
# map for the anatomy plates and key poses). Narration is tagged with the
# same vocabulary, and the picture on screen follows the words: when the
# narration moves to a topic another picture describes better, the picture
# swaps to it. Pure keyword scoring -- deterministic, code only, no AI.
_EXTRA_TAGS = {
    "nerve_pathway_plate.webp": {"signal", "brain", "message", "fire", "firing", "electric", "pathway"},
    "ankle_ligament_plate.webp": {"ankle", "stability", "stable", "sprain", "balance", "ligament"},
    "plantar_fascia_plate.webp": {"foot", "sole", "heel", "arch", "fascia"},
    "tibialis_plate.webp": {"shin", "ankle", "foot", "tibialis"},
    "achilles_anatomy_plate.webp": {"ankle", "heel", "tendon", "calf", "achilles"},
    "ren_achilles_profile.webp": {"ankle", "heel", "tendon", "achilles"},
    "ren_eccentric_drop.webp": {"heel", "calf", "ankle", "tendon", "drop"},
    "ren_grip_closeup.webp": {"forearm", "grip", "tendon", "hand", "fingers"},
    "ren_pinch_hold.webp": {"grip", "pinch", "fingers", "forearm"},
    "ren_balance_test.webp": {"ankle", "foot", "stand", "standing", "leg", "balance"},
    "ren_calf_raise.webp": {"ankle", "heel", "foot", "calf"},
    "ren_calf_raise_front.webp": {"ankle", "heel", "foot", "calf"},
    "ren_toe_raise.webp": {"foot", "toe", "shin", "ankle", "tibialis"},
    "ren_horse_stance.webp": {"stand", "standing", "leg", "stance"},
    "ren_jump_peak.webp": {"jump", "vertical", "power", "explosive"},
    "ren_sprint.webp": {"run", "speed", "fast", "leg"},
    "ren_leg_swing.webp": {"leg", "swing", "hip"},
    "knee_anatomy_plate.webp": {"knee", "joint", "leg"},
    "ren_split_squat_top.webp": {"knee", "leg", "lunge", "squat"},
    "ren_split_squat_bottom.webp": {"knee", "leg", "lunge", "squat"},
    "hip_joint_plate.webp": {"hip", "joint"},
    "ren_grip_closeup.webp": {"hand", "finger", "grip"},
    "ren_finger_hang.webp": {"finger", "hand", "hang", "grip"},
    "ren_finger_spread.webp": {"finger", "hand"},
    "ren_thumb_press.webp": {"thumb", "hand", "finger"},
    "ren_pinch_hold.webp": {"finger", "thumb", "hand", "grip"},
    "ren_farmer_carry.webp": {"grip", "hand", "carry", "walk"},
    "ren_grip_squeeze.webp": {"hand", "grip", "squeeze"},
    "forearm_anatomy_plate.webp": {"forearm", "arm", "grip", "wrist"},
    "ren_wrist_lever.webp": {"wrist", "forearm", "hand"},
    "ren_tabletop_press.webp": {"wrist", "hand", "press"},
    "spine_anatomy_plate.webp": {"spine", "back", "posture"},
    "ren_forward_fold.webp": {"back", "hamstring", "fold", "stretch"},
    "shoulder_anatomy_plate.webp": {"shoulder", "joint"},
    "ren_wall_slide.webp": {"shoulder", "arm", "wall"},
    "elbow_anatomy_plate.webp": {"elbow", "joint", "arm"},
    "ren_neck_turn.webp": {"neck", "turn", "head"},
    "ren_neck_hold.webp": {"neck", "head"},
}
_SYN = {"feet": "foot", "ankles": "ankle", "nerves": "nerve", "signals": "signal",
        "calves": "calf", "knees": "knee", "toes": "toe", "fingers": "finger",
        "legs": "leg", "arms": "arm", "hands": "hand", "heels": "heel",
        "pushing": "pushup", "push": "pushup", "pushups": "pushup",
        "hanging": "hang", "jumps": "jump", "jumping": "jump",
        "running": "run", "stands": "stand", "stood": "stand",
        "gripping": "grip", "squeezing": "squeeze", "holding": "hold",
        "holds": "hold", "raises": "raise", "raising": "raise",
        "tendons": "tendon", "ligaments": "ligament", "muscles": "muscle"}
_WEAK = {"forward", "back", "front", "top", "mid", "bottom", "side", "peak",
         "active", "relaxed", "tuck", "weak", "sag", "up", "down"}
_IMG_TAGS = None
def _img_tags():
    global _IMG_TAGS
    if _IMG_TAGS is None:
        tags = {}
        for f, im in _manifest().items():
            primary = set(f.replace(".webp", "").split("_")) - {"ren"} - _WEAK
            secondary = set(_EXTRA_TAGS.get(f, set()))
            if im.get("family"):
                secondary.add(im["family"])
            tags[f] = (primary, secondary)
        _IMG_TAGS = tags
    return _IMG_TAGS

def _text_tags(text):
    return {_SYN.get(w, w) for w in re.findall(r"[a-z]+", text.lower())}

def _score(asset, tagset):
    """Weighted overlap: a word in the picture's own NAME (nerve in
    nerve_pathway_plate) counts double vs a hand-added association
    (ankle on a calf-raise picture) -- so 'ankle nerves' picks the nerve
    plate, not the calf picture."""
    if not tagset:
        return 0
    primary, secondary = _img_tags().get(asset, (set(), set()))
    return 2 * len(primary & tagset) + len(secondary & tagset)

_POOL_ROLES = {"still", "anatomy", "closeup", "cycle"}
def _match_in_pool(pool, tagset, exclude, context=None):
    """The within-episode selection over one candidate pool: an unseen
    picture wins when it matches the words (score >= 2); a picture shown
    this episode may return only if it clearly out-matches (by 2+) and
    has not already appeared twice."""
    man = _manifest()
    order = {f: i for i, f in enumerate(man)}
    cur_fam = man.get(exclude, {}).get("family")
    if not pool:
        return None, 0
    def eff(f):
        return _score(f, tagset)
    def key(f):
        return (-eff(f), -(_score(f, context) if context else 0),
                0 if man[f].get("family") == cur_fam else 1, _USED[f], order[f])
    unseen = sorted((f for f in pool if _USED[f] == 0), key=key)
    # FIX 3: an already-shown picture may return only when it belongs
    # to the episode's own family; a non-family repeat is not a
    # candidate at all (the pinch-hold case).
    seen = sorted((f for f in pool if 0 < _USED[f] < 2 and not _intra_repeat(f)), key=key)
    if unseen and eff(unseen[0]) >= 2:
        return unseen[0], eff(unseen[0])
    if seen and eff(seen[0]) >= 2 and (not unseen or eff(seen[0]) >= eff(unseen[0]) + 2):
        return seen[0], eff(seen[0])
    if unseen:
        return unseen[0], eff(unseen[0])
    if seen:
        return seen[0], eff(seen[0])
    return None, 0

def _best_match(tagset, exclude, context=None):
    """Best picture for these words (never `exclude`). HARD RULE (Habl,
    2026-11-27): a picture shown by any of the last 5 episodes NEVER
    comes back while a fresh picture exists -- the fresh pool is matched
    first, and a recent picture can only win when the fresh pool is
    completely empty."""
    man = _manifest()
    pool = [f for f, im in man.items()
            if im.get("role") in _POOL_ROLES and f != exclude]
    if not pool:
        return None, 0
    fresh = [f for f in pool if f not in _RECENT]
    if fresh:
        return _match_in_pool(fresh, tagset, exclude, context)
    pick, sc_ = _match_in_pool(pool, tagset, exclude, context)
    if pick is None:
        # FIX 3 fallback: the pool is exhausted under the intra-video
        # ban - take the least-used picture in the pool and SAY SO
        # loudly (a thin family is a finding, not a silent repeat).
        order = {f: i for i, f in enumerate(man)}
        pick = min(pool, key=lambda f: (_USED[f], order[f]))
        _log_intra_fallback(pick)
        return pick, _score(pick, tagset)
    if _intra_repeat(pick):
        _log_intra_fallback(pick)
    return pick, sc_

def _prev_opener():
    if _EP_NUM <= 1:
        return None
    try:
        prev = json.load(open(os.path.join(ROOT, "bank", f"{_EP_NUM - 1:03d}.json")))
        sc0 = prev["scenes"][0]
        return sc0.get("asset") or sc0.get("art")
    except Exception:
        return None

def _beat_fade(age):
    """v6.1 (measured from the model by pixel analysis): elements do
    NOT grow from small and never bounce - they fade in fast, in place
    (small widgets ~0.25s, pills/cards ~0.7s; 0.35s is our middle)."""
    if age is None or age >= 0.35:
        return 1.0
    return max(0.0, age / 0.35)

def _pop_paste(fr, layer, box, fade):
    x, y, w, h = box
    crop = layer.crop((x, y, x + w, y + h))
    if fade < 1.0:
        a = crop.split()[3].point(lambda v: int(v * fade))
        crop.putalpha(a)
    fr.paste(crop, (x, y), crop)

# ---------- v6.3: frame-verified model grammar (VERDICT.md) ----------
# The full-catalog frame pass (29 videos, 16,026 frames) SUPERSEDED the
# v6.1 two-video measurement: the model's dominant composition change
# is a multi-frame blur-slide / blur-wipe, section turns take red
# curtain/diagonal wipes, emphasis moments take white manga-burst
# flashes, and demo poses change by ~3-frame crossfades with a dark
# ghost. Hard cuts are the minority. The helpers below implement that
# taxonomy (NO zoom anywhere - Habl's standing rule).
def _dashed_rr(d, box, r, col, width=4, dash=26, gap=16):
    """Dashed rounded-rectangle outline - the model's UNREVEALED card
    treatment (VERDICT Gap 2: '?' + padlock + DASHED boxes, not blur).
    PIL has no dashed primitive, so the outline path is sampled and
    every other dash-length run of segments is drawn."""
    x0, y0, x1, y1 = box
    pts = []
    def _line(ax, ay, bx, by, n=24):
        for i in range(n):
            pts.append((ax + (bx - ax) * i / n, ay + (by - ay) * i / n))
    def _arc(cx, cy, a0, a1, n=10):
        for i in range(n):
            a = math.radians(a0 + (a1 - a0) * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    _line(x0 + r, y0, x1 - r, y0); _arc(x1 - r, y0 + r, -90, 0)
    _line(x1, y0 + r, x1, y1 - r); _arc(x1 - r, y1 - r, 0, 90)
    _line(x1 - r, y1, x0 + r, y1); _arc(x0 + r, y1 - r, 90, 180)
    _line(x0, y1 - r, x0, y0 + r); _arc(x0 + r, y0 + r, 180, 270)
    pts.append(pts[0])
    dist = [0.0]
    for i in range(1, len(pts)):
        dist.append(dist[-1] + math.hypot(pts[i][0] - pts[i - 1][0],
                                          pts[i][1] - pts[i - 1][1]))
    for i in range(1, len(pts)):
        if ((dist[i] + dist[i - 1]) / 2) % (dash + gap) < dash:
            d.line([pts[i - 1], pts[i]], fill=col, width=width)

def _trans_frame(a, b, u, slide=90):
    """One frame of the model's default composition change (VERDICT
    SS1): a directional blur-slide - the outgoing frame smears sideways
    and blurs (peak blur mid-transition) while the incoming frame
    sharpens into place. u in [0, 1]. Frames are overscanned ~5% so
    the slide never opens a bare edge."""
    from PIL import ImageFilter
    big = (int(W * 1.05) + 2, int(H * 1.05) + 2)
    r = 11 * math.sin(math.pi * u)
    def prep(im, dx):
        im2 = im.resize(big, Image.BICUBIC)
        if r > 0.4:
            im2 = im2.filter(ImageFilter.GaussianBlur(r))
        canvas = Image.new("RGB", (W, H), DARK)
        canvas.paste(im2, (dx - (big[0] - W) // 2, -(big[1] - H) // 2))
        return canvas
    return Image.blend(prep(a, -int(slide * u)),
                       prep(b, int(slide * (1 - u))), u)

def _wipe_frame(a, b, u):
    """Red curtain wipe with a slanted edge (VERDICT SS1: red
    curtain/diagonal wipes at section turns). The curtain sweeps in
    over the outgoing frame, then sweeps out to reveal the incoming."""
    fr = (a if u < 0.5 else b).copy()
    d = ImageDraw.Draw(fr)
    slant = 260
    edge = -slant + (W + 2 * slant) * (u * 2 if u < 0.5 else (u - 0.5) * 2)
    if u < 0.5:
        d.polygon([(0, 0), (edge + slant, 0), (edge, H), (0, H)], fill=(200, 30, 26))
    else:
        d.polygon([(edge + slant, 0), (W, 0), (W, H), (edge, H)], fill=(200, 30, 26))
    return fr

def _draw_burst(fr, cx, cy, inten):
    """White manga-burst flash (VERDICT SS1: radiating-line flashes at
    emphasis moments). inten 0..1 scales length and brightness."""
    if inten <= 0.02:
        return
    d = ImageDraw.Draw(fr)
    c = int(255 * inten)
    for k in range(16):
        ang = 2 * math.pi * k / 16 + (0.13 if k % 2 else 0.0)
        ln = (260 + (k % 4) * 90) * (0.35 + 0.65 * inten)
        d.line([cx, cy, cx + ln * math.cos(ang), cy + ln * math.sin(ang)],
               fill=(c, c, c), width=6)

_FLASH_SEEN = set()
_FLASH_MAX = 4
def _flash_fact(fr, scene_idx, at, cx, cy, inten):
    """Burst flashes stay SPARING (the model flashes a handful of
    times per video): only the first _FLASH_MAX fact-card arrivals of
    the episode flash; later arrivals just fade in as before."""
    key = (scene_idx, at)
    if key not in _FLASH_SEEN:
        if len(_FLASH_SEEN) >= _FLASH_MAX:
            return
        _FLASH_SEEN.add(key)
    _draw_burst(fr, cx, cy, inten)

def _cite_n(cite):
    """Sample size carried by a citation's pill text ('n=522',
    'n=139,691'), or None when the pill carries none."""
    if not cite:
        return None
    m = re.search(r"\bn\s*=\s*([\d,]+)", cite.get("pill", ""))
    return int(m.group(1).replace(",", "")) if m else None

def _draw_people(d, x, y, n, cols=12, rows=3):
    """GAP 8 pictogram (VERDICT): a study's sample size as an array of
    little people - the model's people-icon stat charts. The 36-cell
    grid is symbolic: every cell fills when n >= 36; for a smaller n
    the first n cells fill and the rest stay dark outlines."""
    total = cols * rows
    filled = total if n >= total else max(0, n)
    for i in range(total):
        gx, gy = x + (i % cols) * 19, y + (i // cols) * 31
        if i < filled:
            d.ellipse([gx + 3, gy, gx + 13, gy + 10], fill=GOLD)
            d.rounded_rectangle([gx + 1, gy + 12, gx + 15, gy + 27], 5, fill=GOLD)
        else:
            d.ellipse([gx + 3, gy, gx + 13, gy + 10], outline=(70, 70, 76), width=2)
            d.rounded_rectangle([gx + 1, gy + 12, gx + 15, gy + 27], 5,
                                outline=(70, 70, 76), width=2)

def _draw_test_timer(fr, elapsed):
    """The model's test dial (VERDICT SS7.3): a circular timer that
    COUNTS UP on screen while the viewer performs the opening test -
    white ring, sweeping cyan arc, big seconds in the middle. The
    follow-along timer block (render2) already counts its phases down;
    this is the missing piece, the count-up dial over the test scene."""
    cx, cy, r = 700, 176, 80
    d = ImageDraw.Draw(fr)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(10, 10, 12), outline=WHITE, width=6)
    frac = (elapsed % 60) / 60.0
    if frac > 0:
        d.arc([cx - r, cy - r, cx + r, cy + r], start=-90,
              end=-90 + 360 * frac, fill=CYAN, width=10)
    s = str(int(elapsed))
    d.text((cx - d.textlength(s, font=F(62)) / 2, cy - 40), s, font=F(62), fill=WHITE)
    t = "SEC"
    d.text((cx - d.textlength(t, font=F(22)) / 2, cy + 30), t, font=F(22), fill=GREY)

def draw_beats(fr, beats, j, scene_idx=None, tt=None, bounds=None):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    visible = [b for b in beats if b.get("kind") != "swap" and j >= b.get("at", 0)][-2:]
    # DEFECT FIX (2026-11-29, ep 8 pilot): a bars card and a fact card
    # in the same visible pair stack on the same corner and bury each
    # other's text (proof frames at ~5:18: SIZE VS SYSTEM drawn over
    # ANTI-MOVEMENT). Like focus rings, bars YIELD to a fact card:
    # while the fact card is on screen the bars wait, and they surface
    # as soon as the fact card rotates out of the visible pair.
    if any(b.get("kind") == "fact" for b in visible):
        visible = [b for b in visible if b.get("kind") != "bars"]
    for b in visible:
        kind = b["kind"]; pos = b.get("pos", "tr")
        age = (tt - bounds[b.get("at", 0)]) if (tt is not None and bounds is not None) else None
        if kind == "fact":
            cited = (_EP_CITE is not None and scene_idx == _EP_CITE_SCENE
                     and b.get("at", 0) == _EP_CITE_AT and b.get("title") == _EP_CITE_TITLE)
            n_pic = _cite_n(_EP_CITE) if cited else None
            w_ = 860
            h_ = (560 if n_pic else 452) if cited else 300
            x, y = _beat_xy(pos, w_, h_)
            d.rounded_rectangle([x, y, x + w_, y + h_], 18, fill=(18, 18, 18, 240), outline=GOLD, width=3)
            d.text((x + 28, y + 22), b.get("title", ""), font=F(fit_size(b.get("title", ""), 46, w_ - 56)), fill=GOLD)
            yy = y + 92
            for ln in b.get("lines", [])[:2]:
                d.text((x + 28, yy), ln, font=F(fit_size(ln, 36, w_ - 56, False), False), fill=WHITE); yy += 62
            if cited:
                # GAP 5: the receipt - red STUDY pill, cite, journal,
                # sample pill and the study's own finding, in the card.
                cy = y + 296
                d.line([x + 28, cy, x + w_ - 28, cy], fill=GREY, width=2)
                d.rounded_rectangle([x + 28, cy + 16, x + 158, cy + 56], 8, fill=RED)
                tw = probe.textlength("STUDY", font=F(26))
                d.text((x + 93 - tw / 2, cy + 23), "STUDY", font=F(26), fill=WHITE)
                d.text((x + 176, cy + 21), _EP_CITE["cite"], font=F(30), fill=WHITE)
                sub = f"{_EP_CITE['journal']} · {_EP_CITE['pill']}"
                d.text((x + 28, cy + 68), sub, font=F(fit_size(sub, 25, w_ - 56, False), False), fill=GREY)
                d.text((x + 28, cy + 100), _EP_CITE["finding"],
                       font=F(fit_size(_EP_CITE["finding"], 28, w_ - 56, False), False), fill=GOLD)
                if n_pic:
                    # GAP 8 (VERDICT): the sample size as a people-icon
                    # array under the finding - the model's pictogram
                    # stat charts. Cards whose citation carries no n
                    # keep the old shape unchanged.
                    py = y + 442
                    _draw_people(d, x + 28, py, n_pic)
                    d.text((x + 286, py + 4), f"n = {n_pic:,}", font=F(44), fill=GOLD)
                    d.text((x + 286, py + 58), "PEOPLE IN THE STUDY",
                           font=F(24, False), fill=GREY)
            _pop_paste(fr, layer, (x, y, w_, h_), _beat_fade(age))
            if age is not None and age < 0.125:
                # Measured burst span (VERDICT strips, v06 @262.9s):
                # ~4 frames at 30fps total - 2 full-white + ~2 decaying.
                # At our 8fps generation that is exactly the arrival
                # frame; a longer window smeared the flash to ~11
                # output frames, ~3x the model's.
                _flash_fact(fr, scene_idx, b.get("at", 0), x + w_ // 2,
                            y + h_ // 2, 1 - 0.35 * (age / 0.125))
            continue
        if kind == "chip":
            t = b["text"]; w_ = int(probe.textlength(t, font=F(40))) + 56; h_ = 84
            x, y = _beat_xy(pos, w_, 84)
            d.rounded_rectangle([x, y, x + w_, y + 84], 18, fill=(18, 18, 18, 235), outline=CYAN, width=3)
            d.text((x + 28, y + 20), t, font=F(40), fill=WHITE)
        elif kind == "stat":
            t = b["text"]
            gm = re.match(r"\s*[~+]?(\d+)%\s*\+?\s*$", t)
            if gm:
                # GAP 4 instrument: a percentage stat becomes a gauge -
                # a ring filled to the value, the % in the middle.
                pct = min(int(gm.group(1)), 100)
                w_, h_ = 430, 300
                x, y = _beat_xy(pos, w_, h_)
                d.rounded_rectangle([x, y, x + w_, y + h_], 18, fill=(18, 18, 18, 235), outline=CYAN, width=3)
                cx, cy, rad = x + w_ // 2, y + 128, 84
                d.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=0, end=360, fill=GREY, width=18)
                if pct:
                    d.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=-90, end=-90 + 3.6 * pct, fill=CYAN, width=18)
                pt = f"{pct}%"
                tw = probe.textlength(pt, font=F(48))
                d.text((cx - tw / 2, cy - 32), pt, font=F(48), fill=WHITE)
                _lbl = b.get("label", "")
                if _lbl:
                    lf = F(fit_size(_lbl, 28, w_ - 48, False), False)
                    tw = probe.textlength(_lbl, font=lf)
                    d.text((x + (w_ - tw) / 2, y + 240), _lbl, font=lf, fill=GREY)
            else:
                w_ = 430; h_ = 190
                x, y = _beat_xy(pos, w_, 190)
                d.rounded_rectangle([x, y, x + w_, y + 190], 18, fill=(18, 18, 18, 235), outline=CYAN, width=3)
                d.text((x + 28, y + 16), t, font=F(fit_size(t, 84, w_ - 56)), fill=CYAN)
                _lbl = b.get("label", "")
                d.text((x + 30, y + 122), _lbl, font=F(fit_size(_lbl, 30, w_ - 58, False), False), fill=GREY)
        elif kind == "mark":
            sym = "✓" if b.get("ok", True) else "✗"
            col = CYAN if b.get("ok", True) else RED
            t = b.get("text", ""); w_ = int(probe.textlength(t, font=F(40))) + 170; h_ = 110
            x, y = _beat_xy(pos, w_, 110)
            d.rounded_rectangle([x, y, x + w_, y + 110], 18, fill=(18, 18, 18, 235), outline=col, width=3)
            d.text((x + 26, y + 14), sym, font=F(72), fill=col)
            d.text((x + 118, y + 32), t, font=F(40), fill=WHITE)
        elif kind == "bars":
            w_, h_ = 600, 240
            x, y = _beat_xy(pos, w_, h_)
            d.rounded_rectangle([x, y, x + w_, y + h_], 18, fill=(18, 18, 18, 235), outline=GREY, width=2)
            d.text((x + 28, y + 18), b.get("title", ""), font=F(fit_size(b.get("title", ""), 34, w_ - 56)), fill=GOLD)
            yy = y + 76
            for label, pct, colname in b["items"]:
                col = CYAN if colname == "cyan" else ((200, 60, 60) if colname == "red" else GREY)
                d.text((x + 28, yy), label, font=F(fit_size(label, 32, 148, False), False), fill=WHITE)
                bw = int(330 * pct / 100)
                d.rounded_rectangle([x + 190, yy + 4, x + 190 + bw, yy + 34], 8, fill=col)
                d.text((x + 200 + bw, yy), f"{pct}", font=F(32), fill=col)
                yy += 66
        elif kind == "pip":
            img = Image.open(os.path.join(ROOT, "assets", b["asset"])).convert("RGBA")
            img = fit_cover(img, 500, 290)
            w_, h_ = 500, 290
            x, y = _beat_xy(pos, 500, 290)
            layer.paste(img, (x, y))
            d.rectangle([x, y, x + 500, y + 290], outline=CYAN, width=4)
            if b.get("label"):
                d.rectangle([x, y + 244, x + 500, y + 290], fill=(0, 0, 0))
                d.text((x + 16, y + 250), b["label"], font=F(30), fill=WHITE)
        _pop_paste(fr, layer, (x, y, w_, h_), _beat_fade(age))
    return fr

def _speech_units(phs):
    """Group display phrases into SPEECH units. A human talking does not
    stop in the middle of a sentence -- least of all while explaining --
    so the voice is synthesised per complete sentence, never per display
    chunk. A very long sentence may split once, at a clause edge (comma,
    semicolon, colon) past 16 words. Returns [(text, [phrase indices])]."""
    units, cur_text, cur_idx = [], [], []
    def flush():
        if cur_text:
            units.append((" ".join(cur_text), list(cur_idx)))
            cur_text.clear(); cur_idx.clear()
    for j, ph in enumerate(phs):
        cur_text.append(ph.strip()); cur_idx.append(j)
        words = sum(len(t.split()) for t in cur_text)
        if ph.rstrip().endswith((".", "!", "?")):
            flush()
        elif words >= 16 and ph.rstrip().endswith((",", ";", ":")):
            flush()
    flush()
    return units

# ---------- v6.3 voice naturalness (Task E, measured first) ----------
# VOICE_CHECK.md measured the robotic tells, ranked: (1) our pause
# after EVERY sentence was a fixed 0.50s (SD 0.00) while the model's
# narrator pauses median 0.18-0.38s with a wide spread; (2) our
# sentence-rate CV was 0.12 vs his 0.18-0.24 at a fixed 1.05 speed;
# (3) his delivery PUNCHES hooks/imperatives (intensity + pitch lift)
# while ours is level; (4) ~half his sentence gaps carry an audible
# breath, ours were digital silence. The upgrades below are all
# deterministic (crc32-seeded by the unit text - same input, same
# output, no runtime AI) and keep the am_michael identity and the
# locked music mix untouched.
_IMPERATIVES = {"sit", "stand", "hold", "lift", "grab", "hang", "stop",
                "look", "count", "squeeze", "brace", "push", "pull",
                "keep", "drop", "bend", "lock", "breathe", "try", "test",
                "remember", "watch", "listen", "start", "stay", "feel",
                "notice", "check", "take", "press", "reach", "step",
                "lean", "tuck", "flex", "raise", "lower", "grip",
                "pinch", "curl", "point", "land", "jump"}

def _is_emphasis(text):
    """Heuristic DRIVE detection: a speech unit is a punched line when
    it is a short imperative, a number reveal, ends in '!', or carries
    a shouted (all-caps) word."""
    t = text.strip()
    words = t.split()
    if not words:
        return False
    if t.endswith("!"):
        return True
    if re.search(r"\b(?:\d+|ten|twenty|thirty|forty|fifty|sixty|five|fifteen)"
                 r"\s*(?:seconds?|secs?|minutes?|mins?|reps?)\b", t, re.I):
        return True
    if any(len(w) >= 3 and w.isupper() for w in words):
        return True
    if len(words) <= 9:
        first = re.sub(r"[^A-Za-z']", "", words[0]).lower()
        if first in _IMPERATIVES:
            return True
    return False

def _unit_rand(text, salt=0):
    """Deterministic 0..1 from the unit text (crc32 - Python's hash()
    is salted per process and would break reproducibility)."""
    return (zlib.crc32(text.encode("utf-8"), salt) % 10000) / 10000.0

def _pitch_lift(wav, out_wav, factor=1.03):
    """+3% pitch at the same duration for emphasis units (Kokoro has
    no pitch control): asetrate raises pitch and speed together,
    atempo restores the duration. Any failure returns the original."""
    try:
        run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af",
             f"asetrate={int(24000 * factor)},aresample=24000,atempo={1 / factor:.4f}",
             out_wav])
        if os.path.exists(out_wav) and os.path.getsize(out_wav) > 1000:
            return out_wav
    except Exception:
        pass
    return wav

def _breath(seed_text, seconds=0.3):
    """A short, quiet synthesized breath: band-limited noise (400Hz-
    3.5kHz) under a smooth in-out envelope, RMS-normalised to 1 - the
    caller scales it to ~-26 dB under the voice. Deterministic."""
    rng = np.random.default_rng(zlib.crc32(seed_text.encode("utf-8"), 77))
    n = int(seconds * SR)
    noise = rng.standard_normal(n).astype(np.float32)
    X = np.fft.rfft(noise)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    X[(freqs < 400) | (freqs > 3500)] = 0
    b = np.fft.irfft(X, n).astype(np.float32)
    b *= np.sin(np.linspace(0, np.pi, n)) ** 1.5
    rms = float(np.sqrt(np.mean(b ** 2))) or 1.0
    return b / rms

def scene_audio(phs, tmp, tag, lead_pause=0.0):
    """Returns (wav_path, phrase_bounds, total). The VOICE speaks in
    complete sentences (see _speech_units); the display-phrase bounds
    are interpolated inside each sentence by word share, so on-screen
    text, beats and picture swaps keep their timing while the
    narration never stops mid-sentence. v6.3: per-unit speed micro-
    variation, emphasis shaping (firmer + louder + pitch-lifted
    punched lines), per-joint pause variation and breaths at natural
    joints - see the Task E block above."""
    units = _speech_units(phs)
    uwavs, emps, gains = [], [], []
    for k, (t, _) in enumerate(units):
        emp = _is_emphasis(t)
        delta = (_unit_rand(t) - 0.5) * 0.07            # speed ±3.5%
        mul = 1.0 + delta + (0.03 if emp else 0.0)      # punched: firmer
        w = tts(t, os.path.join(tmp, f"{tag}_u{k}"), speed_mul=mul)
        if emp:
            w = _pitch_lift(w, os.path.join(tmp, f"{tag}_u{k}_p.wav"))
        uwavs.append(w); emps.append(emp)
        gains.append(1.26 if emp else 1.0 + (_unit_rand(t, 5) - 0.5) * 0.09)
    udurs = [dur(w) for w in uwavs]
    # Per-joint pauses (measured tell #1): base ~0.42s varied ±0.18 by
    # the unit's seed, +0.18 after a punched or long line - a spread
    # like the model's (median ~0.3s, tails to ~0.85s), never a constant.
    gaps = []
    for k in range(len(units) - 1):
        g = 0.42 + (_unit_rand(units[k][0], 9) - 0.5) * 0.36
        if emps[k] or len(units[k][0].split()) >= 14:
            g += 0.18
        gaps.append(round(min(0.85, max(0.2, g)), 3))
    total = lead_pause + sum(udurs) + sum(gaps)
    # decode every unit once (breath level keys off the voice's RMS)
    decoded = []
    for w in uwavs:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", w, "-f", "f32le", "-ac", "1",
                              "-ar", str(SR), "-"], capture_output=True).stdout
        decoded.append(np.frombuffer(raw, dtype=np.float32))
    rms_ref = float(np.median([np.sqrt(np.mean(v ** 2)) for v in decoded if len(v)] or [0.1]))
    track = np.zeros(int(total * SR) + SR // 2, dtype=np.float32)
    bounds = [0.0] * (len(phs) + 1)
    bounds[0] = lead_pause
    t = lead_pause
    for k, ((utext, idxs), v) in enumerate(zip(units, decoded)):
        # breath at natural joints: before a punched line, after a
        # long line, or at the scene head when the lead pause has room
        breath_due = (emps[k] or (k > 0 and len(units[k - 1][0].split()) >= 14)
                      or (k == 0 and lead_pause >= 0.46))
        if breath_due:
            b = _breath(utext) * (rms_ref * 0.05)
            b0 = int((t - 0.07 - len(b) / SR) * SR)
            if b0 >= 0:
                track[b0:b0 + len(b)] += b[:max(0, len(track) - b0)]
        s0 = int(t * SR); track[s0:s0 + len(v)] += (v * gains[k])[:max(0, len(track) - s0)]
        wcounts = [max(1, len(phs[j].split())) for j in idxs]
        wtot = sum(wcounts); acc = 0
        for m, j in enumerate(idxs):
            bounds[j] = t + udurs[k] * acc / wtot
            acc += wcounts[m]
        t += udurs[k] + (gaps[k] if k < len(units) - 1 else 0.0)
        bounds[idxs[-1] + 1] = t
    print(f"voice scene {tag}: {len(units)} units, {sum(emps)} emphasis, "
          f"gaps {min(gaps) if gaps else 0:.2f}-{max(gaps) if gaps else 0:.2f}s")
    out = os.path.join(tmp, f"{tag}_full.wav")
    p = subprocess.run(["ffmpeg", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                        "-c:a", "pcm_s16le", out], input=track.tobytes(), capture_output=True)
    if p.returncode != 0: raise RuntimeError("scene audio failed")
    return out, bounds, total

# ---------- v6.8 PUNCH STRIP (owner order, given twice) ----------
# The old strip tiled EVERY display phrase across the bottom of the
# frame, so the whole narration scrolled past as text - script
# captions, whatever we called them. The full-catalog frame audit of
# the model channel shows ZERO sentence captions: the screen carries
# a short PUNCH (<=4 words - a number, a command, a key term) at an
# emphasis moment, and nothing the rest of the time. The strip now
# works at SENTENCE level, on the same _speech_units grouping the
# voice speaks: each sentence yields at most one punch, or nothing.
# Deterministic rules, in priority order:
#   1. a number with a unit -> "10 SEC" (the channel's core device)
#   2. an authored ALL-CAPS emphasis run -> the caps words (<=4)
#   3. a short imperative -> its first words, cut at a clause edge
#   4. a short exclamation (<=4 words) -> the whole line
# Anything else - explanations, clauses, fragments - shows NOTHING.
_PUNCH_WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
                    "fifteen": 15, "sixteen": 16, "seventeen": 17,
                    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
                    "forty": 40, "fifty": 50, "sixty": 60}
_PUNCH_UNITS = {"second": "SEC", "seconds": "SEC", "sec": "SEC", "secs": "SEC",
                "minute": "MIN", "minutes": "MIN", "min": "MIN", "mins": "MIN",
                "rep": "REPS", "reps": "REPS", "percent": "%", "cm": "CM",
                "day": "DAYS", "days": "DAYS", "times": "TIMES"}
_PUNCH_NUM_RE = (r"\b(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|"
                 r"ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
                 r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty)"
                 r"\s*(seconds?|secs?|minutes?|mins?|reps?|percent|%|cm|days?|times)\b")
# Words that open a subordinate clause or a trailing adjunct: a punch
# must end BEFORE them, so it can never trail off into a fragment.
_PUNCH_CUT = {"until", "before", "when", "while", "because", "and", "but",
              "so", "as", "if", "for", "just", "once", "than", "with"}
_PUNCH_VERBS = _IMPERATIVES | {"rest", "go", "build", "comment", "subscribe",
                               "use", "add", "meet", "train"}

def _punch_clean(w):
    return w.strip(".,!?;:\"'()")

def _punch_for_unit(text):
    """One spoken sentence -> a <=4-word punch, or None (show nothing)."""
    t = " ".join(str(text).split()).strip()
    words = t.split()
    if not words:
        return None
    m = re.search(_PUNCH_NUM_RE, t, re.I)
    if m:
        num = m.group(1)
        if not num.isdigit():
            num = str(_PUNCH_WORD_NUMS[num.lower()])
        unit = _PUNCH_UNITS.get(m.group(2).lower(), m.group(2).upper())
        return num + unit if unit == "%" else f"{num} {unit}"
    m = re.search(r"\b(\d+)\s*x\b", t, re.I)
    if m:
        return m.group(1) + "X"
    caps = [c for c in (_punch_clean(w) for w in words)
            if len(c) >= 3 and c.isupper()]
    if caps:
        return " ".join(caps[:4])
    first = _punch_clean(words[0]).lower()
    if first in _PUNCH_VERBS and len(words) <= 14:
        out = []
        for w in words[:4]:
            cw = _punch_clean(w)
            if not cw:
                break
            if out and cw.lower() in _PUNCH_CUT:
                break
            out.append(cw)
            if w.rstrip().endswith((",", ";", ":")):
                break
        if out:
            return " ".join(out)
    if t.endswith("!") and len(words) <= 4:
        return " ".join(_punch_clean(w) for w in words)
    return None

def _strip_cache(phs, bounds, tag=""):
    """Per-phrase strip images under the v6.8 punch rule: the punch PNG
    for phrases inside a punched sentence's first ~3.2s, else None (the
    frame loops paste nothing - picture only)."""
    out = [None] * len(phs)
    pngs = {}
    punched = []
    for text, idxs in _speech_units(phs):
        punch = _punch_for_unit(text)
        if not punch:
            continue
        punched.append(punch)
        if punch not in pngs:
            pngs[punch] = phrase_png(punch)
        t0 = bounds[idxs[0]]
        for j in idxs:
            if bounds[j] - t0 <= 3.2:
                out[j] = pngs[punch]
    if punched:
        print(f"strip {tag}: {len(punched)} punches {punched}")
    return out

def hud5(script, scene, done_upto):
    """v6.3.2 FURNITURE SIMPLIFICATION (Habl's decision, backed by the
    full-catalog frame audit): Rep Theory does NOT pin furniture all
    video - devices appear at moments, labels stay simple, the screen
    breathes. The old hud5 pinned the chapter banner, the TR step
    ladder, the bottom checklist bar, the brand and a BE SAFE pill on
    EVERY frame. Now hud5 draws ONLY the TL chapter banner (white bold
    caps on a dark bar, red stripe at the bar's left edge), and the
    scene frame loops paste it solely during the first ~2.5s of a
    section's first scene (scene["_section_start"]). Everything else
    lives where it carries information: the checklist on the roadmap /
    route / tease cards (their own drawings), BE SAFE on the safety
    card, the brand on the title and end cards."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    sec = scene.get("section", "")
    if sec:
        tw0 = d.textlength(sec, font=F(34))
        d.rounded_rectangle([30, 24, 66 + tw0 + 26, 88], 10, fill=(14, 14, 14, 238))
        d.rectangle([30, 24, 44, 88], fill=RED + (255,))
        d.text((62, 38), sec, font=F(34), fill=WHITE + (255,))
    return im

def _hud_none(script, scene, done_upto):
    """Transparent overlay handed to render2.timer_segment (v6.3.2):
    the timer keeps its own dial, exercise label and round counter -
    the global furniture no longer rides on it."""
    return Image.new("RGBA", (W, H), (0, 0, 0, 0))

def narrated_frames(script, scene, tmp, idx, tag=None, scene_idx=None):
    ftag = idx if tag is None else tag
    phs = scene.get("_phrases") or phrases5(scene["narration"])
    aud, bounds, total = scene_audio(phs, tmp, f"s{ftag}", scene.get("lead_pause", 0.0))
    is_card = scene["type"] == "card"
    base_art = None
    swap_cache = {}
    sizes = {}
    focus = {}
    beats = list(scene.get("beats", []))
    resolved = {}
    pre = {}
    vwindows, vplate = [], None
    if not is_card:
        opener = scene["asset"]
        scene_tags = _text_tags(scene["narration"])
        phrase_tags = [_text_tags(ph) for ph in phs]
        # Opening frame: the picture that best matches the opening words
        # (first ~5 phrases). The previous episode's opener is penalised so
        # consecutive episodes never open on the same picture when a close
        # alternative matches the words just as well.
        if idx == 0:
            open_tags = set()
            for t in phrase_tags[:5]:
                open_tags |= t
            prev_o = _prev_opener()
            man = _manifest()
            order = {f: i for i, f in enumerate(man)}
            # The opener is a hero frame: a Ren picture, never an anatomy
            # plate (plates enter later, when the words go anatomical).
            cands = [f for f, im in man.items() if im.get("role") in ("still", "closeup", "cycle")]
            def _okey(f):
                s = _score(f, open_tags) - (1 if f == prev_o else 0)
                return (-s, 1 if f == prev_o else 0, _USED[f], order[f])
            # HARD RULE: the opener comes from pictures the last episodes
            # did NOT show, whenever such a picture exists.
            fresh_c = [f for f in cands if f not in _RECENT]
            pick = min(fresh_c, key=_okey) if fresh_c else (min(cands, key=_okey) if cands else opener)
            if _score(pick, open_tags) <= 0 and pick != opener and opener not in _RECENT:
                pick = opener  # nothing fresh matches the words: keep the author's (if it is not itself a repeat)
            if pick == opener and opener == prev_o:
                pick = _opener_shift(opener)  # no match anywhere + a repeat: shift
            if pick != opener:
                pre[opener] = pick
                _USED[pick] += 1
                print(f"opener match ep {_EP_NUM}: {opener} -> {pick}")
        # The picture follows the words: when the narration's topic moves to
        # a picture that matches better, swap to it (min hold 6s so it never
        # flickers). If a picture still holds past the cap (15s hook scene,
        # 25s later) with no better match in the words, fall back to the
        # authored picture, else the least-used same-family picture.
        # HARD RULE: resolve the scene's base picture NOW, through the
        # no-repeat rotation, so the cap fallback below returns to the
        # RESOLVED (fresh) base - never to the authored file when the
        # last episodes already showed it.
        if opener not in resolved:
            resolved[opener] = pre[opener] if opener in pre else _base_resolve(opener, scene_tags)
        cap = 15 if idx == 0 else 25
        cur = pre.get(opener, opener)
        shown = {cur}
        last = 0.0
        authored = {b.get("at", 0): b for b in beats if b.get("kind") == "swap"}
        for j in range(len(phs)):
            if j in authored:
                cur = authored[j].get("asset", cur); shown.add(cur); last = bounds[j]
            held = bounds[j] - last
            # GAP 6 (hook density): Rep Theory cuts a new still every
            # 2-3s across the first seconds. In the opening scene's
            # first 12s the semantic swap may fire after 2.5s instead
            # of 6s, and if the words offer no match for 5s a
            # same-family refresh fires anyway - the hook never sits
            # on one picture. After 12s the normal rules return.
            sprint = idx == 0 and bounds[j] < 12
            if held >= (2.5 if sprint else 6):
                best, sc_ = _best_match(phrase_tags[j], exclude=cur, context=scene_tags)
                if best and sc_ >= 2:
                    beats.append({"at": j, "kind": "swap", "asset": best})
                    pre[best] = best
                    _USED[best] += 1
                    shown.add(best); cur = best; last = bounds[j]
                    print(f"match scene {idx} @{bounds[j]:.0f}s: '{phs[j][:44]}' -> {best} (score {sc_})")
                    continue
            if sprint and held >= 5:
                pick = _auto_pick(cur, shown)
                if pick:
                    beats.append({"at": j, "kind": "swap", "asset": pick})
                    pre[pick] = pick
                    _USED[pick] += 1
                    shown.add(pick); cur = pick; last = bounds[j]
                    print(f"sprint refresh scene {idx} @{bounds[j]:.0f}s -> {pick}")
                    continue
            if held >= cap:
                pick = None
                if cur != opener:
                    pick = opener  # back to the base (drawn via its resolved, fresh image)
                else:
                    pick = _auto_pick(cur, shown)
                if pick:
                    beats.append({"at": j, "kind": "swap", "asset": pick})
                    if pick != opener:
                        pre[pick] = pick
                        _USED[pick] += 1
                    shown.add(pick); cur = pick; last = bounds[j]
                    print(f"auto-refresh (no match) scene {idx} @{bounds[j]:.0f}s -> {pick}")
        beats.sort(key=lambda b: b.get("at", 0))
        # Resolve every picture this scene will show through the episode
        # rotation ONCE (first use in the episode stays, repeats rotate to
        # the best-matching picture for the scene's words).
        for a in [scene["asset"]] + [b.get("asset") for b in beats
                                     if b.get("kind") in ("swap", "pip") and b.get("asset")]:
            if a not in resolved:
                resolved[a] = pre[a] if a in pre else (
                    _base_resolve(a, scene_tags) if a == scene["asset"]
                    else _rotate(a, scene_tags))
        _bim = Image.open(os.path.join(ROOT, "assets", resolved[scene["asset"]]))
        sizes[resolved[scene["asset"]]] = _bim.size
        base_art = fit_cover(_bim.convert("RGB"), W, H)
        # v5: pre-load every swap target so the picture can change mid-scene.
        # Cache is keyed by the AUTHORED name; the image is the resolved one.
        for b in beats:
            if b.get("kind") == "swap" and b.get("asset"):
                _sim = Image.open(os.path.join(ROOT, "assets", resolved[b["asset"]]))
                sizes[resolved[b["asset"]]] = _sim.size
                swap_cache[b["asset"]] = fit_cover(_sim.convert("RGB"), W, H)
        # Versus plates in the video (2026-11-29): at a middle-section
        # comparison beat, the big guy comes ON SCREEN for the beat's
        # visible window; the semantic picture resumes after it.
        vwindows = _versus_windows(script, scene, beats)
        if vwindows:
            vplate = vwindows[0][2]
            resolved[vplate] = vplate
            _vim = Image.open(os.path.join(ROOT, "assets", vplate))
            sizes[vplate] = _vim.size
            swap_cache[vplate] = fit_cover(_vim.convert("RGB"), W, H)
            for _vs, _ve, _vp in vwindows:
                _USED[vplate] += 1
                print(f"versus in-video scene {idx}: {vplate} "
                      f"phrases {_vs}..{_ve if _ve is not None else 'end'}")
        focus = _focus_plan(phrase_tags, beats, scene, resolved, sizes, bounds)
        if vwindows:
            # No focus ring on the versus plate: its anchors belong to
            # the picture it replaces.
            focus = {j_: v for j_, v in focus.items()
                     if not any(s_ <= j_ and (e_ is None or j_ < e_)
                                for s_, e_, _p in vwindows)}
    # GAP 4 layout: on a bignum card WITH a parsed scale, the step-chart
    # owns the bottom of the frame, so the phrase strip moves to the
    # card's empty top band instead of crossing the steps - and any
    # top-right beat drops to mid-right so the two never collide.
    phrase_y = 830
    if is_card and scene.get("card") == "bignum" and _parse_bands(scene.get("sub", "")):
        phrase_y = 108
    draw_beat_list = [dict(b, asset=resolved[b["asset"]])
                      if b.get("kind") == "pip" and b.get("asset") in resolved else b
                      for b in beats]
    if phrase_y == 108:
        draw_beat_list = [dict(b, pos="mr") if b.get("pos") == "tr" else b
                          for b in draw_beat_list]
    hud_im = hud5(script, scene, scene.get("check", 0))
    fdir = os.path.join(tmp, f"ff{ftag}"); os.makedirs(fdir, exist_ok=True)
    pp_cache = _strip_cache(phs, bounds, f"s{ftag}")
    glow_cache = [glow_overlay(k / FPS_A) for k in range(20)]
    prev_swap_img = None
    prev_swap_key = None
    n_items = len(scene.get("lines", scene.get("layers", []))) or 3
    for fi in range(int(total * FPS_A)):
        tt = fi / FPS_A
        j = max(0, int(np.searchsorted(bounds, tt, side="right") - 1))
        if is_card:
            reveal = 1 + int((j / max(1, len(phs))) * (n_items + 1))
            fr = card_image4(scene, reveal, tt=tt)
        else:
            sway = int(3 * math.sin(2 * math.pi * tt / 3.2))
            fr = Image.new("RGB", (W, H), DARK)
            # v5: the main picture swaps when a swap beat is reached.
            # v6.1 made the swap a HARD CUT on a two-video pixel read;
            # SUPERSEDED by the full-catalog frame pass (VERDICT SS1):
            # composition changes are blur-slides. Within a segment one
            # smeared mid-frame bridges the two pictures; the full
            # multi-frame slide happens between segments, at assembly.
            cur = current_swap(beats, j, scene["asset"])
            if vplate and any(s_ <= j and (e_ is None or j < e_)
                               for s_, e_, _p in vwindows):
                cur = vplate
            img_now = swap_cache.get(cur, base_art)
            if prev_swap_img is not None and cur != prev_swap_key:
                img_now = _trans_frame(prev_swap_img, img_now, 0.5, slide=70)
            fr.paste(img_now, (sway, 0))
            prev_swap_img = swap_cache.get(cur, base_art)
            prev_swap_key = cur
            g = glow_cache[fi % 20]; fr.paste(g, (0, 0), g)
        # NO scene fade-in (v6.3, measured): v6.1 put a 0.4s fade-in
        # from black here from the old two-video read; the full-
        # catalog strips (VERDICT S1) show NO from-black scene fade in
        # the model - the incoming composition sharpens inside the
        # ~4-frame blur-slide. A 0.15s fade tail was tried and
        # measured on the ep 7 proof: it stretched red-wipe events to
        # a 10-frame MAD span vs the model's 4-5. Removed - the
        # assembly transition IS the arrival, exactly like the model.
        draw_beats(fr, draw_beat_list, j, scene_idx=idx if scene_idx is None else scene_idx,
                   tt=tt, bounds=bounds)
        if not is_card and (idx if scene_idx is None else scene_idx) == 0:
            # v6.3: the opening test carries the model's counting dial
            # (VERDICT SS7.3). Elapsed runs continuously across a
            # scene-0 split via _timer_from (set by _scene0_parts).
            _draw_test_timer(fr, tt + scene.get("_timer_from", 0.0))
        if j in focus:
            _part, _px, _py = focus[j]
            _draw_focus(fr, _part, _px + (0 if is_card else sway), _py, tt, age=tt - bounds[j])
        if tt >= scene.get("lead_pause", 0.0):
            pp = pp_cache[j]
            if pp is not None:
                fr.paste(pp, (0, phrase_y), pp)
        # v6.3.2: the chapter banner shows only at a section turn -
        # the first ~2.5s of the section's first scene - then the
        # frame is picture + phrase only. (The old per-scene progress
        # line that sat under the banner is gone with the rest of the
        # pinned furniture.)
        if scene.get("_section_start") and tt < 2.5:
            fr.paste(hud_im, (0, 0), hud_im)
        fr.save(os.path.join(fdir, f"f{fi:04d}.png"))
    seg = os.path.join(tmp, f"seg{ftag}.mp4")
    run(["ffmpeg", "-y", "-framerate", str(FPS_A), "-i", os.path.join(fdir, "f%04d.png"),
         "-i", aud, "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-c:a", "aac",
         "-shortest", seg])
    print(f"scene {idx} ({scene['type']}) {total:.1f}s {len(phs)} phrases")
    return seg, scene.get("music", "calm"), total

def anim_frames(script, scene, tmp, idx, tag=None):
    ftag = idx if tag is None else tag
    phs = scene.get("_phrases") or phrases5(scene["narration"])
    aud, bounds, total = scene_audio(phs, tmp, f"a{ftag}", scene.get("lead_pause", 0.0))
    angle_sets = scene.get("angles") or [scene["poses"]]
    # HARD RULE: cycle poses obey the cross-episode ban too -- drop the
    # poses the last episodes showed when the set keeps at least 2 fresh
    # ones (a cycle needs motion; a fully-recent set stays whole).
    angle_sets = [[a for a in s if a not in _RECENT] if len([a for a in s if a not in _RECENT]) >= 2 else s
                  for s in angle_sets]
    for s in angle_sets:
        for a in s:
            _USED[a] += 1  # record cycle poses as used, like every picture
    sets = [[fit_cover(Image.open(os.path.join(ROOT, "assets", a)).convert("RGB"), W, H) for a in s]
            for s in angle_sets]
    seqs = []
    for s in sets:
        idxs = list(range(len(s)))
        seqs.append(idxs + idxs[-2:0:-1] if len(s) > 2 else idxs + idxs[::-1])
    cycle = scene.get("cycle", 2.4); every = scene.get("angle_every", 3)
    hud_im = hud5(script, scene, scene.get("check", 0))
    pp_cache = _strip_cache(phs, bounds, f"a{ftag}")
    fdir = os.path.join(tmp, f"af{ftag}"); os.makedirs(fdir, exist_ok=True)
    prev_pose = None
    prev_pkey = None
    for fi in range(int(total * FPS_A)):
        tt = fi / FPS_A
        j = max(0, int(np.searchsorted(bounds, tt, side="right") - 1))
        si = (j // every) % len(sets)
        s = sets[si]; sq = seqs[si]
        step_i = int(tt / (cycle / len(sq))) % len(sq)
        pose = s[sq[step_i]]
        fr = pose.copy()
        if prev_pose is not None and (si, sq[step_i]) != prev_pkey:
            # v6.3 POSE CROSSFADE (VERDICT SS1): a pose change inside a
            # demo dissolves through a dark ghost of the old pose
            # (~3 frames in the model; at our 8fps generation one
            # blended frame is the equivalent) instead of hard-swapping.
            fr = Image.blend(prev_pose.point(lambda v: int(v * 0.45)), pose, 0.55)
        prev_pose, prev_pkey = pose, (si, sq[step_i])
        draw_beats(fr, scene.get("beats", []), j, tt=tt, bounds=bounds)
        if tt >= scene.get("lead_pause", 0.0):
            pp = pp_cache[j]
            if pp is not None:
                fr.paste(pp, (0, 830), pp)
        # v6.3.2: chapter banner only at a section turn (~2.5s).
        if scene.get("_section_start") and tt < 2.5:
            fr.paste(hud_im, (0, 0), hud_im)
        fr.save(os.path.join(fdir, f"f{fi:04d}.png"))
    seg = os.path.join(tmp, f"seg{ftag}.mp4")
    run(["ffmpeg", "-y", "-framerate", str(FPS_A), "-i", os.path.join(fdir, "f%04d.png"),
         "-i", aud, "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-c:a", "aac",
         "-shortest", seg])
    print(f"scene {idx} (anim) {total:.1f}s angles={len(sets)}")
    return seg, scene.get("music", "drive"), total

# v6.3.1 MUSIC BED NORMALIZATION (defect found by ear on the ep 7
# proof, then measured): the mix below applies a FIXED volume=0.16 to
# whichever track the rotation picks, but the banked masters are NOT
# equally loud - ffmpeg volumedetect mean_volume: bed_calm -11.7 dB
# vs calm_clean-soul -27.2 dB, dark_stay-the-course -22.2 vs bed_dark
# -17.7. Fixed gain x unequal masters = the bed level wandered by
# episode: ep 5 (slot 0) stem measured -30.6 dB mean while ep 7
# (slot 2) came out -39.0 dB, ~8 dB too quiet. Fix: measure each
# selected track's mean level once and gain it to a common target
# BEFORE the 0.16 mix gain, so every slot lands on the same bed.
# TARGET (set by Habl 2026-11-29, replacing the old ep-5 balance):
# the bed should ride near the reference channel's - voice-to-bed
# gap ~3 dB and a -14.2 LUFS master (AUDIO_MIX_CHECK: theirs gap
# 1.3-2.7 dB, master -14.1...-14.4 LUFS; ours was gap 5.9 dB,
# master -16.0). Calibrated on ep 5's own stems (voice -23.6 LUFS):
# per-track target -11.8 dB mean -> stem -27.7 dB mean / -26.1 LUFS
# (gap 2.6 dB), and MASTER_MAKEUP_DB 9 dB -> master -14.23 LUFS,
# both measured through the real mastering chain.
#
# v6.5 (2026-11-29, Habl's ear overruled the meters): the v6.4 mix
# measured on-target (ep 7 stem gap 3.64 dB, master -14.11 LUFS)
# but he still heard the bed as too quiet - it sat at the quiet end
# of the reference range and, unlike theirs (LRA ~3.4, never dips),
# our bed breathed and fell away in pauses and quiet sections (the
# calm slot's track opening sits ~3.6 dB under the dark section).
# Two moves: (1) per-track target raised +2.0 dB so the stem gap
# lands at ~1.5 dB, the present end of the reference range;
# (2) a gentle bus compressor on the assembled bed (BED_BUS_FILTER)
# lifts the floor - quiet sections rise ~1 dB MORE than loud ones
# and the bed's LRA shrinks. Calibrated on the ep 7 preview stems:
# stem -28.42 -> -24.30 LUFS (gap 5.67 -> 1.55 dB vs the preview's
# voice stems), bed LRA 5.0 -> 3.9 LU, bed level during narration
# pauses +3.96 dB, calm section +4.87 dB vs dark's +3.92. The hotter
# bed pushes the master up (+1.6 LUFS on this preview - a third of
# it is bed-only pause), so MASTER_MAKEUP_DB is trimmed 9 -> 6.9 to
# hold the -14.2 LUFS master; the voice chain itself is untouched.
#
# v6.7 (2026-11-29, pool rebuild + recalibration): pools rebuilt
# around the originals' pulse (see MUSIC_POOLS note); ep 7's new
# slot 2 (Sovereign / Got Funk / Oppressive Gloom) ran the bed HOT -
# stem -22.60 LUFS vs voice -23.55 (gap -0.95 dB, bed over voice).
# Recalibrated on the full-episode stems: BED_NORM_TARGET_DB
# -9.8 -> -13.7 gives bed stem -25.34 LUFS / mean -27.4 dB (gap
# 1.79 dB, inside the 1.2-2.0 target), and MASTER_MAKEUP_DB
# 6.9 -> 7.9 restores the master: measured mix -14.09 LUFS,
# TP -1.32 dBTP at the 0.80 ceiling (kept). Voice chain untouched.
BED_NORM_TARGET_DB = -13.7
MASTER_MAKEUP_DB = 7.9
BED_BUS_FILTER = ("acompressor=threshold=0.07:ratio=4:attack=50:"
                  "release=500:makeup=1.4,alimiter=limit=0.89:level=false")
_BED_RMS_CACHE = {}

def _track_mean_db(path):
    """ffmpeg volumedetect mean_volume (dB) of a music file's first
    120 seconds, cached. Sections always start at the track's head
    (atrim=0:... on a looped input), so the opening is what episodes
    actually play - and it is not always representative of the whole
    track: calm_clean-soul measures -27.2 dB whole-track but -31.4 dB
    over its first minute. Returns None on any failure (caller then
    skips normalization and the track keeps the old fixed-gain
    behaviour)."""
    if path in _BED_RMS_CACHE:
        return _BED_RMS_CACHE[path]
    val = None
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-t", "120", "-i", path,
                            "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=600)
        m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr or "")
        if m:
            val = float(m.group(1))
    except Exception:
        val = None
    _BED_RMS_CACHE[path] = val
    return val

def music_track(plan, total, tmp, ep_id=0):
    """plan: list of (kind, seconds). Build a ducked bed: consecutive same-kind
    sections merged, each trimmed + faded, joined with the concat filter.
    Each mood resolves to MUSIC_POOLS[kind][int(ep_id) % 5] (rotation by
    episode id); the resolved titles land in LAST_MUSIC for attribution."""
    try:
        slot = int(ep_id) % 5
    except (TypeError, ValueError):
        slot = 0
    files = {kind: pool[slot % len(pool)] for kind, pool in MUSIC_POOLS.items()}
    LAST_MUSIC[:] = []
    for kind, _secs in plan:
        title = MUSIC_TITLES.get(files[kind])
        if title and title not in LAST_MUSIC:
            LAST_MUSIC.append(title)
    merged = []
    for kind, secs in plan:
        if merged and merged[-1][0] == kind:
            merged[-1][1] += secs
        else:
            merged.append([kind, float(secs)])
    inputs, filters = [], []
    for i, (kind, secs) in enumerate(merged):
        path = os.path.join(ROOT, "assets", "music", files[kind])
        inputs += ["-stream_loop", "-1", "-i", path]
        # v6.3.1: per-track loudness normalization BEFORE the fixed
        # 0.16 mix gain (see BED_NORM_TARGET_DB note above). Gain is
        # clamped to +/-24 dB; on measurement failure the track keeps
        # the old un-normalized level rather than failing the render.
        norm = ""
        mean_db = _track_mean_db(path)
        if mean_db is not None:
            g = max(-24.0, min(24.0, BED_NORM_TARGET_DB - mean_db))
            norm = f"volume={g:.2f}dB,"
            print(f"music norm: {files[kind]} mean {mean_db:.1f} dB -> gain {g:+.1f} dB")
        filters.append(f"[{i}:a]atrim=0:{secs:.1f},asetpts=PTS-STARTPTS,{norm}volume=0.16,"
                       f"afade=t=in:st=0:d=0.8,afade=t=out:st={max(0.0, secs - 0.8):.1f}:d=0.8[a{i}]")
    chain = "".join(f"[a{i}]" for i in range(len(merged)))
    # v6.5: bed bus - gentle compression + makeup on the ASSEMBLED
    # stem lifts the floor (quiet sections / track openings) toward
    # the loud sections before the limiter caps the peaks.
    fc = ";".join(filters) + f";{chain}concat=n={len(merged)}:v=0:a=1[raw];[raw]{BED_BUS_FILTER}[out]"
    out = os.path.join(tmp, "music.wav")
    run(["ffmpeg", "-y"] + inputs + ["-filter_complex", fc, "-map", "[out]",
         "-t", f"{total:.1f}", "-c:a", "pcm_s16le", out])
    return out

def roadmap_image(script, current, final=False):
    """Gap 2 roadmap, restyled v6 as the model's road signs: three
    signs on posts over a road strip - FIRST / THEN / the last stop,
    which stays a dim "?" until the final appearance reveals it.
    Passed signs earn a check under the post."""
    items = script.get("checklist", [])
    n = len(items)
    im = Image.new("RGB", (W, H), DARK); d = ImageDraw.Draw(im)
    t = "TODAY'S MAP"
    d.text(((W - d.textlength(t, font=F(66))) / 2, 92), t, font=F(66), fill=WHITE)
    t2 = "FINISH EVERY STOP. EARN YOUR NEW NUMBER."
    d.text(((W - d.textlength(t2, font=F(30))) / 2, 182), t2, font=F(30), fill=GOLD)
    d.rectangle([0, 800, W, 900], fill=(24, 24, 28))
    for x in range(40, W - 120, 180):
        d.rectangle([x, 844, x + 100, 856], fill=(200, 200, 200))
    # v6.3 PROGRESSIVE REVEAL (VERDICT Gap 2): a stop is revealed once
    # its section has arrived; the LAST stop reveals only on the final
    # map. Unrevealed signs are dashed-outline cards carrying a big
    # '?' and a padlock - the model's exact treatment ('?' + padlock
    # + dashed boxes), never blur. (v6 showed every name from the
    # first map, dimmed; only the last sign carried the '?'.)
    stops = [0, 1, max(0, n - 1)]
    signs = [
        (items[0] if n > 0 else "", "FIRST", RED),
        (items[1] if n > 1 else "", "THEN", (255, 140, 0)),
        (items[-1] if n > 0 else "", "LAST", CYAN),
    ]
    sw_, sh_, gap_ = 500, 210, 110
    total_w = 3 * sw_ + 2 * gap_
    x0 = (W - total_w) // 2
    sy = 400
    for k, (name, tag, col) in enumerate(signs):
        x = x0 + k * (sw_ + gap_)
        d.rectangle([x + sw_ // 2 - 9, sy + sh_, x + sw_ // 2 + 9, 806], fill=(110, 110, 116))
        revealed = final or (k < 2 and stops[k] <= current)
        if revealed:
            d.rounded_rectangle([x, sy, x + sw_, sy + sh_], 18, fill=(14, 14, 16),
                                outline=col, width=5)
        else:
            d.rounded_rectangle([x, sy, x + sw_, sy + sh_], 18, fill=(14, 14, 16))
            _dashed_rr(d, [x, sy, x + sw_, sy + sh_], 18, (110, 110, 118))
        tw = d.textlength(tag, font=F(30))
        d.text((x + (sw_ - tw) / 2, sy - 52), tag, font=F(30), fill=col if revealed else GREY)
        if not revealed:
            q = "?"
            d.text((x + (sw_ - d.textlength(q, font=F(104))) / 2, sy + 16), q,
                   font=F(104), fill=(120, 120, 128))
            lx = x + sw_ // 2
            d.arc([lx - 20, sy + 146, lx + 20, sy + 178], 180, 360, fill=GOLD, width=6)
            d.rounded_rectangle([lx - 30, sy + 160, lx + 30, sy + 196], 7, fill=GOLD)
        else:
            size = fit_size(name, 54, sw_ - 48)
            words = name.split(); lines, ln = [], ""
            for w_ in words:
                cand = (ln + " " + w_).strip()
                if d.textlength(cand, font=F(size)) <= sw_ - 48 or not ln:
                    ln = cand
                else:
                    lines.append(ln); ln = w_
            if ln: lines.append(ln)
            ly = sy + (sh_ - len(lines[:2]) * (size + 10)) // 2
            for L in lines[:2]:
                d.text((x + (sw_ - d.textlength(L, font=F(size))) / 2, ly), L,
                       font=F(size), fill=WHITE)
                ly += size + 10
        if k < 2:
            ch = ">>>"
            d.text((x + sw_ + (gap_ - d.textlength(ch, font=F(44))) / 2, sy + sh_ // 2 - 26),
                   ch, font=F(44), fill=GREY)
        if revealed and (final or stops[k] < current):
            d.ellipse([x + sw_ // 2 - 26, sy + sh_ + 118, x + sw_ // 2 + 26, sy + sh_ + 170], fill=CYAN)
            ck = "✓"
            d.text((x + sw_ // 2 - d.textlength(ck, font=F(36)) / 2, sy + sh_ + 124),
                   ck, font=F(36), fill=(0, 0, 0))
    if final:
        t4 = "MAP COMPLETE"
        d.text(((W - d.textlength(t4, font=F(54))) / 2, 936), t4, font=F(54), fill=GOLD)
    # v6.3.2: no global hud over the roadmap card - its own signs,
    # title and checks are the furniture here.
    return im

def roadmap_segment(script, current, line, tmp, tag, final=False):
    ip = os.path.join(tmp, f"rmap{tag}.png")
    roadmap_image(script, current, final).save(ip)
    wav = tts(line, os.path.join(tmp, f"rmap{tag}"))
    d = dur(wav) + 0.6
    seg = os.path.join(tmp, f"rmap{tag}.mp4")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", ip, "-i", wav,
         "-t", f"{d:.2f}", "-vf", "format=yuv420p", "-c:v", "libx264", "-c:a", "aac", seg])
    print(f"roadmap {tag}: current={current} final={final} {d:.1f}s")
    return seg, d

def _band_range(b):
    lo, hi, _label = b
    if hi is None:
        return f"OVER {lo:g}"
    if lo == 0:
        return f"UNDER {hi:g}"
    return f"{lo:g}-{hi:g}"

def _route_rows(script, bands):
    """Personal routing from the viewer's own number (GAP 7): each
    scoring band of the episode's number card maps to a starting point.
    The lowest band walks the whole map, the top band maintains and
    retests, a middle band goes straight to the work section."""
    checks = script.get("checklist", [])
    work = "GO STRAIGHT TO THE WORK"
    for sc in script.get("scenes", []):
        if sc.get("type") == "timer":
            ci = sc.get("check", 0)
            if 0 <= ci < len(checks):
                work = f"GO STRAIGHT TO {checks[ci].upper()}"
            break
    rows = []
    n = len(bands)
    for i, b in enumerate(bands):
        if i == 0:
            r = "START AT STOP 1 - THE FULL MAP"
        elif i == n - 1:
            r = "MAINTAIN - RETEST IN 7 DAYS"
        else:
            r = work
        rows.append((_band_range(b), b[2].upper(), r,
                     [(200, 60, 60), GOLD, CYAN][min(i, 2)]))
    return rows

def _draw_subscribe(d, sub, cursor=None):
    """GAP 4 drawn device (VERDICT): a drawn SUBSCRIBE pill - the
    model's placement is the locked-results card itself (their video
    10 draws the button into that card and a cursor clicks it). States:
    ask (red), press (darker, shrunk), done (grey SUBSCRIBED)."""
    pw_, ph_ = 420, 88
    px0, py0 = (W - pw_) // 2, 884
    if sub == "done":
        fillc, txt = (74, 74, 78), "SUBSCRIBED ✓"
    elif sub == "press":
        fillc, txt = (168, 22, 18), "SUBSCRIBE"
        px0 += 7; py0 += 5; pw_ -= 14; ph_ -= 10
    else:
        fillc, txt = (226, 30, 24), "SUBSCRIBE"
    d.rounded_rectangle([px0, py0, px0 + pw_, py0 + ph_], ph_ // 2, fill=fillc)
    fnt = F(42)
    tw = d.textlength(txt, font=fnt)
    d.text((px0 + (pw_ - tw) / 2, py0 + (ph_ - 54) / 2 + 3), txt, font=fnt, fill=WHITE)
    if cursor:
        cxp, cyp = cursor
        pts = [(0, 0), (0, 52), (14, 38), (22, 58), (30, 54), (22, 34), (39, 34)]
        d.polygon([(cxp + a, cyp + b) for a, b in pts], fill=WHITE, outline=(0, 0, 0))

def tease_image(script, bands, check, sub=None, cursor=None):
    """GAP 7 locked tease: the viewer's full breakdown, shown blurred
    under a padlock right after the number - the payoff is promised,
    withheld, and paid by the route card at the end."""
    from PIL import ImageFilter
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    t = "YOUR FULL BREAKDOWN"
    d.text(((W - d.textlength(t, font=F(64))) / 2, 140), t, font=F(64), fill=GOLD)
    rows = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rows)
    y = 300
    for rng, lab, _r, col in _route_rows(script, bands):
        rd.rounded_rectangle([300, y, W - 300, y + 118], 16,
                             fill=(26, 26, 32, 255), outline=col + (255,), width=3)
        rd.text((340, y + 20), rng, font=F(46), fill=col + (255,))
        rd.text((340, y + 72), lab, font=F(32), fill=(230, 230, 230, 255))
        y += 148
    rows = rows.filter(ImageFilter.GaussianBlur(9))
    im.paste(rows, (0, 0), rows)
    d = ImageDraw.Draw(im)
    cx, cy = W // 2, 300 + (y - 300) // 2 - 20
    d.arc([cx - 48, cy - 100, cx + 48, cy + 6], 180, 360, fill=GOLD, width=13)
    d.rounded_rectangle([cx - 74, cy - 12, cx + 74, cy + 88], 14, fill=GOLD)
    d.ellipse([cx - 13, cy + 18, cx + 13, cy + 44], fill=(10, 10, 12))
    d.rectangle([cx - 6, cy + 34, cx + 6, cy + 62], fill=(10, 10, 12))
    t = "LOCKED - YOUR ROUTE UNLOCKS AT THE END"
    d.text(((W - d.textlength(t, font=F(36))) / 2, y + 56), t, font=F(36), fill=GOLD)
    # v6.3 (VERDICT Gap 2): each locked row also carries the model's
    # crisp '?' - the reveal grammar is '?' + padlock + dashed. The
    # blur stays on these rows only because they ARE the withheld
    # breakdown itself; the '?' rides sharp on top of it.
    for i in range(len(bands)):
        ry = 300 + i * 148
        d.text((W - 300 - 92, ry + 22), "?", font=F(68), fill=GOLD)
    if sub:
        _draw_subscribe(d, sub, cursor)
    # v6.3.2: no global hud over the tease card (its own title, locked
    # rows and subscribe device are the furniture here).
    return im

def tease_segment(script, bands, check, tmp):
    line = ("That number is only the headline. Your full breakdown stays "
            "locked until the end. Finish the map, and I will show you "
            "exactly what your number means - and your first move.")
    wav = tts(line, os.path.join(tmp, "tease"))
    dd = dur(wav) + 0.6
    # v6.3: frame-generated (was a static loop) so the drawn SUBSCRIBE
    # pill can be clicked by the drawn cursor mid-segment: the pill
    # appears at 45% of the line, the cursor glides in and presses it
    # (~70%), and it flips to grey SUBSCRIBED for the rest.
    base = tease_image(script, bands, check)
    fdir = os.path.join(tmp, "teasef"); os.makedirs(fdir, exist_ok=True)
    start = (int(W * 0.80), int(H * 0.99))
    target = (W // 2 + 34, 918)
    for fi in range(int(dd * FPS_A)):
        tt = fi / FPS_A
        u = tt / dd
        fr = base.copy()
        if u >= 0.45:
            if u < 0.68:
                sub = "ask"
                e = (u - 0.45) / 0.23
                e = 1 - (1 - e) ** 3
                cur = (int(start[0] + (target[0] - start[0]) * e),
                       int(start[1] + (target[1] - start[1]) * e))
            elif u < 0.76:
                sub, cur = "press", target
            else:
                sub = "done"
                cur = (target[0] + 110, target[1] + 84) if u < 0.88 else None
            _draw_subscribe(ImageDraw.Draw(fr), sub, cur)
        fr.save(os.path.join(fdir, f"f{fi:04d}.png"))
    seg = os.path.join(tmp, "tease.mp4")
    run(["ffmpeg", "-y", "-framerate", str(FPS_A), "-i", os.path.join(fdir, "f%04d.png"),
         "-i", wav, "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-c:a", "aac",
         "-af", f"apad=pad_dur={dd:.2f}", "-t", f"{dd:.2f}", seg])
    print(f"tease segment: {dd:.1f}s")
    return seg, dd

def _dimc(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)

def route_image(script, bands, check, section, active=None, done=frozenset(),
                glow=1.0, lit_all=True):
    """GAP 7 personal routing, restyled v6 to the model's YOUR RESULT
    card: one row per band of the viewer's number, a coloured border
    down the row's left edge, and the row's own mini step-ladder with
    its step lit - the viewer finds their row and their step at once.
    v6.2: rows carry a narration state - the row the voice is naming
    right now glows (active), rows already named stay lit but calmer
    (done), rows not yet named sit dim. With lit_all=True (the legacy
    static call) every row renders in the calm lit style."""
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    t = "YOUR RESULT"
    d.text(((W - d.textlength(t, font=F(64))) / 2, 130), t, font=F(64), fill=GOLD)
    items = script.get("checklist", [])
    n = max(1, len(items))
    y = 280
    for i, (rng, lab, route, col) in enumerate(_route_rows(script, bands)):
        if active is not None and i == active:
            state = "active"
        elif i in done or (active is None and lit_all):
            state = "done"
        else:
            state = "up"
        if state == "active":
            # the glow: a halo ring in the row's own colour, brightening
            # in over ~0.25s (glow 0..1), then the row itself, border
            # thick in the row colour.
            halo = _dimc(col, 0.25 + 0.75 * glow)
            d.rounded_rectangle([212, y - 8, W - 212, y + 158], 22, outline=halo, width=4)
            bord = tuple(int((70 + (c - 70) * glow)) for c in col)
            d.rounded_rectangle([220, y, W - 220, y + 150], 16,
                                fill=(28, 28, 35), outline=bord, width=5)
            bar_c, rng_c, lab_c, rte_c = col, col, WHITE, WHITE
        elif state == "done":
            d.rounded_rectangle([220, y, W - 220, y + 150], 16,
                                fill=(22, 22, 27), outline=_dimc(col, 0.75), width=2)
            bar_c, rng_c, lab_c, rte_c = col, col, GREY, WHITE
        else:
            d.rounded_rectangle([220, y, W - 220, y + 150], 16,
                                fill=(15, 15, 18), outline=(46, 46, 52), width=2)
            bar_c, rng_c, lab_c, rte_c = _dimc(col, 0.35), _dimc(col, 0.5), (95, 95, 95), (115, 115, 115)
            # v6.3 (VERDICT Gap 2): a row the voice has not reached yet
            # reads as locked - a dim '?' sits just left of its ladder.
            d.text((W - 272 - (n * 26 + (n - 1) * 9) - 84, y + 44), "?",
                   font=F(56), fill=(92, 92, 100))
        d.rectangle([220, y + 10, 234, y + 140], fill=bar_c)
        d.text((272, y + 16), rng, font=F(46), fill=rng_c)
        d.text((272, y + 76), lab, font=F(30), fill=lab_c)
        d.text((272, y + 110), route, font=F(28), fill=rte_c)
        # the row's mini ladder: n ascending bars, this row's step lit
        bw_, bgap, base = 26, 9, y + 122
        lx = W - 272 - (n * bw_ + (n - 1) * bgap)
        lit = min(i, n - 1)
        for k in range(n):
            bh = 14 + int(26 * (k + 1) / n)
            x = lx + k * (bw_ + bgap)
            if state == "up":
                d.rounded_rectangle([x, base - bh, x + bw_, base], 4,
                                    outline=(70, 70, 76), width=2)
            elif k < lit:
                d.rounded_rectangle([x, base - bh, x + bw_, base], 4,
                                    fill=tuple(c // 2 for c in col))
            elif k == lit:
                d.rounded_rectangle([x, base - bh, x + bw_, base], 4, fill=col)
            else:
                d.rounded_rectangle([x, base - bh, x + bw_, base], 4,
                                    outline=GOLD if k == n - 1 else GREY, width=2)
        y += 176
    t = "EVERY ROUTE ENDS AT THE RETEST"
    d.text(((W - d.textlength(t, font=F(30))) / 2, y + 30), t, font=F(30), fill=GREY)
    # v6.3.2: no global hud over the route card (its own rows and
    # mini-ladders are the furniture here).
    return im

def route_segment(script, bands, check, section, tmp):
    """v6.2: the route card is an ANIMATED segment, like the model's
    result chapter - the narration is synthesised per band (intro +
    one sentence per row), and each row lights as the voice names it:
    rows start dim, the named row's border glows in over ~0.25s, rows
    already named stay lit but calmer."""
    rows = _route_rows(script, bands)
    units = ["Here is your route."] + \
            [f"{rng.lower()}: {route.lower()}." for rng, _l, route, _c in rows]
    aud, bounds, total = scene_audio(units, tmp, "route")
    tail = 0.6
    fdir = os.path.join(tmp, "routef"); os.makedirs(fdir, exist_ok=True)
    for fi in range(int((total + tail) * FPS_A)):
        tt = fi / FPS_A
        j = max(0, int(np.searchsorted(bounds, tt, side="right") - 1))
        active = j - 1 if j >= 1 else None
        done = frozenset(range(active)) if active else frozenset()
        glow = min(1.0, (tt - bounds[j]) / 0.25) if active is not None else 1.0
        fr = route_image(script, bands, check, section,
                         active=active, done=done, glow=glow, lit_all=False)
        fr.save(os.path.join(fdir, f"f{fi:04d}.png"))
    seg = os.path.join(tmp, "route.mp4")
    run(["ffmpeg", "-y", "-framerate", str(FPS_A), "-i", os.path.join(fdir, "f%04d.png"),
         "-i", aud, "-af", f"apad=pad_dur={tail}", "-vf", "fps=30,format=yuv420p",
         "-c:v", "libx264", "-c:a", "aac", "-t", f"{total + tail:.2f}", seg])
    print(f"route segment: {total + tail:.1f}s rows light at "
          f"{[round(bounds[k + 1], 1) for k in range(len(rows))]}")
    return seg, total + tail

def end_segment(script, tmp):
    """GAP 8 end card: push the NEXT episode by name (read from the
    next bank script) instead of ending on a comment prompt. Returns
    (seg, dur) or None when there is no next episode."""
    try:
        nid = int(script.get("id", 0)) + 1
    except (TypeError, ValueError):
        return None
    nxt = os.path.join(ROOT, "bank", f"{nid:03d}.json")
    if not os.path.exists(nxt):
        return None
    try:
        title = json.load(open(nxt)).get("title", "")
    except Exception:
        return None
    if not title:
        return None
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    t = "NEXT ON THE STRENGTH TEST"
    d.text(((W - d.textlength(t, font=F(34))) / 2, 268), t, font=F(34), fill=GOLD)
    words, lines, cur = title.split(), [], ""
    for w_ in words:
        cand = (cur + " " + w_).strip()
        if d.textlength(cand, font=F(58)) <= W - 360 or not cur:
            cur = cand
        else:
            lines.append(cur); cur = w_
    if cur:
        lines.append(cur)
    y = 360
    for ln in lines[:3]:
        d.text(((W - d.textlength(ln, font=F(58))) / 2, y), ln, font=F(58), fill=WHITE)
        y += 76
    ay = y + 44
    d.polygon([(W // 2 - 95, ay), (W // 2 + 35, ay), (W // 2 + 35, ay - 24),
               (W // 2 + 115, ay + 24), (W // 2 + 35, ay + 72), (W // 2 + 35, ay + 48),
               (W // 2 - 95, ay + 48)], fill=CYAN)
    t = "YOUR NEXT NUMBER IS WAITING"
    d.text(((W - d.textlength(t, font=F(30))) / 2, H - 190), t, font=F(30), fill=GREY)
    # v6.3.2: no global hud over the end card - its own "NEXT ON THE
    # STRENGTH TEST" heading is the brand's home, as decided.
    ip = os.path.join(tmp, "end.png")
    im.save(ip)
    spoken = re.sub(r"\([^)]*\)", "", title).strip()
    wav = tts(f"Next test: {spoken}.", os.path.join(tmp, "end"))
    dd = dur(wav) + 1.2
    seg = os.path.join(tmp, "end.mp4")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", ip, "-i", wav,
         "-t", f"{dd:.2f}", "-vf", "format=yuv420p", "-c:v", "libx264", "-c:a", "aac", seg])
    print(f"end card: next ep {nid} '{title[:50]}' {dd:.1f}s")
    return seg, dd

def title_image(script):
    """v6 opening card (the model's 0:00 frame): the test's name in
    giant white type behind the hero pose - one beat of pure packaging
    before anything is said. No HUD, no other text."""
    word, hero = "", None
    for sc in script.get("scenes", []):
        if sc.get("type") == "timer" and sc.get("exercise"):
            word = sc["exercise"].upper()
            hero = hero or sc.get("asset")
    sc0 = script["scenes"][0] if script.get("scenes") else {}
    hero = hero or sc0.get("asset") or (sc0.get("poses") or [None])[0]
    if hero and hero in _RECENT:
        # HARD RULE: the title hero obeys the cross-episode ban too
        # (ep 8's authored hero aired in ep 3) - a fresh still of the
        # same family, else any fresh still, takes its place.
        man = _manifest()
        fam = man.get(hero, {}).get("family")
        pool = [f for f, im in man.items()
                if im.get("family") == fam and im.get("role") == "still"
                and f not in _RECENT] or \
               [f for f, im in man.items()
                if im.get("role") == "still" and f not in _RECENT]
        if pool:
            print(f"title hero obey-recent: {hero} -> {pool[0]}")
            hero = pool[0]
    if not word:
        word = (script.get("checklist") or ["THE TEST"])[0]
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    size = fit_size(word, 300, W - 120)
    d.text(((W - d.textlength(word, font=F(size))) / 2, (H - size) // 2 - 30),
           word, font=F(size), fill=WHITE)
    if hero:
        try:
            pic = Image.open(os.path.join(ROOT, "assets", hero)).convert("RGB")
            nh = int(H * 0.92)
            pic = pic.resize((int(pic.width * nh / pic.height), nh), Image.BICUBIC)
            # The art is bright line-work on pure black: key the black
            # out so the giant word stays visible AROUND and BEHIND the
            # figure, the way the model's title card layers it.
            alpha = pic.convert("L").point(lambda v: 0 if v < 14 else min(255, int((v - 14) * 1.6)))
            im.paste(pic, ((W - pic.width) // 2, (H - pic.height) // 2), alpha)
        except Exception:
            pass
    return im, hero

def title_segment(script, tmp):
    ip = os.path.join(tmp, "title.png")
    im, hero = title_image(script)
    im.save(ip)
    wav = os.path.join(tmp, "title.wav")
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1.5", wav])
    seg = os.path.join(tmp, "title.mp4")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", ip, "-i", wav,
         "-t", "1.5", "-vf", "format=yuv420p", "-c:v", "libx264", "-c:a", "aac", seg])
    print("title card: 1.5s")
    return seg, 1.5, hero

def safety_image(script):
    """v6 closing card (the model's last frame): warning triangle,
    SAFETY NOTE pill, the not-licensed lines, ANY PAIN? in orange,
    and the episode's pose in a gold-ringed circle, bottom-right."""
    im = Image.new("RGB", (W, H), DARK)
    d = ImageDraw.Draw(im)
    cx = W // 2
    d.polygon([(cx - 52, 172), (cx + 52, 172), (cx, 84)], outline=GOLD, width=7)
    d.text((cx - d.textlength("!", font=F(56)) / 2, 116), "!", font=F(56), fill=GOLD)
    pill = "SAFETY NOTE"
    pw = d.textlength(pill, font=F(34)) + 56
    d.rounded_rectangle([cx - pw / 2, 214, cx + pw / 2, 272], 29, outline=GOLD, width=3)
    d.text((cx - d.textlength(pill, font=F(34)) / 2, 226), pill, font=F(34), fill=WHITE)
    lines = [("WE'RE NOT LICENSED", 84, WHITE), ("PROFESSIONALS", 84, WHITE),
             ("TRAIN AT YOUR OWN RISK", 64, WHITE), ("ANY PAIN?", 84, (255, 110, 40)),
             ("STOP. SEE A LICENSED PHYSICIAN.", 36, GREY)]
    y = 336
    for txt, size, col in lines:
        d.text((cx - d.textlength(txt, font=F(size)) / 2, y), txt, font=F(size), fill=col)
        y += size + 34
    hero = None
    for sc in script.get("scenes", []):
        if sc.get("type") == "timer" and sc.get("asset"):
            hero = sc["asset"]; break
    if hero and hero in _RECENT:
        # Same ban as the title hero: the safety card's circled pose
        # must not repeat a recent episode's picture either.
        man = _manifest()
        fam = man.get(hero, {}).get("family")
        pool = [f for f, im in man.items()
                if im.get("family") == fam and im.get("role") == "still"
                and f not in _RECENT] or \
               [f for f, im in man.items()
                if im.get("role") == "still" and f not in _RECENT]
        if pool:
            print(f"safety hero obey-recent: {hero} -> {pool[0]}")
            hero = pool[0]
    if hero:
        try:
            pic = Image.open(os.path.join(ROOT, "assets", hero)).convert("RGB")
            pic = fit_cover(pic, 300, 300)
            mask = Image.new("L", (300, 300), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, 300, 300], fill=255)
            im.paste(pic, (W - 380, H - 380), mask)
            d.ellipse([W - 380, H - 380, W - 80, H - 80], outline=GOLD, width=6)
        except Exception:
            pass
    return im

def safety_segment(script, tmp):
    ip = os.path.join(tmp, "safety.png")
    safety_image(script).save(ip)
    line = ("Safety note. We are not licensed professionals. Train at "
            "your own risk. Any pain? Stop, and see a licensed physician.")
    wav = tts(line, os.path.join(tmp, "safety"))
    dd = dur(wav) + 0.6
    seg = os.path.join(tmp, "safety.mp4")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", ip, "-i", wav,
         "-t", f"{dd:.2f}", "-vf", "format=yuv420p", "-c:v", "libx264", "-c:a", "aac", seg])
    print(f"safety card: {dd:.1f}s")
    return seg, dd

def _scene0_parts(scene, tmp):
    """v6.2 (item 2): the intro roadmap must land by ~0:40 like the
    model's (theirs: 0:36), but it is inserted after scene 0 - and a
    long scene 0 pushes it late. When scene 0's narration would run
    past ~45s, split it at the sentence boundary nearest to (never
    after) 40s and return two half-scenes; the caller puts the intro
    roadmap between them. No mid-sentence cuts: the split follows the
    speech units scene_audio itself will use, and beats are remapped
    to the half they belong to. Short scene 0 returns unchanged."""
    if scene.get("type") == "timer" or not scene.get("narration"):
        return [scene]
    phs = phrases5(scene["narration"])
    units = _speech_units(phs)
    if len(units) < 2:
        return [scene]
    ends, t = [], scene.get("lead_pause", 0.0)
    for k, (utext, _idxs) in enumerate(units):
        t += dur(tts(utext, os.path.join(tmp, f"probe0_u{k}")))
        ends.append(t)
        t += 0.5  # scene_audio's inter-sentence gap
    total = ends[-1]
    if total <= 45:
        return [scene]
    k = 1  # units in part A: the last boundary at or before 40s
    for i, e in enumerate(ends):
        if e <= 40 and i < len(units) - 1:
            k = i + 1
    split_phrase = sum(len(idxs) for _t, idxs in units[:k])
    A, B = dict(scene), dict(scene)
    A["narration"] = " ".join(t for t, _ in units[:k])
    B["narration"] = " ".join(t for t, _ in units[k:])
    # Carry the ORIGINAL phrase list into each half: bank narration is
    # author-chunked (often "|" separated), so re-running phrases5 on a
    # half's joined text would re-chunk it differently and knock every
    # beat index out of alignment. narrated_frames/anim_frames honour
    # the "_phrases" override, so each half speaks and times exactly
    # the phrases the probe measured.
    A["_phrases"] = phs[:split_phrase]
    B["_phrases"] = phs[split_phrase:]
    def _remap(beats, part):
        out = []
        for b in beats:
            at = b.get("at", 0)
            if part == "A" and at < split_phrase:
                out.append(dict(b))
            elif part == "B" and at >= split_phrase:
                nb = dict(b); nb["at"] = at - split_phrase; out.append(nb)
        return out
    A["beats"] = _remap(scene.get("beats", []), "A")
    B["beats"] = _remap(scene.get("beats", []), "B")
    B.pop("lead_pause", None)
    # v6.3: the scene-0 counting dial must not restart at the split -
    # part B's elapsed continues from part A's measured end.
    A["_timer_from"] = 0.0
    B["_timer_from"] = ends[k - 1]
    print(f"scene 0 split: {total:.1f}s -> A {ends[k - 1]:.1f}s + "
          f"B {total - ends[k - 1] - 0.5:.1f}s (sentence {k}/{len(units)})")
    return [A, B]

def _timer_resolve(sc):
    """The follow-along timer obeys the cross-episode ban too (owner
    order, 2026-11-29): render2.timer_segment pastes the scene's
    authored asset directly, bypassing every ban path - ep 8's timer
    would have aired ren_plank_hold, ep 3's picture. Mirror of the
    title-hero rule: if the authored asset is in _RECENT, a fresh
    still of the same family (else any fresh still) takes its place.
    The FINAL asset is recorded in _USED either way, so LAST_USED -
    and therefore state.json's art record - finally sees the timer's
    picture (it was previously invisible to it)."""
    asset = sc.get("asset")
    if not asset:
        return asset
    if asset in _RECENT:
        man = _manifest()
        fam = man.get(asset, {}).get("family")
        pool = [f for f, im in man.items()
                if im.get("family") == fam and im.get("role") == "still"
                and f not in _RECENT] or \
               [f for f, im in man.items()
                if im.get("role") == "still" and f not in _RECENT]
        if pool:
            print(f"timer asset obey-recent: {asset} -> {pool[0]}")
            asset = pool[0]
    _USED[asset] += 1
    return asset

def _seg_cached(tmp, tag):
    p = os.path.join(tmp, f"seg{tag}.mp4")
    if os.path.exists(p) and os.path.getsize(p) > 10000:
        try:
            dur(p); return True
        except Exception:
            return False
    return False

def _render_scene(script, sc, tmp, idx, tag, scene_idx=None):
    """One scene segment, with the same cache rule the main loop has
    always used (a cached seg<tag>.mp4 that probes clean is reused).
    Returns (seg_path, music_kind, seconds)."""
    cached = os.path.join(tmp, f"seg{tag}.mp4")
    if os.path.exists(cached) and os.path.getsize(cached) > 10000:
        try:
            cd_ = dur(cached)
            print(f"scene {tag} cached")
            return cached, sc.get("music", "calm"), cd_
        except Exception:
            os.remove(cached)  # truncated by an interrupted run: re-render
    if sc["type"] == "timer":
        asset = _timer_resolve(sc)
        if asset and asset != sc.get("asset"):
            sc = dict(sc, asset=asset)  # copy: the script keeps its authored asset
        seg = timer_segment(script, sc, tmp, idx)
        return seg, "drive", dur(seg)
    if sc["type"] == "anim":
        return anim_frames(script, sc, tmp, idx, tag=tag)
    return narrated_frames(script, sc, tmp, idx, tag=tag, scene_idx=scene_idx)

def _concat_plain(segs, tmp, body):
    """The pre-v6.3 assembly: every segment normalised and concatenated
    with hard cuts. Kept as the fallback - production runs unattended,
    so a transition failure must never cost the episode."""
    inputs = []
    for s in segs: inputs += ["-i", s]
    parts = "".join(f"[{i}:v]fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}];"
                    f"[{i}:a]aresample=44100,asetpts=PTS-STARTPTS[a{i}];" for i in range(len(segs)))
    chain = "".join(f"[v{i}][a{i}]" for i in range(len(segs)))
    fc = parts + chain + f"concat=n={len(segs)}:v=1:a=1[v][a]"
    run(["ffmpeg", "-y"] + inputs + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-c:a", "aac", body])

def _video_dur(seg):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=duration", "-of", "csv=p=0", seg],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except (TypeError, ValueError):
        return dur(seg)

def _frame_at(seg, t, out_png):
    """One frame of a segment as a PIL image. A segment's container
    duration can exceed its VIDEO stream's (audio tails - the tease
    probes 10.99s container vs 10.87s video), so the seek target is
    clamped inside the video stream and stepped back until a frame
    actually lands: an unclamped seek past the last frame makes
    ffmpeg exit 0 having written nothing."""
    t = min(t, _video_dur(seg) - 0.1)
    for k in range(5):
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t - 0.3 * k):.3f}",
             "-i", seg, "-vframes", "1", out_png])
        if os.path.exists(out_png):
            return Image.open(out_png).convert("RGB")
    raise RuntimeError(f"no frame extractable from {seg}")

def _transition_clip(seg_a, seg_b, dur_a, typ, L, tdir, idx):
    """One boundary as its own little clip: N frames at 30fps of the
    boundary frame pair (blur-slide / red wipe / burst flash) over
    exactly L seconds of audio (tail of A + head of B, hard-joined at
    the midpoint - sentences never span segments, each has its own
    TTS, so the join lands where the old cut was)."""
    N = max(2, int(round(L * 30)))
    fa = _frame_at(seg_a, dur_a - L / 2 - 0.02, os.path.join(tdir, f"a{idx}.png"))
    fb = _frame_at(seg_b, L / 2, os.path.join(tdir, f"b{idx}.png"))
    fdir = os.path.join(tdir, f"tf{idx}"); os.makedirs(fdir, exist_ok=True)
    for k in range(N):
        u = (k + 0.5) / N
        if typ == "wipe":
            fr = _wipe_frame(fa, fb, u)
        elif typ == "flash":
            fr = Image.blend(fa, fb, u)
            _draw_burst(fr, W // 2, H // 2, math.sin(math.pi * u))
        else:
            fr = _trans_frame(fa, fb, u)
        fr.save(os.path.join(fdir, f"f{k:03d}.png"))
    tail = os.path.join(tdir, f"ta{idx}.wav"); head = os.path.join(tdir, f"tb{idx}.wav")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, dur_a - L / 2):.3f}",
         "-i", seg_a, "-t", f"{L / 2:.3f}", "-c:a", "pcm_s16le", tail])
    run(["ffmpeg", "-y", "-v", "error", "-i", seg_b, "-t", f"{L / 2:.3f}",
         "-c:a", "pcm_s16le", head])
    aud = os.path.join(tdir, f"tc{idx}.wav")
    run(["ffmpeg", "-y", "-v", "error", "-i", tail, "-i", head, "-filter_complex",
         f"[0:a][1:a]concat=n=2:v=0:a=1,apad,atrim=0:{L:.3f}[a]", "-map", "[a]", aud])
    out = os.path.join(tdir, f"trans{idx}.mp4")
    run(["ffmpeg", "-y", "-framerate", "30", "-i", os.path.join(fdir, "f%03d.png"),
         "-i", aud, "-t", f"{L:.3f}", "-vf", "format=yuv420p", "-c:v", "libx264",
         "-c:a", "aac", out])
    return out

def _assemble_body(segs, kinds, marks, tmp, out):
    """v6.3 assembly (VERDICT SS1): segment boundaries become the
    model's transitions instead of hard cuts. Blur-slide (4 frames at
    30fps) is the default composition change; a red wipe (5 frames)
    marks a section turn (the incoming segment's section differs from
    the running one); a white burst flash (4 frames) fires into the
    number card. Each transition REPLACES L/2 of the outgoing tail +
    L/2 of the incoming head, so total duration - and therefore the
    chapter timeline - is preserved exactly."""
    n = len(segs)
    durs = [dur(s) for s in segs]
    eff, last = [], None
    for i in range(n):
        if marks[i]:
            last = marks[i]
        eff.append(last)
    bounds = []
    for i in range(n - 1):
        if kinds[i + 1] == "bignum":
            bounds.append(("flash", 4 / 30))
        elif marks[i + 1] and eff[i] and marks[i + 1] != eff[i]:
            bounds.append(("wipe", 5 / 30))
        else:
            bounds.append(("blur", 4 / 30))
    tdir = os.path.join(tmp, "trans"); os.makedirs(tdir, exist_ok=True)
    clips = []
    for i, s in enumerate(segs):
        ts_ = bounds[i - 1][1] / 2 if i > 0 else 0.0
        te_ = durs[i] - (bounds[i][1] / 2 if i < n - 1 else 0.0)
        clips.append((s, ts_, te_))
        if i < n - 1:
            typ, L = bounds[i]
            clips.append((_transition_clip(s, segs[i + 1], durs[i], typ, L, tdir, i),
                          0.0, None))
    inputs, parts = [], []
    for j, (p, ts_, te_) in enumerate(clips):
        inputs += ["-i", p]
        ve = f":end={te_:.3f}" if te_ is not None else ""
        parts.append(f"[{j}:v]trim=start={ts_:.3f}{ve},setpts=PTS-STARTPTS,fps=30,format=yuv420p[v{j}];"
                     f"[{j}:a]atrim=start={ts_:.3f}{ve},aresample=44100,asetpts=PTS-STARTPTS[a{j}];")
    chain = "".join(f"[v{j}][a{j}]" for j in range(len(clips)))
    fc = "".join(parts) + chain + f"concat=n={len(clips)}:v=1:a=1[v][a]"
    run(["ffmpeg", "-y"] + inputs + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-c:a", "aac", out])

def render5(script_path, out_path):
    global _EP_NUM, LAST_CHAPTERS, _EP_FAMILY
    # Timer segments are drawn inside render2.timer_segment, which pastes
    # render2.hud; point that call at a transparent overlay (v6.3.2
    # furniture simplification) - the timer keeps its own dial, label
    # and round counter, and no global furniture rides on it.
    import render2 as _r2
    _r2.hud = _hud_none
    script = json.load(open(script_path))
    _pick_citation(script)
    # FIX 3: the episode's own exercise family is exempt from the
    # intra-video no-repeat ban; every selection path reads it here.
    _EP_FAMILY = _episode_family(script)
    _USED.clear()
    _FLASH_SEEN.clear()
    LAST_CHAPTERS = []
    # Cross-episode memory: pictures the last 5 episodes used (recorded in
    # state.json by main.py) -- HARD RULE: the matcher never picks them
    # while a fresh picture exists (see _best_match).
    _RECENT.clear()
    try:
        st = json.load(open(os.path.join(ROOT, "state.json")))
        for e in st.get("published", [])[-5:]:
            _RECENT.update(e.get("art", []))
    except Exception:
        pass
    try:
        _EP_NUM = int(script.get("id", 0))
    except (TypeError, ValueError):
        _EP_NUM = 0
    sid = script.get("id", "x")
    tmp = os.path.join(ROOT, "out", f"tmp5_{sid}"); os.makedirs(tmp, exist_ok=True)
    segs, plan, marks, kinds = [], [], [], []
    scenes = script["scenes"]
    timer_idx = next((k for k, s in enumerate(scenes) if s["type"] == "timer"), None)
    n_items = len(script.get("checklist", []))
    # GAP 7: the episode's number card drives the locked tease (after
    # the card) and the personal route card (before the verdict).
    bignum_idx, ep_bands = None, None
    for k, s in enumerate(scenes):
        if s.get("type") == "card" and s.get("card") == "bignum":
            pb = _parse_bands(s.get("sub", ""))
            if pb:
                bignum_idx, ep_bands = k, pb
                break
    tseg, td, thero = title_segment(script, tmp)
    segs.append(tseg); plan.append(("drive", td)); marks.append(None); kinds.append("title")
    if thero:
        _USED[thero] += 1  # the title card shows it: record it like any picture
    names = ", ".join(nm.lower() for nm in script["checklist"])
    cw_ = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six",
           7: "Seven", 8: "Eight"}.get(n_items, str(n_items))
    def _intro_roadmap(check):
        seg, dd = roadmap_segment(script, check,
            f"Here is the map. {cw_} stops: {names}. Finish the map, and you finish with a new number.",
            tmp, "intro")
        segs.append(seg); plan.append(("calm", dd)); marks.append(None); kinds.append("roadmap")
    # v6.2 item 2: scene 0 renders first - possibly in two halves with
    # the intro roadmap between them, so the map lands by ~0:40 even
    # when the opening narration runs long (see _scene0_parts).
    intro_done = False
    # An unsplit seg0.mp4 in cache means a previous run of this same
    # script already decided no split - skip the probe synthesis.
    parts0 = [scenes[0]] if scenes and _seg_cached(tmp, "0") else \
        (_scene0_parts(scenes[0], tmp) if scenes else [])
    for pi, psc in enumerate(parts0):
        tag = "0" if len(parts0) == 1 else ("0a" if pi == 0 else "0b")
        # v6.3.2: scene 0 opens the first section (banner window);
        # a split's second half continues it - no new banner.
        psc["_section_start"] = pi == 0
        seg, mk, tt = _render_scene(script, psc, tmp, 0 if pi == 0 else tag, tag,
                                    scene_idx=0)
        segs.append(seg); plan.append((mk, tt)); marks.append(scenes[0].get("section")); kinds.append("scene")
        if len(parts0) == 2 and pi == 0 and n_items >= 2:
            _intro_roadmap((scenes[1] if len(scenes) > 1 else psc).get("check", 1))
            intro_done = True
    for i, sc in enumerate(scenes):
        if i == 0:
            continue
        if ep_bands and bignum_idx is not None and i == bignum_idx + 1 and i != 1:
            seg, dd = tease_segment(script, ep_bands,
                                    scenes[bignum_idx].get("check", 0), tmp)
            segs.append(seg); plan.append(("calm", dd)); marks.append(None); kinds.append("tease")
        # Gap 2: the roadmap returns between sections with updated state.
        if i == 1 and n_items >= 2 and not intro_done:
            _intro_roadmap(sc.get("check", 1))
        elif timer_idx is not None and i == timer_idx and i > 1 and sc.get("check", 0) >= 2:
            seg, dd = roadmap_segment(script, sc.get("check", 0),
                "Map check. The first stops are done. Now the real work.", tmp, "mid")
            segs.append(seg); plan.append(("calm", dd)); marks.append(None); kinds.append("roadmap")
        elif i == len(scenes) - 1 and i >= 3 and i != timer_idx:
            seg, dd = roadmap_segment(script, sc.get("check", max(0, n_items - 1)),
                "The map is complete. Every stop checked. One thing left: your new number.",
                tmp, "final", final=True)
            segs.append(seg); plan.append(("calm", dd)); marks.append(None); kinds.append("roadmap")
        if ep_bands and i == len(scenes) - 1 and i >= 3 and i != timer_idx:
            seg, dd = route_segment(script, ep_bands, sc.get("check", 0),
                                    sc.get("section", ""), tmp)
            segs.append(seg); plan.append(("calm", dd)); marks.append(None); kinds.append("route")
        # v6.3.2: a scene opens a section when its section label
        # differs from the previous scene's - only then does the
        # chapter banner get its ~2.5s window.
        sc["_section_start"] = bool(sc.get("section")) and \
            sc.get("section") != scenes[i - 1].get("section")
        seg, mk, tt = _render_scene(script, sc, tmp, i, str(i), scene_idx=i)
        segs.append(seg); plan.append((mk, tt)); marks.append(sc.get("section"))
        kinds.append("bignum" if i == bignum_idx else "scene")
    es = end_segment(script, tmp)
    if es:
        segs.append(es[0]); plan.append(("calm", es[1])); marks.append(None); kinds.append("end")
    sseg, sd = safety_segment(script, tmp)
    segs.append(sseg); plan.append(("calm", sd)); marks.append(None); kinds.append("safety")
    # v6.2 item 3: YouTube chapters from the REAL assembled timeline -
    # marks[i] is segs[i]'s section (None for inserted segments) and
    # plan[i] its seconds, so title/roadmap/tease/route time is counted
    # (the old scene-only walk in main.py drifted by all of it). The
    # first chapter is pinned to 0:00: YouTube requires exactly 0:00.
    LAST_CHAPTERS = []
    _ct, _clab = 0.0, None
    for _sec, (_mk, _dd) in zip(marks, plan):
        if _sec and _sec != _clab:
            LAST_CHAPTERS.append((_ct, _sec)); _clab = _sec
        _ct += _dd
    if LAST_CHAPTERS:
        LAST_CHAPTERS[0] = (0.0, LAST_CHAPTERS[0][1])
    print("chapters (renderer timeline):",
          [(f"{s:.1f}", l) for s, l in LAST_CHAPTERS])
    body = os.path.join(tmp, "body.mp4")
    try:
        _assemble_body(segs, kinds, marks, tmp, body)
        print("assembly: v6.3 transitions applied (blur-slide / red wipe / burst flash)")
    except Exception as e:
        print(f"assembly: transition pass failed ({e}); plain concat")
        _concat_plain(segs, tmp, body)
    total = dur(body)
    mus = music_track(plan, total, tmp, _EP_NUM)
    # Mastering chain measured against the reference channel (-14.1..-14.5 LUFS):
    # hard voice compression first (their narrator has a low crest factor), then
    # mix, make-up gain and a true limiter with level compensation OFF.
    # v6.5: final limiter ceiling 0.89 -> 0.80 - the mix peak is limiter-bound,
    # and AAC overshoot on the clamped transient measured -0.17 dBTP at 0.89;
    # 0.80 restores true-peak headroom (<= -0.3 dBTP) at no loudness cost.
    run(["ffmpeg", "-y", "-i", body, "-i", mus,
         "-filter_complex",
         "[0:a]highpass=f=70,equalizer=f=3000:t=q:w=1:g=3,acompressor=threshold=0.35:ratio=4:attack=3:release=100,alimiter=limit=0.7:level=false[vox];"
         f"[vox][1:a]amix=inputs=2:duration=first:normalize=0,volume={MASTER_MAKEUP_DB:g}dB,alimiter=limit=0.80:level=false[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", out_path])
    print("rendered v5:", out_path, f"{total:.0f}s")
    LAST_USED[:] = sorted(f for f, c in _USED.items() if c > 0)
    return total

if __name__ == "__main__":
    render5(sys.argv[1], sys.argv[2])
