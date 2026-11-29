"""Metadata engine. NO AI/LLM calls anywhere.

Turns an episode's banked fields into the final upload metadata:
- build_description: authored core + auto chapters (from the renderer's
  real segment timings) + disclaimer + the canonical hashtag block.
- build_tags: episode tags + channel base tags, deduped, inside
  YouTube's limits.
- Hashtags are owned HERE, never by the script text: episode hashtags
  first (the first 3 are the ones YouTube displays above the title),
  then the channel base set, deduped, capped at 12 (YouTube ignores
  ALL hashtags past 15 - we stay well under).
"""
import json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_HASHTAGS = 12
MAX_TAG_CHARS = 480


def _cfg():
    try:
        return json.load(open(os.path.join(ROOT, "channel.json")))
    except Exception:
        return {}


# ---------- published titles: skinny-guy identity formula (Task D) ----------
# TITLE FORMULA (user order 2026-11-28): the published title NAMES the
# skinny-guy identity + the BIG-GUY contrast where the pattern uses it
# + the episode's own test, kept SHORT (the niche's winning titles run
# 27-54 chars; our bank titles median 64 and never name the audience -
# the model's two biggest videos both lead with the identity and the
# big-guy enemy). Resolution order, all deterministic and fail-safe:
#   1. titles_override.json at the repo root (hand-drafted titles win
#      exactly as written - eps 7-14 were drafted by hand);
#   2. the formula generator below (every other episode);
#   3. the bank title (any failure anywhere falls back here - a title
#      problem must never crash a production run).
_OVERRIDES = None

def _load_overrides():
    global _OVERRIDES
    if _OVERRIDES is None:
        try:
            data = json.load(open(os.path.join(ROOT, "titles_override.json")))
            _OVERRIDES = {str(k).strip(): str(v).strip()
                          for k, v in data.items() if str(v).strip()}
        except Exception:
            _OVERRIDES = {}
    return _OVERRIDES

def _extract_test(meta, bank):
    """The episode's test/exercise as a short display name ('L-Sit',
    'Dead Hang', 'Wall Sit'), parsed from the bank title's known
    shapes; None when no shape matches cleanly."""
    raw = None
    m = re.search(r"\((?:The )?(.+?) Episode\)", bank)
    if m:
        raw = m.group(1)
    if raw is None:
        m = re.match(r"Your (.+?) Reveals", bank)
        if m:
            raw = m.group(1)
    if raw is None:
        m = re.match(r"5 (.+?) Mistakes", bank)
        if m:
            raw = m.group(1)
    if raw is None:
        m = re.match(r"Stop Doing (.+?) Wrong", bank)
        if m:
            raw = m.group(1)
    if raw is None:
        return None
    t = raw.strip()
    t = re.sub(r"\s+(Time|Number|Score|Max|Hold)$", "", t, flags=re.I)
    t = re.sub(r"\s+hold$", "", t, flags=re.I)
    t = re.sub(r"raises$", "raise", t, flags=re.I)
    t = t.replace("L-sit", "L-Sit").replace("l-sit", "L-Sit")
    t = " ".join(w if w.isupper() else w.capitalize()
                 for w in t.replace("-", " - ").split()).replace(" - ", "-")
    t = re.sub(r"\s+", " ", t).strip()
    if not (2 <= len(t) <= 24) or not re.fullmatch(r"[A-Za-z0-9\- ]+", t):
        return None
    if any(bad in t.lower() for bad in ("your", "reveal", "mistake", "wrong")):
        return None
    return t

