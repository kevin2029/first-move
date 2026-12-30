#!/usr/bin/env python3
"""hinge-opener: draft a one-sentence Hinge opener in your own style, using a local model.

Run it to open a control window: start/stop the hotkey, capture, regenerate, copy, and
tune settings. The tool scrolls the profile open in BlueStacks with adb, takes
screenshots, and asks a local vision model (Ollama) for one opener. Nothing leaves your Mac.
"Put in Hinge" taps a random ♥, then types the opener into its comment box. It never taps Send:
you read it, edit it, and send it yourself.

    python hinge_opener.py          control window
    python hinge_opener.py --cli    terminal only, hotkey
    python hinge_opener.py --once   capture the current profile once and exit
"""

import base64
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops
from pynput import keyboard

HERE = Path(__file__).parent
STYLE_FILE = HERE / "style_examples.txt"
SETTINGS_FILE = HERE / "settings.json"
DEVICE = os.environ.get("HINGE_ADB_DEVICE", "127.0.0.1:5555")
HOTKEY = os.environ.get("HINGE_HOTKEY", "<ctrl>+<alt>+h")
OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
IMAGE_WIDTH = 540  # screenshots are downscaled to this width before going to the model

DEFAULTS = {
    "model": os.environ.get("HINGE_MODEL", "qwen3-vl:4b-instruct"),
    "temperature": 0.8,   # creativity
    "max_shots": 8,
    "scroll_pause": 1.2,  # seconds to let the scroll settle before the next screenshot
    "extra": "",          # extra instructions added to the prompt
    "human_typing": True,  # Put in Hinge types letter by letter, with the odd typo
    "typo_rate": 0.04,     # chance per letter of hitting a neighbouring key first
    "type_secs": 1.0,      # roughly how long typing one opener takes
    "language": "auto",    # auto (Dutch if her answers are Dutch), english or dutch
    "auto_put": False,     # auto mode: capture -> write -> put in Hinge; you only tap Send Like
}

# Use adb from PATH, or the default platform-tools location if PATH isn't set up.
_ADB_FALLBACK = Path.home() / "Library/Android/platform-tools/adb"
ADB = shutil.which("adb") or (str(_ADB_FALLBACK) if _ADB_FALLBACK.exists() else None)

# Step 1: pull out the details a line can hook onto.
DETAILS_PROMPT = """These screenshots are one woman's Hinge dating profile, top to bottom.
List the 3 most specific, distinctive details a flirty opener could hook onto: her prompt
answers first, then unusual photo details (a place, an activity, a pet, an object).
Skip her name, age and generic things like "smiling" or "nice photo".
Her answers are written as "I ..."; rewrite each detail about HER in the third person.
{details_language}
One short line per detail, no numbering, no quotes, no commentary, nothing else."""

DETAILS_LANGUAGE = {
    "english": 'Write in English, starting with "She", e.g. "I lose every game of Mario Kart" '
               '-> "She loses every game of Mario Kart".',
    "dutch": 'Write in Dutch, starting with "Ze", e.g. "Ik verlies elk potje Mario Kart" '
             '-> "Ze verliest elk potje Mario Kart".',
}

# Step 2: build pickup lines with a fixed recipe. The recipe follows common dating
# advice: hook onto one concrete profile detail, add a playful twist, connect it to the
# two of you, and leave her something easy to reply to. Examples are written for this tool.
PROMPT = """These screenshots are one woman's Hinge dating profile, top to bottom.

Details from her profile:
{details}

How to build a good pickup line:
1. Pick ONE detail above, preferably something she wrote herself.
2. Give it a twist: a pun or double meaning, an "are you X, because Y" comparison, a cheeky
   assumption about her, or a playful bet or challenge.
3. Make it flirty by bringing in the two of you (a date, me, her).
4. Optionally end with a short question that's easy and fun to answer.
5. One sentence, under 20 words. Cheeky is good; crude, sexual or negative about her is
   not. If it could be sent to anyone, it's wrong.

Sound like a real, confident person texting, not like a writer or a translation:
- Never put her words in quotation marks and never say things like "your X sounds like a
  challenge". Just react to the detail naturally, the way you'd say it out loud.
- Use everyday spoken words. The joke must make sense on first read.

Who is who: I am the one sending the line. In the line, "I/me/my" (Dutch: ik/mij/mijn)
always means ME, and "you/your" (Dutch: je/jij/jouw) always means HER. Her details are
about her, so talk about them with "you": she "loses every game" -> "you lose every game".

Examples (detail -> line):
{pickup_examples}

My own openers (match this voice: length, tone, punctuation, capitalisation):
{examples}
{extra}
{language}
Write 4 different lines, each using a different detail or twist. One line per row, no
numbering, no quotes, no explanation."""

# Step 3: pick the best of the candidates (text only, so it's quick).
PICK_PROMPT = """Here are {n} pickup lines a guy wants to send a woman on Hinge.
Her profile details:
{details}

Lines:
{lines}

Pick the ONE line that sounds most like something a confident, funny {native} guy would
actually text: natural everyday {lang_name} (not a translation), a joke that makes sense
right away, flirty but not crude, and clearly about her details. Reply with only its number."""

PICKUP_EXAMPLES = {
    "english": """\
the key to her heart is a cozy night in -> A cozy night in sounds perfect, but fair warning: I'm a professional blanket thief, still want me?
she's on a mountain top in a photo -> Is that summit view real, or are you just trying to make me fall for you from up there?
her windowsill is a plant jungle -> Your plants look well looked after, got room for one more thing that needs water and attention?
she's fluent in sarcasm -> Sarcasm is my second language too, so I'll say this sincerely: you're terrible and I'd like to take you out
she has a dog in a photo -> I came for your prompts but I'm staying for the dog, does he approve dates or do I need an interview?
two truths and a lie: skydived, met Beyonce, hates pizza -> The pizza is the lie, if I'm right you owe me a slice, deal?
she falls for someone who can cook -> Bad news, I burn toast, good news, I make excellent reservations, does that count?
she loses every game of Mario Kart -> You lose every Mario Kart game? Perfect, finally someone I can beat, rematch over drinks?
she loses everything -> You lose everything? Then let me give you my number, it's easier to remember than your keys""",
    "dutch": """\
haar ideale zondag is fietsen langs de grachten -> Fietsen langs de grachten klinkt als de perfecte date, mag ik achterop of moet ik zelf trappen?
haar vensterbank is een kleine jungle -> Je planten zien er goed verzorgd uit, heb je nog plek voor iemand die ook af en toe water nodig heeft?
ze wil dit jaar niet gek worden van school -> Met school kan ik je niet helpen, met pauzes wel, wanneer is je volgende?
ze wil met kerst naar New York -> New York met kerst is een top plan, je mist alleen nog iemand die warme chocomel voor je haalt
ze heeft een hond op een foto -> Je hond is schattig, maar volgens mij kan ik beter apporteren, zullen we het testen?
ze valt voor iemand die kan koken -> Slecht nieuws, ik laat zelfs water aanbranden, goed nieuws, ik reserveer als de beste, telt dat ook?
ze houdt van verse croissants op zondag -> Verse croissants op zondag? Dan weet ik al wie er voortaan naar de bakker fietst
ze verliest elk potje Mario Kart -> Jij verliest elk potje Mario Kart? Eindelijk iemand van wie ik kan winnen, revanche met een drankje erbij?
ze raakt alles kwijt -> Jij raakt alles kwijt? Dan zorg ik wel dat je mijn nummer niet kwijtraakt, deal?""",
}

LANGUAGE_RULES = {  # "auto" is resolved to english/dutch by profile_language()
    "english": "Write the line in English.",
    "dutch": "Write the line in natural, casual Dutch (as a Dutch person would text), "
             "keeping my tone.",
}