def _generate_title(meta, bank):
    """Deterministic formula generator: four patterns rotating by
    episode id so consecutive episodes differ; length-disciplined
    (aim <= ~54 chars where the test name allows; hard cap 62, else
    None -> the caller falls back to the bank title)."""
    try:
        ep = int(str(meta.get("id") or "").strip() or 0)
    except (TypeError, ValueError):
        ep = 0
    test = _extract_test(meta, bank)
    if not test:
        return None
    mech = None
    chk = meta.get("checklist") or []
    if len(chk) >= 3:
        mech = re.sub(r"^THE\s+", "", str(chk[2]).strip(), flags=re.I).title()
        if mech in ("Leaks",):   # section names that don't read after "It's"
            mech = None
    r = ep % 4
    if r == 0:
        cand = f"How Skinny Guys Win the {test} Test"
    elif r == 1:
        cand = f"Skinny Guys vs Big Guys: The {test} Test"
    elif r == 2 and mech:
        cand = f"Big Guys Fail the {test} Test (It's {mech})"
    elif r == 2:
        cand = f"How Skinny Guys Win the {test} Test"
    else:
        cand = f"Why Skinny Guys Beat Big Guys at the {test}"
    if len(cand) > 62:
        cand = cand.replace(" Test", "", 1)
    return cand if len(cand) <= 62 else None

def published_title(meta):
    """The title that actually gets uploaded (see the formula note
    above). Overrides win; the generator covers the rest; the bank
    title is the fail-safe."""
    bank = (meta.get("title") or "").strip()
    ep = str(meta.get("id") or "").strip()
    ov = _load_overrides()
    if ep and ep in ov:
        return ov[ep]
    try:
        gen = _generate_title(meta, bank)
    except Exception:
        gen = None
    return gen or bank


def canon_hashtag(raw):
    words = re.sub(r"[^A-Za-z0-9 ]", "", str(raw).replace("#", "")).split()
    if not words:
        return None
    return "#" + "".join(w.capitalize() for w in words)


def build_hashtags(meta):
    seen, out = set(), []
    pool = list(meta.get("hashtags", [])) + list(_cfg().get("base_hashtags", []))
    for raw in pool:
        h = canon_hashtag(raw)
        if h and h.lower() not in seen:
            seen.add(h.lower())
            out.append(h)
    # Identity-first (owner order 2026-11-29): YouTube displays only the
    # FIRST 3 hashtags above the title, so positions 2-3 are reserved for
    # the niche + identity anchors whenever they are present in the pool:
    # [episode test, #Calisthenics, #SkinnyGuy, ...rest in pool order].
    anchors = ["#calisthenics", "#skinnyguy"]
    picked = []
    for a in anchors:
        for h in out:
            if h.lower() == a:
                picked.append(h)
                break
    if out and picked:
        rest = [h for h in out[1:] if h not in picked]
        out = out[:1] + picked + rest
    return out[:MAX_HASHTAGS]


def strip_hashtags(text):
    return re.sub(r"#\w+", "", text).rstrip()


def fmt_ts(sec):
    sec = int(sec)
    return f"{sec // 60:02d}:{sec % 60:02d}" if sec < 3600 else \
        f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _test_block(meta):
    """Gap 6 (VERDICT): the model writes the test out in the
    description. Built ONLY from fields the script already carries -
    scene 0's own opening sentence and the timer scene's exercise and
    dose. A missing field drops its clause; no timer and no opening
    sentence drops the whole block."""
    scenes = meta.get("scenes") or []
    timer = next((sc for sc in scenes if sc.get("type") == "timer"), None)
    first = ""
    if scenes and scenes[0].get("narration"):
        first = re.split(r"(?<=[.!?])\s+",
                         scenes[0]["narration"].strip())[0].strip()
    if not timer and not first:
        return ""
    bits = []
    if first:
        bits.append(f"⏱ Try the test: {first}")
    if timer:
        ex = str(timer.get("exercise", "")).strip()
        dose = []
        if timer.get("rounds"):
            dose.append(f"{timer['rounds']} rounds")
        if timer.get("work"):
            dose.append(f"{timer['work']}s {ex.lower()}".strip())
        if timer.get("rest"):
            dose.append(f"{timer['rest']}s rest")
        if dose:
            bits.append("Follow along in the video: " + " · ".join(dose) + ".")
    return "\n".join(bits)