class SetupError(Exception):
    pass


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update({k: v for k, v in json.loads(SETTINGS_FILE.read_text()).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


SETTINGS = load_settings()


def save_settings():
    SETTINGS_FILE.write_text(json.dumps(SETTINGS, indent=2))


# ---------- adb ----------

def adb(*args, binary=False):
    out = subprocess.run([ADB, "-s", DEVICE, *args], capture_output=True, check=True)
    return out.stdout if binary else out.stdout.decode().strip()


def connect():
    if not ADB:
        raise SetupError("adb not found. Install Android platform-tools (see README).")
    msg = subprocess.run([ADB, "connect", DEVICE], capture_output=True, text=True).stdout.strip()
    try:
        ok = adb("get-state") == "device"
    except subprocess.CalledProcessError:
        ok = False
    if not ok:
        raise SetupError(f"Can't reach BlueStacks at {DEVICE}. Is it running with ADB enabled?")
    return msg


def screen_size():
    # "Physical size: 1080x1920" (an "Override size" line may follow; use the last one)
    w, h = adb("shell", "wm", "size").splitlines()[-1].split(":")[1].strip().split("x")
    return int(w), int(h)


def screenshot():
    png = adb("exec-out", "screencap", "-p", binary=True)
    return Image.open(io.BytesIO(png)).convert("RGB")


def adb_text_arg(text):
    """Quote text for `adb shell input text`: spaces become %s, the rest is shell-quoted."""
    return "'" + text.replace(" ", "%s").replace("'", "'\\''") + "'"


def typeable(text):
    """Make text safe for `input text` (one line, plain punctuation) or raise SetupError."""
    text = " ".join(text.split())  # one line: a newline could act like Enter
    if not text:
        raise SetupError("Nothing to put in Hinge yet.")
    for fancy, plain in {"’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-",
                         "…": "..."}.items():
        text = text.replace(fancy, plain)
    # Android's `input text` is ASCII only: drop accents (é→e, ë→e, as in Dutch "café", "ideeën").
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    text = no_final_period(text)
    if not text:
        raise SetupError("Nothing to put in Hinge yet.")
    if any(ord(c) > 126 for c in text):
        raise SetupError("Android can't type emoji this way. "
                         "Press ⌘V in BlueStacks to paste it instead (it's on your clipboard).")
    return text


def no_final_period(text):
    """Openers never end with a full stop (or '...'); ?, ! and the rest are kept."""
    return text.rstrip().rstrip(".…").rstrip()


# Keys next to each other on a QWERTY keyboard, for believable typos.
_NEIGHBOURS = {
    "q": "wa", "w": "qes", "e": "wrd", "r": "etf", "t": "ryg", "y": "tuh", "u": "yij",
    "i": "uok", "o": "ipl", "p": "ol", "a": "qsz", "s": "awdz", "d": "sefx", "f": "drgc",
    "g": "fthv", "h": "gyjb", "j": "hukn", "k": "jilm", "l": "kop", "z": "asx", "x": "zsdc",
    "c": "xdfv", "v": "cfgb", "b": "vghn", "n": "bhjm", "m": "njk",
}


CMD_COST = 0.021    # seconds one `input` command takes inside a device-side script (measured)
SLEEP_COST = 0.011  # extra overhead of one device-side `sleep` (measured)
ADB_COST = 0.05     # one adb round trip
BACKSPACE_GAP = 0.08  # minimum pause before and after a backspace, at any typing speed


def plan_typing(text, typo_rate):
    """Keystrokes with natural, uneven pauses and the odd corrected typo.
    Returns events: ("t", char), ("d",) for backspace, ("p", seconds)."""
    events = []
    send = lambda ch: events.append(("t", ch))  # noqa: E731
    delete = lambda: events.append(("d",))  # noqa: E731
    sleep = lambda s: events.append(("p", s))  # noqa: E731
    for i, ch in enumerate(text):
        if ch.lower() in _NEIGHBOURS and random.random() < typo_rate:
            wrong = random.choice(_NEIGHBOURS[ch.lower()])
            wrong = wrong.upper() if ch.isupper() else wrong
            send(wrong)
            extra = ""
            # Sometimes the mistake is only noticed one letter later.
            if i + 1 < len(text) and text[i + 1].isalpha() and random.random() < 0.3:
                sleep(random.uniform(0.06, 0.16))
                extra = text[i + 1]
                send(extra)
            sleep(random.uniform(0.25, 0.6))  # "oops"
            for _ in range(1 + len(extra)):
                delete()
                sleep(random.uniform(0.08, 0.18))
        send(ch)
        pause = random.uniform(0.05, 0.17)
        if ch == " " and random.random() < 0.25:
            pause += random.uniform(0.1, 0.35)
        elif ch in ",?!;:":
            pause += random.uniform(0.15, 0.4)
        if random.random() < 0.03:
            pause += random.uniform(0.5, 1.2)  # a short think
        sleep(pause)
    return events


def typing_script(events, seconds):
    """One shell script for the device that plays the events in about `seconds`.

    Each keystroke command costs ~21 ms, so for short targets letters are sent in small
    bursts (like fast thumb typing) instead of one by one. Pauses keep their relative
    rhythm but are scaled to fill the remaining time; tiny ones are merged."""
    n_letters = sum(e[0] == "t" for e in events)
    n_dels = sum(e[0] == "d" for e in events)
    burst = 1  # average letters per command
    while burst < 80 and (n_letters / burst + n_dels) * CMD_COST > max(0.05, seconds - ADB_COST) * 0.75:
        burst += 1

    # Group letters into bursts; a backspace, or reaching the burst size, ends a burst.
    steps, chunk, chunk_pause, size = [], "", 0.0, burst
    for e in events:
        if e[0] == "t":
            chunk += e[1]
            if len(chunk) >= size:
                steps.append(("t", chunk)); chunk = ""
                size = random.randint(max(1, burst - 1), burst + 1) if burst > 1 else 1
        elif e[0] == "d":
            if chunk:
                steps.append(("t", chunk)); chunk = ""
            steps.append(("d",))
        elif chunk and burst > 1:
            chunk_pause += e[1]  # pause inside a burst: move it to after the burst
        else:
            steps.append(("p", e[1] + chunk_pause)); chunk_pause = 0.0
    if chunk:
        steps.append(("t", chunk))

    n_cmds = sum(s[0] != "p" for s in steps)
    pauses = sum(s[1] for s in steps if s[0] == "p")
    budget = max(0.0, seconds - ADB_COST - n_cmds * CMD_COST)
    scale = budget / pauses if pauses else 0
    cmds, carry = [], 0.0
    for s in steps:
        if s[0] == "p":
            carry += s[1] * scale
            continue
        if s[0] == "d" or (cmds and cmds[-1] == "input keyevent 67"):
            # Apps can drop a backspace that arrives right on top of other keys, leaving
            # the typo in place. Always leave a short gap before and after each backspace.
            carry = max(carry, BACKSPACE_GAP)
        if carry >= SLEEP_COST + 0.01:
            cmds.append(f"sleep {carry - SLEEP_COST:.3f}")
            carry = 0.0
        cmds.append("input keyevent 67" if s[0] == "d" else "input text " + adb_text_arg(s[1]))
    return "; ".join(cmds)


def human_type(text, typo_rate, seconds):
    """Type text letter by letter (with typos) in about `seconds`, as one device script."""
    adb("shell", typing_script(plan_typing(text, typo_rate), seconds))


# Hinge hides its buttons from Android's accessibility tree, so buttons are found visually.
SEND_LIKE_PINK = (238, 225, 219)
_ANGLES = [(math.cos(a / 16 * 2 * math.pi), math.sin(a / 16 * 2 * math.pi)) for a in range(16)]


def find_hearts(img):
    """Centers of the ♥ like buttons visible on screen (full resolution).

    A heart button is a plain dark or white circle with a contrasting heart icon, on the
    right side of a photo or prompt. Only the right side is searched, so the ✕ (skip) and
    rewind buttons on the left can never match; the bottom tab bar is excluded too."""
    s = img.width / 540
    g = img.convert("L").resize((540, round(img.height / s)))
    px, W = g.load(), g.width
    hits = []
    for y in range(int(g.height * 0.08), int(g.height * 0.93), 2):
        for x in range(430, 518, 2):
            ring = [px[int(x + r * c), int(y + r * d)] for r in (15, 19) for c, d in _ANGLES]
            lo, hi = min(ring), max(ring)
            if hi - lo > 30 or not (hi < 80 or lo > 215):
                continue  # not a plain dark or white circle
            col = sum(ring) / len(ring)
            inner = [px[int(x + r * c), int(y + r * d)] for r in (4, 7, 10) for c, d in _ANGLES]
            inner.append(px[x, y])
            if not 0.15 <= sum(abs(v - col) > 90 for v in inner) / len(inner) <= 0.85:
                continue  # no icon inside
            # A button stands out from what's around it: just outside the circle, most of the
            # ring must look different (rules out dark patches of a photo, e.g. night sky).
            outer = [px[min(W - 1, int(x + 27 * c)), int(y + 27 * d)] for c, d in _ANGLES]
            if sum(abs(v - col) > 40 for v in outer) < 9:
                continue
            hits.append((x, y))
    clusters = []
    for x, y in hits:
        for c in clusters:
            if abs(c[0][0] - x) < 20 and abs(c[0][1] - y) < 20:
                c.append((x, y))
                break
        else:
            clusters.append([(x, y)])
    return [(round(sum(p[0] for p in c) / len(c) * s), round(sum(p[1] for p in c) / len(c) * s))
            for c in clusters if len(c) >= 3]


def find_send_like_top(img):
    """Top edge (y) of the pale-pink Send Like button, i.e. the comment sheet is open; else None."""
    px, W, H = img.load(), img.width, img.height
    xs = range(int(W * 0.3), int(W * 0.92), 6)
    run = 0
    for y in range(int(H * 0.08), int(H * 0.93), 2):
        pink = sum(all(abs(a - b) <= 14 for a, b in zip(px[x, y], SEND_LIKE_PINK)) for x in xs)
        run = run + 2 if pink / len(xs) >= 0.5 else 0
        if run >= 40:
            return y - run + 2
    return None


def tap(x, y):
    adb("shell", "input", "tap", str(x), str(y))


def put_in_hinge(text):
    """Open a random ♥ (unless a comment box is already open), focus the comment box and
    type the opener. Never taps Send Like."""
    text = typeable(text)  # check first, so nothing is opened if it can't be typed
    shot = screenshot()
    top = find_send_like_top(shot)
    note = "Used the comment box that was already open."
    if top is None:
        hearts = find_hearts(shot)
        if not hearts:
            raise SetupError("No ♥ visible on screen. Scroll a little so a photo or prompt "
                             "shows its heart, then try again.")
        hx, hy = random.choice(hearts)
        tap(hx, hy)
        time.sleep(1.5)
        shot = screenshot()
        top = find_send_like_top(shot)
        if top is None:
            raise SetupError("Tapped a ♥ but couldn't find the comment box. Tap it yourself, "
                             "then press Put in Hinge again.")
        note = f"Opened a random ♥ ({len(hearts)} on screen)."
    # The comment box sits just above Send Like. Tap its middle, staying well clear of Send Like.
    bx, by = shot.width // 2, top - round(95 * shot.width / 1080)
    if by > top - 40 or min(shot.getpixel((bx, by))) < 240:
        raise SetupError("Couldn't find the comment box safely. Tap it yourself, then press "
                         "Put in Hinge again.")
    tap(bx, by)
    time.sleep(random.uniform(0.6, 1.1))
    # Replace whatever is already in the box (e.g. the previous line before a Regenerate):
    # Ctrl+A selects all, then one backspace clears it. Harmless if the box is empty.
    adb("shell", "input keycombination 113 29; input keyevent 67")
    time.sleep(random.uniform(0.15, 0.3))
    if SETTINGS["human_typing"]:
        human_type(text, float(SETTINGS["typo_rate"]), float(SETTINGS["type_secs"]))
    else:
        adb("shell", "input text " + adb_text_arg(text))
    return note


def looks_same(a, b):
    """True if two screenshots match, ignoring the status bar (clock, battery)."""
    if a.size != b.size:
        return False
    w, h = a.size
    box = (0, int(h * 0.06), w, h)
    diff = ImageChops.difference(a.crop(box), b.crop(box)).convert("L")
    changed = sum(diff.histogram()[25:])  # pixels that differ by more than 24
    return changed / (diff.width * diff.height) < 0.005


def capture_profile(log=print):
    w, h = screen_size()
    shots, max_shots = [], int(SETTINGS["max_shots"])
    for i in range(max_shots):
        img = screenshot()
        if shots and looks_same(shots[-1], img):
            log(f"Bottom reached after {len(shots)} screenshot(s)")
            break
        shots.append(img)
        log(f"Screenshot {len(shots)}")
        if i < max_shots - 1:
            # Scroll the profile up. Swipe in the middle column, clear of the buttons.
            adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.75)),
                str(w // 2), str(int(h * 0.30)), "450")
            time.sleep(float(SETTINGS["scroll_pause"]))
    return shots


# ---------- local model (Ollama) ----------

def ollama_get(path):
    with urllib.request.urlopen(OLLAMA_URL + path, timeout=3) as r:
        return json.load(r)


def ensure_ollama():
    """Start `ollama serve` in the background if it isn't running yet."""
    try:
        ollama_get("/api/version")
        return
    except (urllib.error.URLError, OSError):
        pass
    if not shutil.which("ollama"):
        raise SetupError("Ollama not found. Install it with: brew install ollama")
    subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    for _ in range(40):
        time.sleep(0.25)
        try:
            ollama_get("/api/version")
            return
        except (urllib.error.URLError, OSError):
            pass
    raise SetupError("Ollama didn't start. Try running `ollama serve` in a terminal.")


def list_models():
    try:
        return sorted(m["name"] for m in ollama_get("/api/tags").get("models", []))
    except (urllib.error.URLError, OSError, ValueError):
        return []


def to_b64_jpeg(img, width=IMAGE_WIDTH, quality=85):
    w, h = img.size
    small = img.resize((width, round(h * width / w)), Image.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def read_examples_text():
    return STYLE_FILE.read_text() if STYLE_FILE.exists() else ""


def load_examples():
    lines = [l.strip() for l in read_examples_text().splitlines()]
    examples = [l for l in lines if l and not l.startswith(("#", "PLACEHOLDER"))]
    return examples, "\n".join(f"- {e}" for e in examples) or "(none yet)"


def clean(text):
    """Keep only the first non-empty line, without surrounding quotes."""
    line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return no_final_period(line.strip('"“”\' '))


def chat(prompt, images, temperature, num_predict):
    body = {
        "model": SETTINGS["model"],
        "stream": False,
        "think": False,
        "options": {"num_ctx": 16384,  # 8 screenshots ≈ 8.5k tokens
                    "temperature": temperature, "num_predict": num_predict},
        "messages": [{"role": "user", "content": prompt, "images": images}],
    }
    req = urllib.request.Request(OLLAMA_URL + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.load(resp)["message"]["content"]


LANG_QUESTION = """These screenshots are a Hinge dating profile. Look only at the text of her
prompt answers (not the app's buttons or menus). Are her answers written in Dutch or in
English? Reply with exactly one word: Dutch or English."""

_lang_cache = (None, None)


def profile_language(shots, images):
    """'dutch' or 'english', from a separate one-word question (asked once per capture).
    Asking inside the main prompt made the small model lean towards Dutch every time."""
    global _lang_cache
    if _lang_cache[0] is shots:
        return _lang_cache[1]
    answer = chat(LANG_QUESTION, images, 0.0, 4).strip().lower()
    lang = "dutch" if answer.startswith(("dutch", "nederlands")) else "english"
    _lang_cache = (shots, lang)
    return lang


_details_cache = (None, None)


def profile_details(shots, images, lang):
    """The 3 most specific details of her profile, in her language (asked once per capture)."""
    global _details_cache
    if _details_cache[0] is shots:
        return _details_cache[1]
    raw = chat(DETAILS_PROMPT.format(details_language=DETAILS_LANGUAGE[lang]), images, 0.2, 120)
    lines = [l.strip(' -•*0123456789."“”').strip() for l in raw.splitlines()]
    details = "\n".join(f"- {l}" for l in lines if l)[:600] or "- (read them from the screenshots)"
    _details_cache = (shots, details)
    return details


def usable(line):
    return (line and not looks_like_refusal(line) and len(line) <= MAX_LINE_CHARS
            and not any(q in line for q in '"“”„‘«')  # quoting her words reads unnatural
            and not re.search(r"[\u0400-\u04ff\u0590-\u06ff\u3000-\u9fff\uac00-\ud7af]", line))  # stray other scripts


def ask_model(shots):
    """Write 4 candidate lines with the recipe, then let the model pick the most natural one."""
    _, examples = load_examples()
    extra = SETTINGS["extra"].strip()
    images = [to_b64_jpeg(img) for img in shots]
    lang = SETTINGS["language"]
    if lang not in ("english", "dutch"):
        lang = profile_language(shots, images)
    details = profile_details(shots, images, lang)
    prompt = PROMPT.format(details=details, pickup_examples=PICKUP_EXAMPLES[lang],
                           examples=examples, extra=f"\nAlso: {extra}\n" if extra else "",
                           language=LANGUAGE_RULES[lang])
    candidates, fallback = [], []
    for _ in range(3):  # small models sometimes refuse or ramble: retry
        raw = chat(prompt, images, float(SETTINGS["temperature"]), 260)
        for l in raw.splitlines():
            line = clean(l.strip().lstrip("-•*0123456789.) ").strip())
            if usable(line) and line not in candidates:
                candidates.append(line)
            elif line and not looks_like_refusal(line):
                fallback.append(line)
        if len(candidates) >= 2:
            break
    if not candidates:
        return min(fallback, key=len) if fallback else ""
    if len(candidates) == 1:
        return candidates[0]
    candidates = candidates[:5]
    pick = chat(PICK_PROMPT.format(
        n=len(candidates), details=details,
        lines="\n".join(f"{i + 1}. {c}" for i, c in enumerate(candidates)),
        native="Dutch" if lang == "dutch" else "native English",
        lang_name="Dutch" if lang == "dutch" else "English"), [], 0.0, 4)
    m = re.search(r"\d", pick)
    i = int(m.group()) - 1 if m else 0
    return candidates[i] if 0 <= i < len(candidates) else candidates[0]


MAX_LINE_CHARS = 150  # longer replies are rambling, not a one-liner: try again

_REFUSAL = re.compile(
    r"^(i'm sorry|i am sorry|sorry, (but )?i|as an ai|here is|here's (a|an|the|my)|"
    r"certainly)\b|^sure[,!]"
    r"|^i( am|'m)? ?(can't|cannot|can not|won't|unable|not able)\b.{0,40}"
    r"\b(help|fulfill|assist|comply|create|write|provide|generate|do that|request)\b"
    # Dutch: "Sorry, maar ik kan...", "Ik kan je daar niet mee helpen", "Hier is een...", "Zeker!"
    r"|^sorry,? (maar )?ik\b|^hier is\b|^zeker[,!]|^natuurlijk[,!]"
    r"|^ik (kan|wil|mag) .{0,30}\bniet\b.{0,30}\b(helpen|doen|maken|schrijven|voldoen)\b")


def looks_like_refusal(line):
    """True for replies that aren't a usable opener (refusals, 'Here's a line:' etc.)."""
    low = line.lower().replace("’", "'")
    return bool(_REFUSAL.search(low)) or any(
        w in low for w in ("pickup line", "pick-up line", "openingszin", "versierzin",
                           "openingslijn", "versiertruc", "your request", "more context",
                           "more information", "could you please", "that's not right",
                           "i need to think", "je verzoek", "meer context", "meer informatie"))


# ---------- shared capture logic ----------

_busy = threading.Lock()
_last_shots = []


def generate(new_capture=True, log=print):
    """Capture (or reuse the last capture) and return a result dict for the UI/terminal."""
    global _last_shots
    if not _busy.acquire(blocking=False):
        return {"error": "Already working on one, hang on."}
    try:
        if new_capture or not _last_shots:
            log("Capturing profile...")
            _last_shots = capture_profile(log)
        log(f"Asking {SETTINGS['model']}...")
        start = time.time()
        opener = ask_model(_last_shots)
        if not opener:
            return {"error": "The model returned nothing. Try Regenerate."}
        subprocess.run("pbcopy", input=opener, text=True)
        return {"opener": opener, "secs": round(time.time() - start, 1),
                "shots": len(_last_shots),
                "thumbs": ["data:image/jpeg;base64," + to_b64_jpeg(i, 90, 70)
                           for i in _last_shots]}
    except subprocess.CalledProcessError as e:
        return {"error": f"adb error: {e.stderr.decode().strip() or e}"}
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        hint = f" Run: ollama pull {SETTINGS['model']}" if "not found" in detail else ""
        return {"error": f"Ollama error {e.code}: {detail}{hint}"}
    except (urllib.error.URLError, OSError) as e:
        return {"error": f"Couldn't reach Ollama: {e}"}
    finally:
        _busy.release()


# ---------- terminal modes ----------

def print_result(r):
    if "error" in r:
        print(r["error"])
    else:
        print(f"\n{'-' * 60}\n{r['opener']}\n{'-' * 60}  ({r['secs']}s)")
        print("Copied to clipboard. Review it, edit it, and send it yourself.")


def run_cli(once):
    try:
        print(connect())
        ensure_ollama()
    except SetupError as e:
        sys.exit(str(e))
    if not load_examples()[0]:
        print("warning: style_examples.txt has no openers yet, so the style will be generic")
    if once:
        return print_result(generate(log=lambda m: print("  " + m)))
    print(f"Ready. Open a profile in Hinge and press {HOTKEY}. Ctrl+C to quit.")

    def on_hotkey():
        def work():
            print_result(generate(log=lambda m: print("  " + m)))
            print(f"\nReady. Press {HOTKEY} for the next profile.")
        threading.Thread(target=work, daemon=True).start()

    with keyboard.GlobalHotKeys({HOTKEY: on_hotkey}) as listener:
        try:
            listener.join()
        except KeyboardInterrupt:
            pass


# ---------- control window ----------

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
:root{--bg:#f6f6f4;--card:#fff;--text:#1b1b1a;--muted:#6b6b66;--line:#e3e3df;
--accent:#c2410c;--accent-text:#fff;--ok:#15803d;--err:#b91c1c;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--card:#1f1f1d;--text:#ececea;
--muted:#9a9a94;--line:#33332f;--accent:#f97316;--accent-text:#1b1b1a;--ok:#4ade80;
--err:#f87171;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:13px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text",sans-serif;padding:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:12px;margin-bottom:10px}
h2{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);
margin:0 0 8px;font-weight:600}
.row{display:flex;gap:8px;align-items:center}.grow{flex:1}
button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--text);
border-radius:7px;padding:7px 11px;cursor:pointer}
button:hover{border-color:var(--muted)}button:disabled{opacity:.5;cursor:default}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-text);
font-weight:600}
#status{font-size:12px;color:var(--muted);min-height:18px}
#status.err{color:var(--err)}#status.ok{color:var(--ok)}
.dot{width:8px;height:8px;border-radius:50%;background:var(--line);display:inline-block}
.dot.on{background:var(--ok)}
textarea,select,input[type=text]{width:100%;font:inherit;color:var(--text);
background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:7px}
#opener{font-size:15px;min-height:64px;resize:vertical}
#thumbs{display:flex;gap:4px;overflow-x:auto;margin-top:8px}
#thumbs img{height:80px;border-radius:4px;border:1px solid var(--line)}
label{display:block;margin:8px 0 3px;color:var(--muted);font-size:12px}
label span{float:right;color:var(--text);font-variant-numeric:tabular-nums}
input[type=range]{width:100%;accent-color:var(--accent)}
#examples{min-height:110px;font-size:12px}
#history div{padding:5px 0;border-top:1px solid var(--line);cursor:pointer;font-size:12px}
#history div:first-child{border-top:0}#history div:hover{color:var(--accent)}
.hint{font-size:11px;color:var(--muted);margin-top:4px}
</style></head><body>

<div class="card">
  <div class="row" style="margin-bottom:8px">
    <button id="hk" class="grow" onclick="toggleHotkey()"><span id="hkdot" class="dot"></span>
      &nbsp;<span id="hklabel">Start hotkey</span></button>
    <button class="primary grow" id="cap" onclick="run(true)">Capture now</button>
  </div>
  <label style="display:flex;gap:6px;align-items:center;color:var(--text);margin:0 0 8px">
    <input type="checkbox" id="auto_put" onchange="saveSettings()">
    <b>Auto mode</b>: capture, write and put it in Hinge. You only tap Send Like.</label>
  <div id="status">Starting…</div>
</div>

<div class="card">
  <h2>Opener</h2>
  <textarea id="opener" placeholder="Your opener appears here. Edit it freely."></textarea>
  <div class="row" style="margin-top:8px">
    <button class="grow" onclick="copyOpener()">Copy</button>
    <button class="grow" id="regen" onclick="run(false)" disabled>Regenerate</button>
  </div>
  <button class="primary" id="put" style="width:100%;margin-top:8px" onclick="putInHinge()">
    Put in Hinge</button>
  <div class="hint">Put in Hinge taps a random ♥ visible on screen (or uses a comment box you
    already opened), then types the opener. It never taps Send Like. Regenerate reuses the
    same screenshots, so it doesn't scroll again.</div>
  <div id="thumbs"></div>