def _learn_block(meta):
    """Gap 6: a short numbered 'What you'll learn' list derived from
    the script's own checklist (the episode's stops, title-cased)."""
    items = [str(c).strip().title() for c in (meta.get("checklist") or [])
             if str(c).strip()]
    if len(items) < 2:
        return ""
    lines = ["💡 What you'll learn:"]
    lines += [f"{i + 1}. {c}" for i, c in enumerate(items)]
    return "\n".join(lines)


# ---------- research block: the in-video study, linked (Pound for Pound steal) ----------
# The description lists the ONE study the video itself shows on its study
# card, with its plain-English finding and a verified link when one is
# stored in citations.json ("url"). The pick mirrors render5._pick_citation
# stage 1 exactly (episode-level key hits, fact beats weighted 2x, >= 3
# hits), so the description can never cite a study the video does not show.
_CITATIONS = None


def _citations():
    global _CITATIONS
    if _CITATIONS is None:
        try:
            _CITATIONS = json.load(open(os.path.join(ROOT, "assets", "citations.json")))
        except Exception:
            _CITATIONS = []
    return _CITATIONS


def _pick_citation(meta):
    scenes = [sc for sc in (meta.get("scenes") or []) if sc.get("type") != "anim"]
    best, best_hits = None, 2  # require >= 3 episode-level key hits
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
        if hits > best_hits:
            best, best_hits = cite, hits
    return best


def _research_block(meta):
    cite = _pick_citation(meta)
    if not cite:
        return ""
    raw = str(cite.get("cite", "")).strip()
    m = re.search(r"(\d{4})", raw)
    year = m.group(1) if m else ""
    name = re.sub(r"\s*[·•\-–—]?\s*\d{4}\s*$", "", raw).strip().title()
    name = name.replace(" Et Al.", " et al.")
    line = f"{name} ({year})" if year else name
    journal = str(cite.get("journal", "")).strip()
    if journal:
        line += f", {journal}"
    finding = str(cite.get("finding", "")).strip()
    if finding:
        line += f" — {finding}"
    pill = str(cite.get("pill", "")).strip()
    if pill:
        line += f" ({pill})"
    lines = ["📚 Research mentioned:", line]
    url = str(cite.get("url", "")).strip()
    if url:
        lines.append(url)
    return "\n".join(lines)


def build_description(meta):
    cfg = _cfg()
    core = strip_hashtags(meta.get("description", "").strip())
    parts = []
    badge = (meta.get("badge") or "").strip()
    if badge:
        parts.append(badge.title())
    if core:
        parts.append(core)
    test_block = _test_block(meta)
    if test_block:
        parts.append(test_block)
    learn_block = _learn_block(meta)
    if learn_block:
        parts.append(learn_block)
    chapters = meta.get("_chapters") or []
    if len(chapters) >= 3:
        lines = ["⏱ Chapters:"]
        for start, label in chapters:
            lines.append(f"{fmt_ts(start)} {label}")
        parts.append("\n".join(lines))
    research_block = _research_block(meta)
    if research_block:
        parts.append(research_block)
    disclaimer = cfg.get("disclaimer", "")
    if disclaimer:
        parts.append(disclaimer)
    tags_line = " ".join(build_hashtags(meta))
    if tags_line:
        parts.append(tags_line)
    return "\n\n".join(parts)


def build_tags(meta):
    seen, out, total = set(), [], 0
    pool = list(meta.get("tags", [])) + list(_cfg().get("base_tags", []))
    for raw in pool:
        t = str(raw).strip()
        if not t or t.lower() in seen or len(t) > 100:
            continue
        if total + len(t) + 1 > MAX_TAG_CHARS:
            continue
        seen.add(t.lower())
        out.append(t)
        total += len(t) + 1
    return out


def title_problems(meta, other_titles=()):
    """Cheap guards run before any upload and in bank QA."""
    problems = []
    title = published_title(meta)
    if not title:
        problems.append("missing title")
    if len(title) > 100:
        problems.append(f"title over 100 chars ({len(title)})")
    low = title.strip().lower()
    if any(low == str(t).strip().lower() for t in other_titles):
        problems.append("duplicate title")
    return problems