</div>

<div class="card">
  <h2>Settings</h2>
  <label>Model</label><select id="model" onchange="saveSettings()"></select>
  <label>Language</label>
  <select id="language" onchange="saveSettings()">
    <option value="auto">Auto: Dutch if her answers are Dutch</option>
    <option value="english">Always English</option>
    <option value="dutch">Always Dutch</option>
  </select>
  <label>Creativity <span id="tempv"></span></label>
  <input type="range" id="temperature" min="0.1" max="1.5" step="0.05" oninput="saveSettings()">
  <label>Max screenshots <span id="shotsv"></span></label>
  <input type="range" id="max_shots" min="1" max="8" step="1" oninput="saveSettings()">
  <label>Scroll pause <span id="pausev"></span></label>
  <input type="range" id="scroll_pause" min="0.4" max="3" step="0.1" oninput="saveSettings()">
  <label>Extra instructions</label>
  <input type="text" id="extra" placeholder="e.g. playful, no questions, mention food"
    onchange="saveSettings()">
  <label style="display:flex;gap:6px;align-items:center;color:var(--text)">
    <input type="checkbox" id="human_typing" onchange="saveSettings()"> Type letter by letter</label>
  <label>Typing time <span id="speedv"></span></label>
  <input type="range" id="type_secs" min="0.2" max="20" step="0.1" oninput="saveSettings()">
  <label>Typos <span id="typov"></span></label>
  <input type="range" id="typo_rate" min="0" max="0.12" step="0.01" oninput="saveSettings()">
</div>

<div class="card">
  <h2>My openers (style examples)</h2>
  <textarea id="examples" placeholder="One opener per line"></textarea>
  <div class="row" style="margin-top:8px"><span id="excount" class="grow hint"></span>
    <button onclick="saveExamples()">Save</button></div>
</div>

<div class="card"><h2>History</h2><div id="history" class="hint">Nothing yet.</div></div>

<script>
const $ = id => document.getElementById(id);
let history = [];
function setStatus(msg, kind){ const s=$('status'); s.textContent=msg; s.className=kind||''; }
function busy(on){ $('cap').disabled=on; $('regen').disabled=on||!$('thumbs').children.length; }
function labels(){ $('tempv').textContent=(+$('temperature').value).toFixed(2);
  $('shotsv').textContent=$('max_shots').value; $('pausev').textContent=(+$('scroll_pause').value).toFixed(1)+'s';
  $('typov').textContent = $('human_typing').checked ? Math.round($('typo_rate').value*100)+'% of letters' : 'off';
  $('typo_rate').disabled = !$('human_typing').checked;
  $('speedv').textContent = $('human_typing').checked ? '~'+(+$('type_secs').value).toFixed(1)+' s per line' : 'instant';
  $('type_secs').disabled = !$('human_typing').checked; }
function countExamples(){ const n=$('examples').value.split('\n')
  .filter(l=>l.trim() && !l.trim().startsWith('#') && !l.trim().startsWith('PLACEHOLDER')).length;
  $('excount').textContent = n ? n+' opener'+(n>1?'s':'') : 'No openers yet: lines will sound generic'; }
function setHotkey(on, key){ $('hkdot').className='dot'+(on?' on':'');
  $('hklabel').textContent = on ? 'Hotkey on ('+key+')' : 'Start hotkey'; }

async function init(){
  const s = await pywebview.api.get_state();
  const sel=$('model'); sel.innerHTML='';
  const models = s.models.includes(s.settings.model) ? s.models : [s.settings.model, ...s.models];
  for (const m of models){ const o=document.createElement('option'); o.value=o.textContent=m; sel.appendChild(o); }
  sel.value=s.settings.model;
  for (const k of ['temperature','max_shots','scroll_pause','extra','typo_rate','type_secs','language']) $(k).value=s.settings[k];
  $('human_typing').checked = s.settings.human_typing;
  $('auto_put').checked = s.settings.auto_put;
  $('examples').value=s.examples; $('examples').oninput=countExamples; countExamples();
  labels(); setHotkey(s.hotkey_on, s.hotkey_label);
  setStatus(s.status, s.status_kind);
}
window.addEventListener('pywebviewready', init);

async function saveSettings(){ labels();
  await pywebview.api.save_settings({model:$('model').value, temperature:+$('temperature').value,
    max_shots:+$('max_shots').value, scroll_pause:+$('scroll_pause').value, extra:$('extra').value,
    human_typing:$('human_typing').checked, typo_rate:+$('typo_rate').value,
    type_secs:+$('type_secs').value, language:$('language').value,
    auto_put:$('auto_put').checked}); }
async function saveExamples(){ await pywebview.api.save_examples($('examples').value);
  setStatus('Style examples saved.', 'ok'); }
async function toggleHotkey(){ const r=await pywebview.api.toggle_hotkey();
  setHotkey(r.on, r.label); if (r.error) setStatus(r.error,'err'); }
async function run(fresh){ busy(true); setStatus(fresh?'Capturing…':'Regenerating…');
  showResult(await pywebview.api.generate(fresh)); }
function showResult(r){
  busy(false);
  if (r.error){ setStatus(r.error,'err'); return; }
  $('opener').value=r.opener;
  $('thumbs').innerHTML=r.thumbs.map(t=>'<img src="'+t+'">').join('');
  $('regen').disabled=false;
  if (r.auto) setStatus(r.auto, r.auto_ok ? 'ok' : 'err');
  else setStatus('Copied to clipboard · '+r.shots+' screenshot(s) · '+r.secs+'s. Review and send it yourself.','ok');
  history.unshift(r.opener); history=history.slice(0,10);
  $('history').innerHTML=''; history.forEach(h=>{ const d=document.createElement('div');
    d.textContent=h; d.title='Click to copy'; d.onclick=()=>{ $('opener').value=h; copyOpener(); };
    $('history').appendChild(d); });
}
async function putInHinge(){ $('put').disabled=true; setStatus('Typing into Hinge…');
  const r=await pywebview.api.put_in_hinge($('opener').value); $('put').disabled=false;
  r.error ? setStatus(r.error,'err') : setStatus(r.ok,'ok'); }
async function copyOpener(){ await pywebview.api.copy($('opener').value); setStatus('Copied to clipboard.','ok'); }
</script></body></html>"""


class Api:
    def __init__(self):
        self._window = None
        self._listener = None
        self.status, self.status_kind = "Ready.", "ok"

    def _push(self, js):
        if self._window:
            self._window.evaluate_js(js)

    def _log(self, msg):
        self._push(f"setStatus({json.dumps(msg)})")

    def get_state(self):
        return {"settings": SETTINGS, "models": list_models(), "examples": read_examples_text(),
                "hotkey_on": self._listener is not None, "hotkey_label": hotkey_label(),
                "status": self.status, "status_kind": self.status_kind}

    def save_settings(self, s):
        SETTINGS.update({k: s[k] for k in DEFAULTS if k in s})
        save_settings()

    def save_examples(self, text):
        STYLE_FILE.write_text(text.rstrip() + "\n")

    def copy(self, text):
        subprocess.run("pbcopy", input=text, text=True)

    def put_in_hinge(self, text):
        subprocess.run("pbcopy", input=text, text=True)  # keep the clipboard in sync as a fallback
        if not _busy.acquire(blocking=False):
            return {"error": "Already working on one, hang on."}
        try:
            note = put_in_hinge(text)
        except SetupError as e:
            return {"error": str(e)}
        except subprocess.CalledProcessError as e:
            return {"error": f"adb error: {e.stderr.decode().strip() or e}"}
        finally:
            _busy.release()
        return {"ok": f"{note} Typed it in. Check it in Hinge and tap Send Like yourself."}

    def generate(self, fresh):
        return self._auto_put(generate(new_capture=fresh, log=self._log))

    def _auto_put(self, result):
        """Auto mode: put the new line straight into Hinge, so only Send Like is left."""
        if "error" in result or not SETTINGS["auto_put"]:
            return result
        self._log("Putting it in Hinge…")
        put = self.put_in_hinge(result["opener"])
        result["auto"] = put.get("ok") or put.get("error")
        result["auto_ok"] = "ok" in put
        return result

    def toggle_hotkey(self):
        if self._listener:
            self._listener.stop()
            self._listener = None
            return {"on": False, "label": hotkey_label()}
        try:
            self._listener = keyboard.GlobalHotKeys({HOTKEY: self._on_hotkey})
            self._listener.start()
        except Exception as e:  # e.g. macOS hasn't granted Accessibility yet
            self._listener = None
            return {"on": False, "label": hotkey_label(), "error": f"Hotkey failed: {e}"}
        if getattr(self._listener, "IS_TRUSTED", True) is False:
            return {"on": True, "label": hotkey_label(),
                    "error": "Hotkey is on, but macOS is blocking it. Allow your terminal in System "
                             "Settings → Privacy & Security → Accessibility, then restart it."}
        return {"on": True, "label": hotkey_label()}

    def _on_hotkey(self):
        def work():
            self._push("busy(true)")
            self._push(f"showResult({json.dumps(self._auto_put(generate(log=self._log)))})")
        threading.Thread(target=work, daemon=True).start()


def hotkey_label():
    names = {"<ctrl>": "⌃", "<alt>": "⌥", "<cmd>": "⌘", "<shift>": "⇧"}
    return "".join(names.get(p, p.upper()) for p in HOTKEY.split("+"))


def run_gui():
    import webview

    api = Api()
    try:
        connect()
        ensure_ollama()
    except SetupError as e:
        api.status, api.status_kind = str(e), "err"
    api._window = webview.create_window("hinge-opener", html=HTML, js_api=api,
                                       width=440, height=860, min_size=(380, 600))
    webview.start()
    if api._listener:
        api._listener.stop()


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_cli(once=True)
    elif "--cli" in sys.argv:
        run_cli(once=False)
    else:
        run_gui()
