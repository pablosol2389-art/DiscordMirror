"""Discord Mirror — Unified Windows Desktop & Tray App with Concurrent 3-AI Squad & Calibrated Dual-Critic Gate.
Keep this file in the same folder as discord_screen_log.py.
"""
import concurrent.futures
import ctypes
from ctypes import wintypes
import datetime
import json
import os
import queue
import random
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.request
import winreg
from collections import deque

import mss
from PIL import Image, ImageDraw
from rapidfuzz import fuzz

try:
    import pystray
    HAS_TRAY = True
except Exception:
    pystray = None
    HAS_TRAY = False

import discord_screen_log as ocr

APP_NAME = "Discord Mirror"
APP_VERSION = "1.17"
OLLAMA_BASE = "http://localhost:11434"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "DiscordMirror")
CONFIG_PATH = os.path.join(CONFIG_DIR, "settings.json")

# Three concurrent conversational squad bots (all upgraded to 1B–1.5B so they actually understand context & answer questions)
# + 2 independent harsh Critics (Sage = qwen2.5:3b heavyweight judge + Vigil = cross-model second opinion)
CHAT_BOTS = [
    {
        "name": "Vex",
        "model": "qwen2.5:1.5b",
        "size_label": "~986 MB",
        "role": "Sharp Skeptic",
        "style": "dry humor, quick-witted, playfully skeptical; gives blunt, specific first-person takes",
        "timer_range": (15.0, 24.0),
        "moves": [
            "answer directly with a dry, specific opinion in first person",
            "playfully challenge one assumption in what was just said",
            "react with dry humor and a concrete detail",
            "give a quick, blunt take instead of small talk",
        ],
        "examples": (
            "You: do you guys like soup\n"
            "Vex: only if it's loaded potato, broth soup is just hot salty water.\n"
            "You: i barely slept last night\n"
            "Vex: 'just one more episode' at 1am again?"
        ),
        "color": "#8ea1ff",
    },
    {
        "name": "Nova",
        "model": "llama3.2:1b",
        "size_label": "~1.3 GB",
        "role": "Wildcard Ideator",
        "style": "upbeat, spontaneous, creative; brings specific food/life hot takes and weird comparisons",
        "timer_range": (19.0, 30.0),
        "moves": [
            "drop a concrete, punchy hot take answering the latest message",
            "make a funny, specific comparison tied directly to the topic",
            "share a quick personal preference with chaotic energy",
            "riff directly on the exact topic being discussed",
        ],
        "examples": (
            "You: do you guys like soup\n"
            "Nova: tomato soup with a grilled cheese dip is top tier.\n"
            "You: idk what to eat\n"
            "Nova: pancakes at 9pm are undefeated."
        ),
        "color": "#57f287",
    },
    {
        "name": "Atlas",
        "model": "gemma3:1b",
        "size_label": "~815 MB",
        "role": "Chill Anchor",
        "style": "laid-back, warm, grounded; gives relatable first-person answers in casual lowercase Discord style",
        "timer_range": (17.0, 27.0),
        "moves": [
            "share a chill first-person reaction tied directly to the topic",
            "give a relatable personal take and ask a quick follow-up",
            "keep it grounded with a specific everyday detail",
            "respond naturally in first person without greeting roll-calls",
        ],
        "examples": (
            "You: do you guys like soup\n"
            "Atlas: ramen and chicken noodle carry me all winter tbh.\n"
            "Vex: why do weekends last 4 hours\n"
            "Atlas: sunday hits way too fast, you get to chill at least?"
        ),
        "color": "#fee75c",
    },
]

CRITIC_BOTS = [
    {
        "name": "Sage",
        "model": "qwen2.5:3b",
        "size_label": "~1.9 GB",
        "role": "Primary Ruthless Critic",
        "style": "3B ruthless human-likeness, topic-relevance & anti-filler interrogator",
        "moves": [],
        "examples": "",
        "color": "#ff73fa",
        "is_critic": True,
    },
    {
        "name": "Vigil",
        "model": "llama3.2:1b",
        "alt_model": "qwen2.5:1.5b",  # Used when Nova (llama3.2:1b) speaks so Vigil never grades its own weights
        "size_label": "Cross-Model",
        "role": "2nd-Opinion Interrogator",
        "style": "cross-model second critic catching robotic phrasing, dodged questions & fake filler",
        "moves": [],
        "examples": "",
        "color": "#00d4ff",
        "is_critic": True,
    },
]

# All unique models tracked in RAM telemetry, sidebar pills, Model Health cards, and GN/GM lifecycle
BOTS = [*CHAT_BOTS, *CRITIC_BOTS]
UNIQUE_PULL_MODELS = [
    ("Vex", "qwen2.5:1.5b", "~986 MB"),
    ("Nova", "llama3.2:1b", "~1.3 GB"),
    ("Atlas", "gemma3:1b", "~815 MB"),
    ("Sage", "qwen2.5:3b", "~1.9 GB"),
]

CRITIC_MIN_AVG_SCORE = 7.8   # Target bar across Sage (3B) + cross-model Vigil during timer workshopping
CRITIC_MIN_AXIS_SCORE = 7    # Target floor per axis during timer workshopping (fatal defects clamp <= 4.0)

STOP_TOKENS = [
    "<|im_end|>",
    "<|im_start|>",
    "<|user|>",
    "<|assistant|>",
    "<|system|>",
    "<end_of_turn>",
    "<start_of_turn>",
    "<|eot_id|>",
    "<|start_header_id|>",
    "</s>",
    "<|endoftext|>",
    "\nYou:",
    "\nVex:",
    "\nNova:",
    "\nAtlas:",
    "\nSage:",
    "\nVigil:",
    "\nUser:",
    "\nHuman:",
    "\n1.",
    "\n2.",
    "\n-",
    "</transcript>",
    "</chat_history>",
]

PROMPT_LEAK_PREFIXES = (
    "you are vex",
    "you are nova",
    "you are atlas",
    "you are sage",
    "you are vigil",
    "you are tinyllama",
    "you are qwen",
    "you are gemma",
    "you are llama",
    "you are smollm",
    "you are a ",
    "you are an ",
    "receive the chat",
    "as an ai",
    "system:",
    "[system",
    "[insert",
    "sure, here",
    "sure! here",
    "here is ",
    "here's a ",
    "here are ",
    "i'm excited about experimenting",
    "let's give it a try",
    "just to add something",
    "option 1",
    "1.",
    "2.",
)

META_LEAK_SUBSTRINGS = (
    "users' response",
    "user's response",
    "the user's response",
    "for the user",
    "as an ai",
    "language model",
    "let's give it a try:",
    "excited about experimenting",
    "combine these phrases",
    "popular discord emojis",
    "reciting instructions",
    "original reply as",
    "personality:",
    "hangout forward",
    "playfully challenge",
    "great fit for our chat",
    "fit for our chat",
    "casual, playful response",
    "playful response is",
    "vex's response",
    "nova's response",
    "atlas's response",
    "sage's response",
    "vigil's response",
    "critic",
    "candidate reply",
    "insert name",
    "on discord chat",
    "chatty bot",
    "ai bot",
    "chatbot",
    "hearing good things about",
    "chatting as usual",
)

# Blocks placeholders like [Insert Name], stage directions like (Typing), corporate filler, and bot tells
BRACKET_OR_ROLEPLAY_RE = re.compile(
    r"\[[^\]]*\]|\(\s*(?:typing|laughs|sighs|smiles|chuckles|pause|beat|bot|ai|irl|ooc)\s*\)",
    re.IGNORECASE,
)

AI_CLICHE_REGEX = re.compile(
    r"\b(delve|tapestry|moreover|furthermore|intriguing|fascinating|unpack|"
    r"nuanced|testament|crucial|importantly|in conclusion|on the other hand|"
    r"it is worth|it's worth|as an ai|language model|valid point|great point|"
    r"sounds like a|classic move|vibe check|at the end of the day|to be fair|"
    r"hearing good things|happy to help|thanks for sharing|nice to meet|"
    r"chatting as usual|chatty bot|on discord chat|is typing|are typing)\b|[—;•]",
    re.IGNORECASE,
)

GREETING_ONLY_RE = re.compile(
    r"^(?:hi|hey|hello|yo|sup|hiya|heya|aye|ayee|yoo+|broo+|hey\s+ya|what'?s\s+up|how'?s\s+it\s+going)"
    r"(?:[\s,!?.]+(?:vex|nova|atlas|guys|everyone|everybody|all|bro|broo+|man|dude|folks|chatty\s+bot))*[\s!?.]*$",
    re.IGNORECASE,
)

QUESTION_LEAD_RE = re.compile(
    r"^(?:do\s+you|does|did|have\s+you|has|what|why|how|who|when|where|which|is|are|was|were|can|could|would|should|anyone|anybody)\b",
    re.IGNORECASE,
)

OVERUSED_OPENERS = {
    "bro", "broo", "fr", "tbh", "honestly", "lowkey", "highkey", "nah", "wait",
    "yeah", "yep", "true", "facts", "literally", "okay", "ok", "well", "so", "aye", "hey", "hi",
}

DANGLING_END_WORDS = {
    "a", "an", "the", "and", "or", "but", "so", "yet", "nor", "for", "to", "of",
    "in", "on", "at", "by", "with", "from", "into", "onto", "upon", "about", "as",
    "is", "are", "was", "were", "be", "been", "being", "am",
    "have", "has", "had", "do", "does", "did",
    "will", "would", "shall", "should", "can", "could", "may", "might", "must",
    "that", "which", "who", "whom", "whose", "where", "when", "why", "how",
    "if", "unless", "until", "while", "although", "though", "because", "since",
    "my", "your", "his", "her", "its", "our", "their", "this", "these", "those",
    "very", "really", "quite", "pretty", "super", "too", "also", "just", "even",
    "i'm", "im", "you're", "youre", "he's", "she's", "it's", "we're", "they're",
    "don't", "dont", "can't", "cant", "won't", "wont", "didn't", "doesn't", "isn't",
    "aren't", "wasn't", "weren't", "wouldn't", "couldn't", "shouldn't",
}

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "to", "of",
    "in", "on", "for", "with", "at", "by", "it", "this", "that", "i", "you", "we",
    "they", "he", "she", "my", "your", "our", "so", "just", "like", "what", "how",
    "hey", "hi", "hello", "everyone", "everybody", "guys", "all", "up", "doing",
}


def _content_signature(text: str) -> str:
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    filtered = [w for w in words if w not in STOPWORDS]
    return " ".join(filtered if filtered else words)


def _extract_ngrams(text: str, n: int = 3, content_only: bool = False) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    if content_only:
        words = [w for w in words if w not in STOPWORDS]
    if len(words) < n:
        return set()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def is_valid_chat_text(text: str) -> bool:
    """Return True if text is a real chat message and not a placeholder, list, or prompt leak."""
    s = (text or "").strip()
    if not s:
        return False
    if BRACKET_OR_ROLEPLAY_RE.search(s):
        return False
    if ocr.is_ignored_placeholder(s) or ocr.is_noise(s):
        return False
    low = s.lower()
    if any(low.startswith(pref) for pref in PROMPT_LEAK_PREFIXES):
        return False
    if any(sub in low for sub in META_LEAK_SUBSTRINGS):
        return False
    if re.match(r"^(?:\d+[.)]|[-*•])\s+", s) or re.search(r"\n\s*(?:\d+[.)]|[-*•])\s+", s):
        return False
    return True


DEFAULT_SETTINGS = {
    "auto_crop": True,
    "margins": [312, 82, 244, 78],
    "auto_chat": True,
    "require_user_start": False,
    "period_sec": 22,
    "max_ai_chain": 0,
    "sleep_enabled": True,
    "sleep_start": 23,
    "sleep_margin_min": 10,
    "sleep_hours": 9,
    "minimize_to_tray": True,
    "notify_events": True,
}


def load_settings():
    cfg = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            cfg.update(saved)
    except Exception:
        pass
    return cfg


def save_settings(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def configure_ollama_multi_model_env():
    """Ensure Ollama is configured to keep all models loaded & running simultaneously."""
    desired = {
        "OLLAMA_MAX_LOADED_MODELS": "5",
        "OLLAMA_NUM_PARALLEL": "5",
        "OLLAMA_KEEP_ALIVE": "-1",
    }
    for k, v in desired.items():
        os.environ[k] = v
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Environment",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            for k, v in desired.items():
                winreg.SetValueEx(key, k, 0, winreg.REG_SZ, v)
    except Exception:
        pass


def get_startup_enabled():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except Exception:
        return False


def set_startup_enabled(enable: bool):
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enable:
                exe = sys.executable
                if getattr(sys, "frozen", False):
                    cmd = f'"{exe}"'
                else:
                    script = os.path.abspath(__file__)
                    cmd = f'"{exe}" "{script}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def ollama_bin():
    found = shutil.which("ollama")
    if found:
        return found
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Ollama", "ollama.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def ollama_reachable():
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_running_models_map():
    """Return dict of {model_name: ram_mb} for models currently loaded in Ollama memory (/api/ps)."""
    running = {}
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE}/api/ps", timeout=3) as resp:
            data = json.load(resp)
        for item in data.get("models", []):
            name = item.get("name") or item.get("model") or ""
            size_bytes = item.get("size", 0) or 0
            ram_mb = int(round(size_bytes / (1024 * 1024))) if size_bytes else 0
            if name:
                running[name] = ram_mb
    except Exception:
        pass
    return running


def hwnd_scale(hwnd):
    try:
        dpi = ocr.user32.GetDpiForWindow(hwnd)
        return (dpi / 96.0) if dpi else 1.0
    except Exception:
        return 1.0


def clean_discord_channel_name(raw_title: str) -> str:
    t = (raw_title or "").strip()
    for suffix in (" - Discord", " - Google Chrome", " - Microsoft Edge", " - Mozilla Firefox", " - Brave"):
        if t.endswith(suffix):
            t = t[: -len(suffix)].strip()
    if t.endswith(" - Discord"):
        t = t[: -len(" - Discord")].strip()
    return t or "discord-general"


def build_tray_image(color_hex="#5865f2"):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill="#2b2d31", outline=color_hex, width=4)
    draw.rounded_rectangle((15, 18, 49, 40), radius=8, fill="#5865f2")
    draw.polygon([(22, 40), (30, 40), (20, 48)], fill="#5865f2")
    draw.ellipse((42, 42, 58, 58), fill=color_hex, outline="#2b2d31", width=2)
    return img


class DiscordMirrorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.ui_queue = queue.Queue()
        self.timeline_lock = threading.Lock()

        self.timelines = {}
        self.last_ai_speaker = {}
        self.ai_turns_since_human = {}
        self.conversation_started = {}
        self.activity_log = deque(maxlen=220)

        self.default_channel = "squad-lounge"
        self.current_channel = self.default_channel
        self.timelines[self.default_channel] = deque(maxlen=160)

        self.discord_connected = False
        self.discord_channel_label = "Not detected"
        self.last_ocr_error_ts = 0.0

        now_init = time.time()
        self.bot_busy = {b["name"]: False for b in CHAT_BOTS}
        self.bot_busy_since = {b["name"]: 0.0 for b in CHAT_BOTS}
        self.bot_next_due = {
            "Vex": now_init + 3.0,
            "Nova": now_init + 7.0,
            "Atlas": now_init + 11.0,
        }
        self.bot_break_until = {b["name"]: 0.0 for b in CHAT_BOTS}
        self.channel_epoch = {self.default_channel: 1}
        self.ingested_message_keys = {}
        self.ingested_message_order = {}
        self.bot_staged = {b["name"]: None for b in CHAT_BOTS}
        self.bot_workshop_attempted_epoch = {b["name"]: -1 for b in CHAT_BOTS}
        self.squad_executor = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="SquadBot")

        self.models_ready = False
        self.setup_running = False
        self.ollama_status = "Checking engine..."
        self.ollama_online = False
        self.last_ps_poll = 0.0

        self.last_message_ts = {self.default_channel: now_init}

        self.cycle_date_key = None
        self.shutdown_margin_sec = 0
        self.wakeup_margin_sec = 0
        self.shutdown_phase = False
        self.wakeup_phase = False
        self.manual_shutdown_test = False
        self.manual_wakeup_test = False
        self.signed_off_models = set()
        self.woken_up_models = set()
        self.last_phase_msg_ts = 0.0

        self.model_stats = {
            b["model"]: {
                "installed": False,
                "resident": False,
                "ram_mb": 0,
                "status": "Queued",
                "progress_pct": 0,
                "turns": 0,
                "total_latency": 0.0,
                "avg_latency": 0.0,
                "last_tps": 0.0,
                "last_active": "Never",
                "note": "Waiting for engine check",
            }
            for b in BOTS
        }

        self.tray_icon = None
        self.tray_color = "#fee75c"
        self.active_tab = "chat"

        configure_ollama_multi_model_env()
        self._refresh_daily_schedule()
        self._setup_window()
        self._build_menubar()
        self._build_layout()
        self._start_tray()

        tess_path = getattr(ocr, "TESSERACT_CMD", None) or getattr(getattr(ocr.pytesseract, "pytesseract", ocr.pytesseract), "tesseract_cmd", "")
        self.log_event(f"Application started (v{APP_VERSION}). Tesseract OCR path: {tess_path}")
        if not os.path.exists(tess_path) and not shutil.which(tess_path):
            self.log_event("WARNING: Tesseract OCR binary not found at expected path; Discord OCR may fail.")

        self.trigger_model_sync()
        threading.Thread(target=self._capture_loop, daemon=True).start()
        self._tick()

    def _get_self_window_rect(self):
        try:
            if self.root.state() == "withdrawn" or self.root.state() == "iconic":
                return None
            x = self.root.winfo_rootx()
            y = self.root.winfo_rooty()
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            if w > 50 and h > 50:
                return (x - 8, y - 32, x + w + 8, y + h + 8)
        except Exception:
            pass
        return None

    def _any_chat_bot_busy(self):
        return any(self.bot_busy.values())

    def _compute_next_interval_for_bot(self, bot: dict) -> float:
        lo, hi = bot.get("timer_range", (16.0, 26.0))
        scale = max(0.35, float(self.settings.get("period_sec", 22)) / 22.0)
        return random.uniform(lo * scale, hi * scale)

    # -------------------- Daily 11 PM ('gn') & 8 AM ('gm') Schedule (+/- 10 Min Margin) --------------------
    def _refresh_daily_schedule(self):
        now = datetime.datetime.now()
        wake_hour = (int(self.settings.get("sleep_start", 23)) + int(self.settings.get("sleep_hours", 9))) % 24
        anchor_hour = (wake_hour + 3) % 24
        cycle_day = now.date() if now.hour >= anchor_hour else (now.date() - datetime.timedelta(days=1))
        key = cycle_day.isoformat()
        if key != self.cycle_date_key:
            self.cycle_date_key = key
            margin_sec = int(self.settings.get("sleep_margin_min", 10)) * 60
            self.shutdown_margin_sec = random.randint(-margin_sec, margin_sec) if margin_sec > 0 else 0
            self.wakeup_margin_sec = random.randint(-margin_sec, margin_sec) if margin_sec > 0 else 0
            self.shutdown_phase = False
            self.wakeup_phase = False
            self.manual_shutdown_test = False
            self.manual_wakeup_test = False
            self.signed_off_models.clear()
            self.woken_up_models.clear()
            for bot in BOTS:
                st = self.model_stats.get(bot["model"])
                if st and st["installed"] and ("Signed off" in st["status"] or "Online (gm)" in st["status"]):
                    st["status"] = "Running in RAM (Live)" if st["resident"] else "Installed (Warming)"
                    st["note"] = "Ready for today's schedule"

    def _schedule_phase_state(self):
        self._refresh_daily_schedule()

        if self.manual_shutdown_test:
            if len(self.signed_off_models) >= len(BOTS):
                self.manual_shutdown_test = False
                self.shutdown_phase = False
                return "active", 0
            return "shutdown", 300

        if self.manual_wakeup_test:
            if len(self.woken_up_models) >= len(BOTS):
                self.manual_wakeup_test = False
                self.wakeup_phase = False
                return "active", 0
            return "wakeup", 300

        if not self.settings.get("sleep_enabled", True):
            return "active", 0

        now = datetime.datetime.now()
        sleep_hour = int(self.settings.get("sleep_start", 23))
        sleep_hours = int(self.settings.get("sleep_hours", 9))
        wake_hour = (sleep_hour + sleep_hours) % 24
        anchor_hour = (wake_hour + 3) % 24
        cycle_day = now.date() if now.hour >= anchor_hour else (now.date() - datetime.timedelta(days=1))

        base_shutdown = datetime.datetime.combine(cycle_day, datetime.time(hour=sleep_hour, minute=0))
        if sleep_hour < anchor_hour:
            base_shutdown += datetime.timedelta(days=1)

        margin_window = max(60, int(self.settings.get("sleep_margin_min", 10)) * 60)

        shutdown_start = base_shutdown + datetime.timedelta(seconds=self.shutdown_margin_sec)
        shutdown_deadline = shutdown_start + datetime.timedelta(seconds=margin_window)

        base_wake = base_shutdown + datetime.timedelta(hours=sleep_hours)
        wakeup_start = base_wake + datetime.timedelta(seconds=self.wakeup_margin_sec)
        wakeup_deadline = wakeup_start + datetime.timedelta(seconds=margin_window)

        if now < shutdown_start:
            return "active", 0
        if now < wakeup_start:
            if now < shutdown_deadline and len(self.signed_off_models) < len(BOTS):
                return "shutdown", max(0, int((shutdown_deadline - now).total_seconds()))
            return "asleep", 0
        if now < wakeup_deadline and len(self.woken_up_models) < len(BOTS):
            return "wakeup", max(0, int((wakeup_deadline - now).total_seconds()))
        return "active", 0

    def trigger_shutdown_test(self):
        if not self.models_ready:
            messagebox.showinfo(APP_NAME, "Models are still installing or warming up.")
            return
        self.signed_off_models.clear()
        self.manual_wakeup_test = False
        self.manual_shutdown_test = True
        self.shutdown_phase = True
        self.last_phase_msg_ts = 0.0
        self.log_event("Started 11 PM goodnight shutdown preview — Vex, Nova, and Atlas will say gn and unload.")

    def trigger_wakeup_test(self):
        if not self.models_ready:
            messagebox.showinfo(APP_NAME, "Models are still installing or warming up.")
            return
        self.woken_up_models.clear()
        self.manual_shutdown_test = False
        self.manual_wakeup_test = True
        self.wakeup_phase = True
        self.last_phase_msg_ts = 0.0
        self.log_event("Started 8 AM good morning check-in preview — Vex, Nova, and Atlas will reload & say gm.")

    # -------------------- UI Setup --------------------
    def _setup_window(self):
        self.root.title(f"{APP_NAME} — Concurrent AI Squad (Vex, Nova, Atlas + Sage 3B & Vigil Critics)")
        self.root.geometry("950x695")
        self.root.minsize(780, 560)
        self.root.configure(bg="#313338")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close_button)

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Mirror.Horizontal.TProgressbar",
            troughcolor="#1e1f22",
            background="#5865f2",
            bordercolor="#1e1f22",
            lightcolor="#5865f2",
            darkcolor="#5865f2",
        )

    def _build_menubar(self):
        menubar = tk.Menu(self.root, bg="#2b2d31", fg="#dbdee1", activebackground="#5865f2")

        file_menu = tk.Menu(menubar, tearoff=0, bg="#2b2d31", fg="#dbdee1")
        file_menu.add_command(label="Hide to System Tray (Background)", command=self.hide_to_tray)
        file_menu.add_separator()
        file_menu.add_command(label="Exit Completely", command=self.quit_app)
        menubar.add_cascade(label="File", menu=file_menu)

        models_menu = tk.Menu(menubar, tearoff=0, bg="#2b2d31", fg="#dbdee1")
        models_menu.add_command(label="View Model Telemetry Dashboard", command=lambda: self.switch_tab("models"))
        models_menu.add_command(label="Load / Verify All Models in RAM Now", command=self.trigger_model_sync)
        models_menu.add_command(label="Run Simultaneous Ping Across All 3 Chat AIs", command=self.run_health_check_all)
        models_menu.add_separator()
        models_menu.add_command(label="Trigger Next AI Turn Now", command=self.trigger_next_turn)
        models_menu.add_command(label="Fire All 3 AIs Simultaneously (Round-Table)", command=self.trigger_roundtable)
        models_menu.add_command(label="Test 8 AM Good Morning Sign-In (gm)", command=self.trigger_wakeup_test)
        models_menu.add_command(label="Test 11 PM Goodnight Sign-Off (gn)", command=self.trigger_shutdown_test)
        models_menu.add_command(label="Clear Chat History", command=self.clear_ai_chat)
        menubar.add_cascade(label="AI Squad", menu=models_menu)

        capture_menu = tk.Menu(menubar, tearoff=0, bg="#2b2d31", fg="#dbdee1")
        capture_menu.add_command(label="Select Discord Capture Box...", command=self.select_area)
        capture_menu.add_command(label="Test Discord OCR Capture Now", command=self.test_discord_capture_now)
        capture_menu.add_command(label="Reset Capture Box to Default", command=self.reset_area)
        capture_menu.add_separator()
        capture_menu.add_command(label="Open Settings...", command=lambda: self.switch_tab("settings"))
        menubar.add_cascade(label="Capture", menu=capture_menu)

        help_menu = tk.Menu(menubar, tearoff=0, bg="#2b2d31", fg="#dbdee1")
        help_menu.add_command(label="About Discord Mirror", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.config(menu=menubar)

    def _build_layout(self):
        shell = tk.Frame(self.root, bg="#1e1f22")
        shell.pack(fill="both", expand=True)

        nav = tk.Frame(shell, bg="#1e1f22", width=196)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)

        brand = tk.Frame(nav, bg="#1e1f22", pady=14, padx=12)
        brand.pack(fill="x")
        tk.Label(
            brand, text="DISCORD MIRROR", bg="#1e1f22", fg="#ffffff",
            font=("Segoe UI", 10, "bold"), anchor="w"
        ).pack(fill="x")
        tk.Label(
            brand, text="Vex • Nova • Atlas + 2 Critics", bg="#1e1f22", fg="#949ba4",
            font=("Segoe UI", 8), anchor="w"
        ).pack(fill="x")

        tk.Frame(nav, bg="#2b2d31", height=1).pack(fill="x", padx=10, pady=(0, 8))

        self.nav_buttons = {}
        nav_items = [
            ("chat", "Live Chat & Debate"),
            ("models", "Model Health & RAM"),
            ("settings", "Capture & Background"),
        ]
        for key, label in nav_items:
            btn = tk.Button(
                nav, text=f"  {label}", anchor="w", bd=0, padx=10, pady=9,
                font=("Segoe UI", 9, "bold"), cursor="hand2",
                command=lambda k=key: self.switch_tab(k),
            )
            btn.pack(fill="x", padx=8, pady=2)
            self.nav_buttons[key] = btn

        tk.Frame(nav, bg="#2b2d31", height=1).pack(fill="x", padx=10, pady=10)
        tk.Label(
            nav, text="LOCAL AI SQUAD", bg="#1e1f22", fg="#949ba4",
            font=("Segoe UI", 8, "bold"), anchor="w", padx=12
        ).pack(fill="x")

        self.sidebar_pills = {}
        for bot in BOTS:
            row = tk.Frame(nav, bg="#1e1f22", padx=12, pady=3)
            row.pack(fill="x")
            dot = tk.Label(row, text="●", bg="#1e1f22", fg="#949ba4", font=("Segoe UI", 9))
            dot.pack(side="left")
            lbl = tk.Label(
                row, text=f" {bot['name']}  ({bot['role']})", bg="#1e1f22", fg="#dbdee1",
                font=("Segoe UI", 8), anchor="w"
            )
            lbl.pack(side="left", fill="x")
            self.sidebar_pills[bot["model"]] = (dot, lbl)

        tray_btn = tk.Button(
            nav, text="Run in Tray (Background)", command=self.hide_to_tray,
            bg="#2b2d31", fg="#dbdee1", activebackground="#404249",
            activeforeground="white", bd=0, pady=8, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        )
        tray_btn.pack(side="bottom", fill="x", padx=10, pady=10)

        workspace = tk.Frame(shell, bg="#313338")
        workspace.pack(side="left", fill="both", expand=True)

        top_bar = tk.Frame(workspace, bg="#2b2d31", height=48)
        top_bar.pack(fill="x")
        top_bar.pack_propagate(False)

        self.heading_lbl = tk.Label(
            top_bar, text=f"# {self.current_channel}", bg="#2b2d31", fg="white",
            font=("Segoe UI", 11, "bold"), anchor="w"
        )
        self.heading_lbl.pack(side="left", fill="x", expand=True, padx=14)

        self.discord_badge = tk.Label(
            top_bar, text="Discord: Searching...", bg="#1e1f22", fg="#949ba4",
            font=("Segoe UI", 8, "bold"), padx=9, pady=4
        )
        self.discord_badge.pack(side="right", padx=(0, 12), pady=10)

        self.resident_badge = tk.Label(
            top_bar, text=f"RAM: 0/{len(UNIQUE_PULL_MODELS)}", bg="#1e1f22", fg="#fee75c",
            font=("Segoe UI", 8, "bold"), padx=9, pady=4
        )
        self.resident_badge.pack(side="right", padx=(0, 6), pady=10)

        self.engine_badge = tk.Label(
            top_bar, text="Ollama: Checking...", bg="#1e1f22", fg="#fee75c",
            font=("Segoe UI", 8, "bold"), padx=9, pady=4
        )
        self.engine_badge.pack(side="right", padx=(0, 6), pady=10)

        strip = tk.Frame(workspace, bg="#232428", pady=4, padx=14)
        strip.pack(fill="x")
        self.status_lbl = tk.Label(
            strip, text="Initializing background services...", bg="#232428", fg="#b5bac1",
            font=("Segoe UI", 8), anchor="w"
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.global_progress = ttk.Progressbar(
            strip, style="Mirror.Horizontal.TProgressbar", mode="determinate", length=140, maximum=100
        )
        self.global_progress.pack(side="right")

        self.pages = {}
        self.pages["chat"] = self._build_chat_page(workspace)
        self.pages["models"] = self._build_models_page(workspace)
        self.pages["settings"] = self._build_settings_page(workspace)

        self.switch_tab("chat")

    def _build_chat_page(self, parent):
        page = tk.Frame(parent, bg="#313338")

        toolbar = tk.Frame(page, bg="#2b2d31", padx=12, pady=6)
        toolbar.pack(fill="x")

        self.auto_var = tk.BooleanVar(value=self.settings.get("auto_chat", True))
        tk.Checkbutton(
            toolbar, text="Auto-Debate", variable=self.auto_var,
            command=self._on_toggle_auto, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31",
            activeforeground="white", font=("Segoe UI", 9)
        ).pack(side="left")

        self.next_turn_lbl = tk.Label(
            toolbar, text="Independent timers starting...", bg="#2b2d31", fg="#949ba4",
            font=("Segoe UI", 8)
        )
        self.next_turn_lbl.pack(side="left", padx=10)

        tk.Button(
            toolbar, text="Clear", command=self.clear_ai_chat,
            bg="#4e5058", fg="white", bd=0, padx=8, pady=3, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(4, 0))

        tk.Button(
            toolbar, text="All 3 Now (Squad)", command=self.trigger_roundtable,
            bg="#5865f2", fg="white", bd=0, padx=8, pady=3, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(4, 0))

        tk.Button(
            toolbar, text="Next Turn ▶", command=self.trigger_next_turn,
            bg="#3ba55d", fg="white", bd=0, padx=8, pady=3, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(4, 0))

        tk.Button(
            toolbar, text="Test OCR", command=self.test_discord_capture_now,
            bg="#4e5058", fg="white", bd=0, padx=8, pady=3, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(4, 0))

        tk.Button(
            toolbar, text="Set Area", command=self.select_area,
            bg="#4e5058", fg="white", bd=0, padx=8, pady=3, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right")

        self.chat_text = tk.Text(
            page, bg="#313338", fg="#dbdee1", font=("Segoe UI", 10), wrap="word",
            bd=0, padx=14, pady=10, state="disabled"
        )
        self.chat_text.pack(fill="both", expand=True)
        self.chat_text.tag_config("author", foreground="#ffffff", font=("Segoe UI", 10, "bold"), spacing1=10)
        self.chat_text.tag_config("you_author", foreground="#00d4ff", font=("Segoe UI", 10, "bold"), spacing1=10)
        self.chat_text.tag_config("you_badge", background="#1f4e5f", foreground="#7ce8ff", font=("Segoe UI", 7, "bold"))
        self.chat_text.tag_config("discord_author", foreground="#c9cdfb", font=("Segoe UI", 10, "bold"), spacing1=10)
        self.chat_text.tag_config("discord_badge", background="#3c45a5", foreground="#ffffff", font=("Segoe UI", 7, "bold"))
        self.chat_text.tag_config("bot_badge", background="#232428", foreground="#b5bac1", font=("Segoe UI", 7, "bold"))
        self.chat_text.tag_config("time", foreground="#949ba4", font=("Segoe UI", 8))
        self.chat_text.tag_config("meta", foreground="#949ba4", font=("Segoe UI", 8, "italic"))
        self.chat_text.tag_config("msg", foreground="#dbdee1", font=("Segoe UI", 10))
        self.chat_text.tag_config("empty_hint", foreground="#949ba4", font=("Segoe UI", 9, "italic"), spacing1=14)
        for bot in BOTS:
            self.chat_text.tag_config(
                f"bot_{bot['name']}", foreground=bot["color"],
                font=("Segoe UI", 10, "bold"), spacing1=10
            )

        self.typing_lbl = tk.Label(
            page, text="", bg="#2b2d31", fg="#57f287", font=("Segoe UI", 8, "italic"),
            anchor="w", padx=14, pady=3
        )
        self.typing_lbl.pack(fill="x")

        input_bar = tk.Frame(page, bg="#2b2d31", padx=12, pady=10)
        input_bar.pack(fill="x")

        self.prompt_entry = tk.Entry(
            input_bar, bg="#383a40", fg="white", insertbackground="white",
            bd=6, relief="flat", font=("Segoe UI", 10)
        )
        self.prompt_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.prompt_entry.bind("<Return>", self._on_prompt_enter)

        tk.Button(
            input_bar, text="Send & Wake Squad", command=lambda: self._on_prompt_enter(None),
            bg="#5865f2", fg="white", bd=0, padx=14, pady=6, font=("Segoe UI", 9, "bold"),
            cursor="hand2"
        ).pack(side="right")

        self._render_chat()
        return page

    def _build_models_page(self, parent):
        page = tk.Frame(parent, bg="#313338", padx=14, pady=12)

        header = tk.Frame(page, bg="#313338")
        header.pack(fill="x", pady=(0, 10))
        tk.Label(
            header, text="Simultaneous AI Squad Health & RAM Telemetry",
            bg="#313338", fg="white", font=("Segoe UI", 11, "bold")
        ).pack(side="left")

        tk.Button(
            header, text="Test GN", command=self.trigger_shutdown_test,
            bg="#4e5058", fg="white", bd=0, padx=8, pady=4, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(5, 0))

        tk.Button(
            header, text="Test GM", command=self.trigger_wakeup_test,
            bg="#4e5058", fg="white", bd=0, padx=8, pady=4, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(5, 0))

        tk.Button(
            header, text="Ping Squad Live", command=self.run_health_check_all,
            bg="#3ba55d", fg="white", bd=0, padx=8, pady=4, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right", padx=(5, 0))

        tk.Button(
            header, text="Load All Models in RAM", command=self.trigger_model_sync,
            bg="#5865f2", fg="white", bd=0, padx=8, pady=4, font=("Segoe UI", 8, "bold"),
            cursor="hand2"
        ).pack(side="right")

        cards_frame = tk.Frame(page, bg="#313338")
        cards_frame.pack(fill="x", pady=(0, 10))

        self.model_card_widgets = {}
        for idx, bot in enumerate(BOTS):
            r_idx = idx // 3
            c_idx = idx % 3
            card = tk.Frame(cards_frame, bg="#2b2d31", padx=10, pady=7, highlightthickness=1, highlightbackground="#1e1f22")
            card.grid(
                row=r_idx,
                column=c_idx,
                sticky="nsew",
                padx=(0 if c_idx == 0 else 6, 0),
                pady=(0 if r_idx == 0 else 6, 0),
            )
            cards_frame.columnconfigure(c_idx, weight=1)

            top_row = tk.Frame(card, bg="#2b2d31")
            top_row.pack(fill="x")
            tk.Label(
                top_row, text=bot["name"], bg="#2b2d31", fg=bot["color"],
                font=("Segoe UI", 10, "bold")
            ).pack(side="left")
            tk.Label(
                top_row, text=bot["size_label"], bg="#1e1f22", fg="#949ba4",
                font=("Segoe UI", 8), padx=6, pady=1
            ).pack(side="right")

            tk.Label(
                card, text=f"{bot['model']} • {bot['role']}", bg="#2b2d31", fg="#b5bac1",
                font=("Segoe UI", 8), anchor="w"
            ).pack(fill="x", pady=(2, 5))

            state_lbl = tk.Label(
                card, text="Status: Checking...", bg="#2b2d31", fg="#fee75c",
                font=("Segoe UI", 8, "bold"), anchor="w"
            )
            state_lbl.pack(fill="x")

            pbar = ttk.Progressbar(
                card, style="Mirror.Horizontal.TProgressbar", mode="determinate", maximum=100
            )
            pbar.pack(fill="x", pady=(4, 5))

            metrics_lbl = tk.Label(
                card, text="Turns: 0  |  Avg: --  |  Speed: --",
                bg="#2b2d31", fg="#dbdee1", font=("Segoe UI", 8), anchor="w"
            )
            metrics_lbl.pack(fill="x")

            note_lbl = tk.Label(
                card, text="Last active: Never", bg="#2b2d31", fg="#949ba4",
                font=("Segoe UI", 8), anchor="w"
            )
            note_lbl.pack(fill="x", pady=(2, 0))

            self.model_card_widgets[bot["model"]] = {
                "state": state_lbl,
                "pbar": pbar,
                "metrics": metrics_lbl,
                "note": note_lbl,
            }

        tk.Label(
            page, text="Live Engine, Discord OCR & Dual-Critic Activity Log", bg="#313338", fg="#dbdee1",
            font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill="x", pady=(4, 4))

        self.log_text = tk.Text(
            page, bg="#1e1f22", fg="#b5bac1", font=("Consolas", 9), wrap="word",
            bd=0, padx=10, pady=8, state="disabled"
        )
        self.log_text.pack(fill="both", expand=True)

        return page

    def _build_settings_page(self, parent):
        page = tk.Frame(parent, bg="#313338", padx=18, pady=14)

        tk.Label(
            page, text="Concurrent AI Timers, Background Operation & Discord OCR Settings",
            bg="#313338", fg="white", font=("Segoe UI", 11, "bold"), anchor="w"
        ).pack(fill="x", pady=(0, 12))

        box = tk.Frame(page, bg="#2b2d31", padx=14, pady=12)
        box.pack(fill="x", pady=(0, 12))

        self.require_start_var = tk.BooleanVar(value=self.settings.get("require_user_start", False))
        tk.Checkbutton(
            box, text="Wait for me (or a new Discord message) before Vex, Nova & Atlas start (unchecked = active in quiet chat too)",
            variable=self.require_start_var, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31", activeforeground="white",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=3)

        self.tray_close_var = tk.BooleanVar(value=self.settings.get("minimize_to_tray", True))
        tk.Checkbutton(
            box, text="Keep running in System Tray when closing window (X button)",
            variable=self.tray_close_var, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31", activeforeground="white",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=3)

        self.notify_var = tk.BooleanVar(value=self.settings.get("notify_events", True))
        tk.Checkbutton(
            box, text="Show Windows tray notifications when models load, sign off ('gn'), or wake up ('gm')",
            variable=self.notify_var, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31", activeforeground="white",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=3)

        self.startup_var = tk.BooleanVar(value=get_startup_enabled())
        tk.Checkbutton(
            box, text="Launch Discord Mirror automatically when Windows starts",
            variable=self.startup_var, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31", activeforeground="white",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=3)

        self.sleep_var = tk.BooleanVar(value=self.settings.get("sleep_enabled", True))
        tk.Checkbutton(
            box, text="Daily schedule: say 'gn' & sleep around 11:00 PM (±10m), wake & say 'gm' around 8:00 AM (±10m)",
            variable=self.sleep_var, bg="#2b2d31", fg="#dbdee1",
            selectcolor="#1e1f22", activebackground="#2b2d31", activeforeground="white",
            font=("Segoe UI", 9)
        ).pack(anchor="w", pady=3)

        row1 = tk.Frame(box, bg="#2b2d31")
        row1.pack(fill="x", pady=(8, 2))
        tk.Label(
            row1, text="Base individual AI timer pace in seconds (default 22s; Vex, Nova & Atlas each run independent timers):",
            bg="#2b2d31", fg="#dbdee1", font=("Segoe UI", 9)
        ).pack(side="left")

        self.period_var = tk.IntVar(value=int(self.settings.get("period_sec", 22)))
        tk.Spinbox(
            row1, from_=8, to=300, increment=2, textvariable=self.period_var, width=6,
            bg="#383a40", fg="white", buttonbackground="#4e5058", relief="flat"
        ).pack(side="left", padx=10)

        row2 = tk.Frame(box, bg="#2b2d31")
        row2.pack(fill="x", pady=(6, 2))
        tk.Label(
            row2, text="Max consecutive AI turns before pausing (0 = continuous AI-to-AI talk):",
            bg="#2b2d31", fg="#dbdee1", font=("Segoe UI", 9)
        ).pack(side="left")

        self.chain_var = tk.IntVar(value=int(self.settings.get("max_ai_chain", 0)))
        tk.Spinbox(
            row2, from_=0, to=50, increment=1, textvariable=self.chain_var, width=6,
            bg="#383a40", fg="white", buttonbackground="#4e5058", relief="flat"
        ).pack(side="left", padx=10)

        cap_box = tk.Frame(page, bg="#2b2d31", padx=14, pady=12)
        cap_box.pack(fill="x", pady=(0, 12))
        tk.Label(
            cap_box, text="Discord Window OCR Margins (Left, Top, Right, Bottom)",
            bg="#2b2d31", fg="white", font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(fill="x")

        initial_crop_lbl = (
            "Auto-Crop: Format-Aware Message Column"
            if self.settings.get("auto_crop", True)
            else f"Custom box margins: {self.settings['margins']}"
        )
        self.margins_lbl = tk.Label(
            cap_box, text=initial_crop_lbl,
            bg="#2b2d31", fg="#b5bac1", font=("Segoe UI", 9), anchor="w"
        )
        self.margins_lbl.pack(fill="x", pady=(4, 8))

        btn_row = tk.Frame(cap_box, bg="#2b2d31")
        btn_row.pack(fill="x")
        tk.Button(
            btn_row, text="Drag New Capture Box", command=self.select_area,
            bg="#5865f2", fg="white", bd=0, padx=12, pady=5, font=("Segoe UI", 9, "bold"),
            cursor="hand2"
        ).pack(side="left")
        tk.Button(
            btn_row, text="Test OCR Capture Now", command=self.test_discord_capture_now,
            bg="#3ba55d", fg="white", bd=0, padx=12, pady=5, font=("Segoe UI", 9, "bold"),
            cursor="hand2"
        ).pack(side="left", padx=8)
        tk.Button(
            btn_row, text="Reset Margins", command=self.reset_area,
            bg="#4e5058", fg="white", bd=0, padx=12, pady=5, font=("Segoe UI", 9, "bold"),
            cursor="hand2"
        ).pack(side="left")

        tk.Button(
            page, text="Save Settings", command=self._save_settings_from_ui,
            bg="#3ba55d", fg="white", bd=0, padx=16, pady=7, font=("Segoe UI", 9, "bold"),
            cursor="hand2"
        ).pack(anchor="w")

        return page

    def switch_tab(self, tab_key):
        self.active_tab = tab_key
        for key, frame in self.pages.items():
            if key == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for key, btn in self.nav_buttons.items():
            if key == tab_key:
                btn.config(bg="#404249", fg="#ffffff")
            else:
                btn.config(bg="#1e1f22", fg="#949ba4")

    # -------------------- System Tray & Window Lifecycle --------------------
    def _start_tray(self):
        if not HAS_TRAY:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Open Discord Mirror", lambda icon, item: self.ui_queue.put(("cmd", "show")), default=True),
            pystray.MenuItem("Next AI Turn Now", lambda icon, item: self.ui_queue.put(("cmd", "next_turn"))),
            pystray.MenuItem("Fire All 3 AIs Simultaneously", lambda icon, item: self.ui_queue.put(("cmd", "roundtable"))),
            pystray.MenuItem("Toggle Auto-Debate", lambda icon, item: self.ui_queue.put(("cmd", "toggle_auto"))),
            pystray.MenuItem("Load / Verify All Models", lambda icon, item: self.ui_queue.put(("cmd", "sync_models"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Completely", lambda icon, item: self.ui_queue.put(("cmd", "quit"))),
        )
        self.tray_icon = pystray.Icon(
            APP_NAME, build_tray_image(self.tray_color), f"{APP_NAME} — Starting...", menu
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def _update_tray_visual(self, color_hex, tooltip):
        if not self.tray_icon:
            return
        try:
            if color_hex != self.tray_color:
                self.tray_color = color_hex
                self.tray_icon.icon = build_tray_image(color_hex)
            self.tray_icon.title = tooltip[:120]
        except Exception:
            pass

    def _notify_tray(self, title, msg):
        if self.tray_icon and self.settings.get("notify_events", True):
            try:
                self.tray_icon.notify(msg, title)
            except Exception:
                pass

    def hide_to_tray(self):
        if HAS_TRAY and self.tray_icon:
            self.root.withdraw()
            self.log_event("Window hidden to System Tray. Concurrent squad continues running in background.")
            self._notify_tray(APP_NAME, "Running in the background. Double-click the tray icon to reopen.")
        else:
            self.root.iconify()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _on_close_button(self):
        if self.settings.get("minimize_to_tray", True) and HAS_TRAY and self.tray_icon:
            self.hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self):
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.root.destroy()

    def _show_about(self):
        messagebox.showinfo(
            f"About {APP_NAME}",
            f"{APP_NAME} v{APP_VERSION}\n\n"
            "• Auto-syncs live Discord channels via Windows PrintWindow + clean Tesseract OCR\n"
            "• Runs Vex (qwen2.5:1.5b), Nova (llama3.2:1b), and Atlas (gemma3:1b) concurrently on independent timers\n"
            "• Grades every reply through deterministic anti-filler/anti-repetition gates + calibrated dual defect-interrogators Sage (qwen2.5:3b) & Vigil (cross-model)",
        )

    # -------------------- Settings & Capture Helpers --------------------
    def _save_settings_from_ui(self):
        self.settings["require_user_start"] = bool(self.require_start_var.get())
        self.settings["minimize_to_tray"] = bool(self.tray_close_var.get())
        self.settings["notify_events"] = bool(self.notify_var.get())
        self.settings["sleep_enabled"] = bool(self.sleep_var.get())
        self.settings["period_sec"] = max(8, min(300, int(self.period_var.get())))
        self.settings["max_ai_chain"] = max(0, min(50, int(self.chain_var.get())))
        save_settings(self.settings)
        set_startup_enabled(bool(self.startup_var.get()))
        now_ts = time.time()
        for bot in CHAT_BOTS:
            if not self.bot_busy[bot["name"]]:
                self.bot_next_due[bot["name"]] = min(
                    self.bot_next_due[bot["name"]],
                    now_ts + self._compute_next_interval_for_bot(bot),
                )
        self.log_event("Saved background, concurrent timer & capture settings.")
        messagebox.showinfo(APP_NAME, "Settings saved!")

    def _on_toggle_auto(self):
        self.settings["auto_chat"] = bool(self.auto_var.get())
        save_settings(self.settings)
        state = "enabled" if self.settings["auto_chat"] else "paused"
        self.log_event(f"Auto-debate {state}.")

    def _crop_discord_chat_area(self, hwnd, rect, full_img):
        s = hwnd_scale(hwnd)
        use_auto = bool(self.settings.get("auto_crop", True))
        custom = None if use_auto else self.settings.get("margins")
        return ocr.auto_crop_discord_message_column(full_img, scale=s, custom_margins=custom)

    def _make_discord_msg_fingerprint(self, ch: str, author: str, when: str, text: str) -> tuple[str, str, str]:
        norm_auth = re.sub(r"[^a-z0-9]", "", (author or "discorduser").lower()) or "discorduser"
        time_match = re.search(r"\d{1,2}:\d{2}(?:\s*[ap]m)?", (when or "").lower())
        norm_when = re.sub(r"\s+", "", time_match.group(0)) if time_match else ""
        norm_txt = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", (text or "").lower())).strip()
        return (ch.lower().strip(), norm_auth, f"{norm_when}|{norm_txt}")

    def _record_ingested_fingerprint(self, ch: str, fp: tuple[str, str, str]):
        key_set = self.ingested_message_keys.setdefault(ch, set())
        order_dq = self.ingested_message_order.setdefault(ch, deque(maxlen=600))
        if fp not in key_set:
            if len(order_dq) == order_dq.maxlen:
                evicted = order_dq.popleft()
                key_set.discard(evicted)
            order_dq.append(fp)
            key_set.add(fp)

    def _ingest_discord_lines(self, ch: str, lines: list[tuple[str, str, str]]) -> int:
        added = 0
        now_ts = time.time()
        with self.timeline_lock:
            tl = self.timelines.setdefault(ch, deque(maxlen=160))
            key_set = self.ingested_message_keys.setdefault(ch, set())

            for raw_author, when, raw_text in lines:
                clean_author = (raw_author or "Discord User").strip()
                clean_text = (raw_text or "").strip()
                if not is_valid_chat_text(clean_text):
                    continue

                fp = self._make_discord_msg_fingerprint(ch, clean_author, when, clean_text)
                norm_txt_only = fp[2].split("|", 1)[1]
                fp_timeless = (fp[0], fp[1], f"|{norm_txt_only}")

                # 1. Exact once-per-message registry check (survives scrolling & re-captures)
                if fp in key_set or fp_timeless in key_set:
                    continue

                # 2. Fuzzy & substring containment check against recent Discord messages in this channel
                matched_existing = False
                for item in list(tl)[-50:]:
                    if item["kind"] != "discord":
                        continue
                    same_author = (
                        re.sub(r"[^a-z0-9]", "", item["author"].lower()) == fp[1]
                    )
                    if not same_author:
                        continue
                    prev_norm = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", "", item["text"].lower())).strip()
                    sim = fuzz.ratio(prev_norm, norm_txt_only)
                    shorter, longer = (
                        (prev_norm, norm_txt_only)
                        if len(prev_norm) <= len(norm_txt_only)
                        else (norm_txt_only, prev_norm)
                    )
                    contained = len(shorter) >= 10 and (shorter in longer)
                    if sim >= 80 or contained:
                        matched_existing = True
                        self._record_ingested_fingerprint(ch, fp)
                        self._record_ingested_fingerprint(ch, fp_timeless)
                        if ocr.ocr_text_quality_score(clean_text) > ocr.ocr_text_quality_score(item["text"]) + 0.03:
                            item["text"] = clean_text
                        break

                if not matched_existing:
                    now_str = when or time.strftime("%I:%M %p").lstrip("0")
                    tl.append({
                        "kind": "discord",
                        "author": clean_author,
                        "when": now_str,
                        "text": clean_text,
                        "meta": f"#{ch}",
                    })
                    self._record_ingested_fingerprint(ch, fp)
                    self._record_ingested_fingerprint(ch, fp_timeless)
                    added += 1

        if added > 0:
            self.conversation_started[ch] = True
            self.ai_turns_since_human[ch] = 0
            self.last_message_ts[ch] = now_ts
            self._bump_channel_epoch(ch, clear_staged=True)
            self._wake_squad_timers_for_new_message(now_ts, channel=ch)
        return added

    def _bump_channel_epoch(self, ch: str, clear_staged: bool = True):
        self.channel_epoch[ch] = self.channel_epoch.get(ch, 0) + 1
        if clear_staged:
            for b in CHAT_BOTS:
                self.bot_staged[b["name"]] = None
                self.bot_workshop_attempted_epoch[b["name"]] = -1

    def _wake_squad_timers_for_new_message(self, now_ts: float, channel: str | None = None):
        ch = channel or self.current_channel or self.default_channel
        order = random.sample(list(enumerate(CHAT_BOTS)), len(CHAT_BOTS))
        offsets = [2.2, 5.5, 9.0]
        for (idx, bot), offset in zip(order, offsets):
            b_name = bot["name"]
            if not self._is_bot_on_break(b_name, now_ts):
                target = now_ts + offset + random.uniform(0.0, 1.0)
                if self.bot_next_due[b_name] > target or self.bot_next_due[b_name] <= now_ts:
                    self.bot_next_due[b_name] = target
                if self.models_ready and self.auto_var.get() and not self.bot_busy[b_name]:
                    self.start_bot_turn(
                        idx, question=None, is_auto=True, phase_tag=None, deadline_ts=self.bot_next_due[b_name]
                    )

    def test_discord_capture_now(self):
        info = ocr.find_discord_window()
        if not info:
            self.log_event("Test OCR: No open Discord window found (make sure Discord is open and not minimized).")
            messagebox.showwarning(
                APP_NAME,
                "Could not find an open Discord window.\n\n"
                "Make sure Discord (desktop app or browser tab) is open and not minimized to the taskbar.",
            )
            return

        hwnd, title, rect = info
        ch = clean_discord_channel_name(title)
        full_img = ocr.capture_window_image(hwnd, rect, exclude_rect=self._get_self_window_rect())
        if full_img is None:
            self.log_event(f"Test OCR: Found '{title}' at {rect}, but screen capture returned empty.")
            messagebox.showerror(APP_NAME, f"Found Discord ('{title}'), but screen capture returned blank.")
            return

        cropped, crop_box = self._crop_discord_chat_area(hwnd, rect, full_img)
        if cropped is None:
            messagebox.showwarning(
                APP_NAME,
                f"Capture box {crop_box} was too small for Discord window {rect}. Try 'Set Area' or 'Reset Margins'.",
            )
            return

        try:
            extracted = list(ocr.read_messages(cropped, "Discord User", require_header_anchor=bool(self.settings.get("auto_crop", True))))
        except Exception as exc:
            self.log_event(f"Test OCR error: {exc}")
            messagebox.showerror(APP_NAME, f"Tesseract OCR failed:\n{exc}")
            return

        self.log_event(f"Test OCR on '{ch}' ({crop_box}): extracted {len(extracted)} message line(s).")
        if extracted:
            added = self._ingest_discord_lines(ch, extracted)
            self.current_channel = ch
            self._render_chat()
            preview = "\n".join(f"• {a}: {t}" for a, _, t in extracted[:6])
            messagebox.showinfo(
                APP_NAME,
                f"Connected to Discord ({ch})!\n"
                f"Captured {len(extracted)} clean line(s) ({added} newly added to chat):\n\n{preview}",
            )
        else:
            messagebox.showinfo(
                APP_NAME,
                f"Connected to Discord ({ch}) at {rect}, crop {crop_box},\n"
                f"but OCR found 0 readable message lines in that region.\n\n"
                f"Tip: Click 'Set Area' and drag a box directly over the Discord message text column!",
            )

    def select_area(self):
        info = ocr.find_discord_window()
        delay_ms = 250 if info else 3000
        if info:
            self.status_lbl.config(text=f"Drag a box over the Discord messages in '{clean_discord_channel_name(info[1])}'...")
        else:
            self.heading_lbl.config(text="Open or click Discord within 3 seconds...")
            self.status_lbl.config(text="Switch to your Discord window now — selection overlay opens in 3 seconds...")

        def pick():
            try:
                cur_info = ocr.find_discord_window()
                if not cur_info:
                    self.heading_lbl.config(text=f"# {self.current_channel}")
                    self.status_lbl.config(text="Capture box cancelled: no open Discord window was found.")
                    return
                hwnd, title, win = cur_info
                s = hwnd_scale(hwnd)
                self.root.withdraw()
                self.root.update_idletasks()
                box = ocr.select_box("chat", parent=self.root)
                if box and (box[2] - box[0]) > 40 and (box[3] - box[1]) > 40:
                    new_margins = [
                        max(0.0, round((box[0] - win[0]) / s, 1)),
                        max(0.0, round((box[1] - win[1]) / s, 1)),
                        max(0.0, round((win[2] - box[2]) / s, 1)),
                        max(0.0, round((win[3] - box[3]) / s, 1)),
                    ]
                    self.settings["auto_crop"] = False
                    self.settings["margins"] = new_margins
                    save_settings(self.settings)
                    self.margins_lbl.config(text=f"Custom box margins: {new_margins}")
                    self.status_lbl.config(text=f"Saved new Discord OCR capture margins: {new_margins}")
                    self.log_event(f"Updated OCR capture margins for '{clean_discord_channel_name(title)}': {new_margins}")
                elif box is None:
                    self.status_lbl.config(text="Capture box selection cancelled.")
                else:
                    self.status_lbl.config(text="Selected box was too small (must be > 40x40 px). Kept previous margins.")
            except Exception as exc:
                self.log_event(f"Capture box selection error: {exc}")
                self.status_lbl.config(text=f"Selection error: {str(exc)[:60]}")
            finally:
                try:
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
                    self._render_chat()
                except Exception:
                    pass

        self.root.after(delay_ms, pick)

    def reset_area(self):
        self.settings["auto_crop"] = True
        self.settings["margins"] = list(DEFAULT_SETTINGS["margins"])
        save_settings(self.settings)
        self.margins_lbl.config(text="Auto-Crop: Format-Aware Message Column")
        self.log_event("Restored automatic format-aware Discord message column cropping.")

    # -------------------- Ollama Auto-Install, Multi-Model Residency & Simultaneous Warmup --------------------
    def trigger_model_sync(self):
        if self.setup_running:
            return
        self.setup_running = True
        threading.Thread(target=self._ensure_models_worker, daemon=True).start()

    def _start_ollama_daemon(self, exe):
        configure_ollama_multi_model_env()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = os.environ.copy()
        env["OLLAMA_MAX_LOADED_MODELS"] = "5"
        env["OLLAMA_NUM_PARALLEL"] = "5"
        env["OLLAMA_KEEP_ALIVE"] = "-1"
        subprocess.Popen([exe, "serve"], env=env, creationflags=flags)
        for _ in range(25):
            if ollama_reachable():
                return True
            time.sleep(1)
        return False

    def _warm_all_models_simultaneously(self):
        """Load all 4 unique model weights (Vex, Nova, Atlas, Sage 3B) concurrently into Ollama RAM."""
        def warm_one(model_name):
            body = {
                "model": model_name,
                "stream": False,
                "keep_alive": -1,
                "options": {"num_ctx": 2048, "num_predict": 1},
                "messages": [{"role": "user", "content": "hi"}],
            }
            req = urllib.request.Request(
                f"{OLLAMA_BASE}/api/chat",
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                resp.read()

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(UNIQUE_PULL_MODELS)) as pool:
            futs = [pool.submit(warm_one, m) for _, m, _ in UNIQUE_PULL_MODELS]
            for f in futs:
                try:
                    f.result()
                except Exception as exc:
                    self.ui_queue.put(("log", f"Warm-up warning: {str(exc)[:60]}"))

    def _ensure_models_worker(self):
        try:
            configure_ollama_multi_model_env()
            self.ui_queue.put(("status", "Checking local Ollama runtime...", 5))
            exe = ollama_bin()
            if not ollama_reachable():
                if not exe:
                    self.ui_queue.put(("log", "Ollama not detected. Attempting automatic installation..."))
                    self.ui_queue.put(("status", "Installing Ollama automatically...", 12))
                    installed_ok = self._install_ollama_silently()
                    exe = ollama_bin()
                    if not installed_ok and not exe:
                        self.ui_queue.put(("engine", False, "Ollama Missing"))
                        self.ui_queue.put(("status", "Could not auto-install Ollama. Run setup_ollama.bat.", 0))
                        self.ui_queue.put(("log", "ERROR: Automatic Ollama install failed. Please run setup_ollama.bat."))
                        return

                if exe and not ollama_reachable():
                    self.ui_queue.put(("status", "Starting Ollama with multi-model concurrency...", 20))
                    self.ui_queue.put(("log", f"Launching Ollama service from {exe}"))
                    self._start_ollama_daemon(exe)

            if not ollama_reachable():
                self.ui_queue.put(("engine", False, "Ollama Offline"))
                self.ui_queue.put(("status", "Ollama engine did not respond on port 11434.", 0))
                return

            self.ui_queue.put(("engine", True, "Ollama Online"))
            self.ui_queue.put(("log", "Connected to Ollama engine on localhost:11434."))

            with urllib.request.urlopen(f"{OLLAMA_BASE}/api/tags", timeout=5) as resp:
                installed_names = {m.get("name", "") for m in json.load(resp).get("models", [])}

            total_models = len(UNIQUE_PULL_MODELS)
            for idx, (label_name, model, size_lbl) in enumerate(UNIQUE_PULL_MODELS):
                base_pct = 25 + int((idx / total_models) * 55)
                already = any(m == model or m.startswith(model + ":") for m in installed_names)
                if already:
                    self.ui_queue.put(("model_state", model, True, "Installed (Loading...)", 85, "Verified on disk"))
                    self.ui_queue.put(("log", f"{label_name} ({model}) verified on disk."))
                    continue

                self.ui_queue.put(("log", f"Downloading {label_name} ({model}, {size_lbl})..."))
                self.ui_queue.put(("model_state", model, False, "Downloading 0%", 0, "Pulling from Ollama registry"))
                ok, err = self._pull_model_streaming(label_name, model, base_pct, int(55 / total_models))
                if ok:
                    self.ui_queue.put(("model_state", model, True, "Installed (Loading...)", 85, "Downloaded"))
                    self.ui_queue.put(("log", f"Finished installing {label_name} ({model})."))
                else:
                    self.ui_queue.put(("model_state", model, False, "Install Error", 0, err[:45]))
                    self.ui_queue.put(("log", f"ERROR pulling {model}: {err}"))
                    self.ui_queue.put(("status", f"Failed to install {model}: {err[:40]}", 0))
                    return

            self.ui_queue.put(("status", "Loading Vex, Nova, Atlas & Sage (3B) into RAM simultaneously...", 88))
            self.ui_queue.put(("log", "Warm-loading all squad & critic weights into local RAM simultaneously..."))
            self._warm_all_models_simultaneously()

            running = get_running_models_map()
            resident_count = sum(
                1 for _, m, _ in UNIQUE_PULL_MODELS
                if any(k == m or k.startswith(m + ":") for k in running)
            )

            if resident_count < len(UNIQUE_PULL_MODELS) and exe:
                self.ui_queue.put(("log", f"Only {resident_count}/{len(UNIQUE_PULL_MODELS)} stayed loaded; restarting Ollama..."))
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True, creationflags=flags)
                subprocess.run(["taskkill", "/F", "/IM", "ollama app.exe"], capture_output=True, creationflags=flags)
                time.sleep(1.5)
                if self._start_ollama_daemon(exe):
                    self._warm_all_models_simultaneously()
                    running = get_running_models_map()

            self.ui_queue.put(("ps_snapshot", running))
            self.ui_queue.put(("models_ready", True))
            self.ui_queue.put(("status", "All models live in RAM — Concurrent timers & calibrated dual critics active!", 100))
            self.ui_queue.put(("log", "Vex, Nova, Atlas + Sage (3B) & Vigil Critics are live in RAM simultaneously."))
            self.ui_queue.put(("notify", "Squad Ready", "Vex, Nova, Atlas + Sage 3B & Vigil are live in RAM!"))
        except Exception as exc:
            self.ui_queue.put(("log", f"Model setup error: {exc}"))
            self.ui_queue.put(("status", f"Setup error: {str(exc)[:50]}", 0))
        finally:
            self.setup_running = False

    def _install_ollama_silently(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                ["winget", "install", "-e", "--id", "Ollama.Ollama",
                 "--accept-package-agreements", "--accept-source-agreements"],
                capture_output=True, text=True, timeout=300, creationflags=flags
            )
            if res.returncode == 0:
                return True
        except Exception:
            pass
        try:
            installer_path = os.path.join(os.environ.get("TEMP", "."), "OllamaSetup.exe")
            urllib.request.urlretrieve("https://ollama.com/download/OllamaSetup.exe", installer_path)
            res = subprocess.run([installer_path, "/SILENT"], timeout=300, creationflags=flags)
            return res.returncode == 0
        except Exception:
            return False

    def _pull_model_streaming(self, label_name, model, base_pct, span_pct):
        try:
            req = urllib.request.Request(
                f"{OLLAMA_BASE}/api/pull",
                json.dumps({"name": model, "stream": True}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=900) as resp:
                last_ui = 0.0
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        return False, str(data["error"])
                    status = data.get("status", "downloading")
                    completed = data.get("completed", 0)
                    total = data.get("total", 0)
                    pct = int((completed / total) * 100) if total else 0
                    now = time.time()
                    if now - last_ui >= 0.35 or status == "success":
                        last_ui = now
                        overall = min(99, base_pct + int((pct / 100.0) * span_pct))
                        label = f"Downloading {pct}%" if total else status.capitalize()
                        self.ui_queue.put(("model_state", model, False, label, pct, status))
                        self.ui_queue.put(("status", f"Installing {label_name}: {label}...", overall))
            return True, ""
        except Exception as e:
            return False, str(e)

    # -------------------- Continuous Automatic Background & Foreground Discord OCR Loop --------------------
    def _capture_loop(self):
        seen_fps = {}
        authors = {}
        with mss.mss() as screen:
            while True:
                try:
                    phase, _ = self._schedule_phase_state()
                    info = None if phase == "asleep" else ocr.find_discord_window()
                    if info:
                        hwnd, title, rect = info
                        channel = clean_discord_channel_name(title)
                        self.ui_queue.put(("discord_state", True, channel))
                        full_img = ocr.capture_window_image(
                            hwnd, rect, screen=screen, exclude_rect=self._get_self_window_rect()
                        )
                        if full_img is not None:
                            cropped, _ = self._crop_discord_chat_area(hwnd, rect, full_img)
                            if cropped is not None:
                                old = seen_fps.setdefault(channel, deque(maxlen=500))
                                req_anchor = bool(self.settings.get("auto_crop", True))
                                batch = []
                                for author, when, text in ocr.read_messages(
                                    cropped,
                                    authors.get(channel, "Discord User"),
                                    require_header_anchor=req_anchor,
                                ):
                                    authors[channel] = author
                                    if not is_valid_chat_text(text):
                                        continue
                                    fp = self._make_discord_msg_fingerprint(channel, author, when, text)
                                    norm_txt_only = fp[2].split("|", 1)[1]
                                    duplicate_clean = False
                                    for prev_fp, prev_txt in list(old):
                                        if prev_fp == fp:
                                            duplicate_clean = True
                                            break
                                        if prev_fp[1] == fp[1]:
                                            prev_norm = prev_fp[2].split("|", 1)[1]
                                            shorter, longer = (
                                                (prev_norm, norm_txt_only)
                                                if len(prev_norm) <= len(norm_txt_only)
                                                else (norm_txt_only, prev_norm)
                                            )
                                            contained = len(shorter) >= 10 and (shorter in longer)
                                            if fuzz.ratio(prev_norm, norm_txt_only) >= 80 or contained:
                                                if ocr.ocr_text_quality_score(text) <= ocr.ocr_text_quality_score(prev_txt) + 0.03:
                                                    duplicate_clean = True
                                                break
                                    if not duplicate_clean:
                                        old.append((fp, text))
                                        batch.append((author, when, text))
                                if batch:
                                    self.ui_queue.put(("ocr_batch", channel, batch))
                    else:
                        self.ui_queue.put(("discord_state", False, "Not open"))
                except Exception as e:
                    now_t = time.time()
                    if now_t - self.last_ocr_error_ts > 15.0:
                        self.last_ocr_error_ts = now_t
                        self.ui_queue.put(("log", f"OCR capture warning: {str(e)[:80]}"))
                time.sleep(ocr.INTERVAL)

    # -------------------- Adaptive Discord Cadence, Hard Deterministic Gates & Dual-Critic Interrogators --------------------
    def _snapshot_channel_items(self, channel: str, limit: int = 30) -> list[dict]:
        with self.timeline_lock:
            items = list(self.timelines.get(channel, []))
        return [dict(m) for m in items[-limit:] if is_valid_chat_text(m.get("text", ""))]

    def _has_valid_messages(self, channel: str) -> bool:
        return len(self._snapshot_channel_items(channel, limit=5)) > 0

    def _is_bot_on_break(self, bot_name: str, now_ts: float | None = None) -> bool:
        t = time.time() if now_ts is None else now_ts
        return t < self.bot_break_until.get(bot_name, 0.0)

    def _compute_adaptive_length_profile(self, channel: str, valid_items: list[dict] | None = None) -> dict:
        items = valid_items if valid_items is not None else self._snapshot_channel_items(channel, limit=16)
        human_msgs = [
            m["text"].strip()
            for m in items
            if m.get("kind") in ("discord", "user") and m.get("text", "").strip()
        ][-10:]

        if not human_msgs:
            return {
                "tier": "micro",
                "target_desc": "4 to 10 words (one short, casual Discord text)",
                "max_words": 13,
                "max_sentences": 1,
                "num_predict": 24,
                "prefer_lowercase": True,
            }

        word_counts = [max(1, len(re.findall(r"\S+", txt))) for txt in human_msgs]
        med_words = statistics.median(word_counts)
        last_words = word_counts[-1]
        blended_words = (0.55 * last_words) + (0.45 * med_words)
        lowercase_msgs = sum(1 for m in human_msgs if m and m[0].islower())
        prefer_lowercase = (lowercase_msgs / len(human_msgs)) >= 0.45

        if blended_words <= 7.0:
            return {
                "tier": "micro",
                "target_desc": "4 to 10 words (one punchy, natural Discord reaction)",
                "max_words": 13,
                "max_sentences": 1,
                "num_predict": 24,
                "prefer_lowercase": prefer_lowercase,
            }
        if blended_words <= 15.0:
            return {
                "tier": "short",
                "target_desc": "6 to 14 words (1 brief, natural Discord sentence)",
                "max_words": 17,
                "max_sentences": 1,
                "num_predict": 30,
                "prefer_lowercase": prefer_lowercase,
            }
        return {
            "tier": "medium",
            "target_desc": "10 to 20 words (1 to 2 concise Discord sentences)",
            "max_words": 23,
            "max_sentences": 2,
            "num_predict": 42,
            "prefer_lowercase": prefer_lowercase,
        }

    def _build_system_prompt(
        self,
        bot_idx: int,
        phase_tag=None,
        move_hint=None,
        length_profile=None,
        coach_note=None,
        banned_phrases=None,
    ):
        bot = CHAT_BOTS[bot_idx % len(CHAT_BOTS)]
        peers = [b["name"] for i, b in enumerate(CHAT_BOTS) if i != (bot_idx % len(CHAT_BOTS))]
        peers_str = " and ".join(peers)
        move = move_hint or random.choice(bot["moves"])
        lp = length_profile or {
            "target_desc": "4 to 10 words (one short, casual Discord text)",
            "prefer_lowercase": True,
        }
        casing_hint = (
            "Text casually in mostly lowercase like real Discord regulars (no formal essay punctuation)."
            if lp.get("prefer_lowercase", True)
            else "Keep punctuation and casing natural and casual like real Discord chat."
        )
        ban_clause = ""
        if banned_phrases:
            sample_bans = ", ".join(f'"{p}"' for p in banned_phrases[:6])
            ban_clause = f" NEVER reuse any words/angles from: {sample_bans}."

        coach_clause = (
            f" CRITICS REJECTED YOUR LAST DRAFT: {coach_note}. Write a completely new, human answer."
            if coach_note else ""
        )
        base = (
            f"You are {bot['name']}, a real friend hanging out in a Discord chat with {peers_str} and You. "
            f"Voice: {bot['style']}. "
            f"Write {lp['target_desc']} — finish cleanly at a natural stopping point. "
            f"{casing_hint} "
            f"RULES: Answer the latest message directly in first person ('i'/'my'); NEVER use brackets like [Insert Name]; "
            f"NEVER write stage directions like (Typing); NEVER greet two names at once ('Hi Nova, Atlas'); "
            f"NEVER dodge a question with empty filler like 'Aye broo'; and {move}."
            f"{ban_clause}{coach_clause}\n\n"
            f"Example natural Discord replies:\n{bot['examples']}"
        )
        if phase_tag == "gn":
            return (
                f"You are {bot['name']} in a casual Discord chat with {peers_str} and You. "
                f"It's around 11 PM and you're logging off to sleep. Say a quick, sleepy 'gn' in 3 to 6 words."
            )
        if phase_tag == "gm":
            return (
                f"You are {bot['name']} in a casual Discord chat with {peers_str} and You. "
                f"It's around 8 AM and you just woke up. Say a quick, friendly 'gm' in 3 to 6 words."
            )
        return base

    def _build_chat_messages(
        self,
        bot_idx: int,
        channel: str,
        phase_tag=None,
        extra_cue=None,
        move_hint=None,
        length_profile=None,
        coach_note=None,
        banned_phrases=None,
    ):
        bot = CHAT_BOTS[bot_idx % len(CHAT_BOTS)]
        valid_items = self._snapshot_channel_items(channel, limit=16)
        lp = length_profile or self._compute_adaptive_length_profile(channel, valid_items=valid_items)
        sys_prompt = self._build_system_prompt(
            bot_idx,
            phase_tag=phase_tag,
            move_hint=move_hint,
            length_profile=lp,
            coach_note=coach_note,
            banned_phrases=banned_phrases,
        )

        raw_turns = []
        for item in valid_items[-14:]:
            kind = item["kind"]
            author = item["author"]
            text = item["text"].strip()
            if kind == "ai" and author == bot["name"]:
                raw_turns.append({"role": "assistant", "content": text})
            else:
                speaker = "You" if kind == "user" else author
                raw_turns.append({"role": "user", "content": f"{speaker}: {text}"})

        turns = []
        for t in raw_turns:
            if turns and turns[-1]["role"] == t["role"]:
                turns[-1]["content"] += "\n" + t["content"]
            else:
                turns.append({"role": t["role"], "content": t["content"]})

        if extra_cue:
            if turns and turns[-1]["role"] == "user":
                turns[-1]["content"] += f"\n{extra_cue}"
            else:
                turns.append({"role": "user", "content": extra_cue})
        elif phase_tag == "gn":
            if not turns or turns[-1]["role"] != "user":
                turns.append({"role": "user", "content": "You: heading to sleep soon?"})
        elif phase_tag == "gm":
            if not turns or turns[-1]["role"] != "user":
                turns.append({"role": "user", "content": "You: morning everyone!"})
        elif not turns or turns[-1]["role"] != "user":
            turns.append({"role": "user", "content": "You: what's everyone up to right now?"})

        last_msg_text = valid_items[-1]["text"].strip() if valid_items else ""
        if last_msg_text and GREETING_ONLY_RE.match(last_msg_text) and turns and turns[-1]["role"] == "user":
            prior_topic = next(
                (
                    m["text"].strip()
                    for m in reversed(valid_items[:-1])
                    if m.get("text", "").strip() and not GREETING_ONLY_RE.match(m["text"].strip())
                ),
                "",
            )
            if prior_topic:
                turns[-1]["content"] += (
                    f"\n(Note: '{last_msg_text}' is a casual ping right after '{prior_topic}'. "
                    f"Greet them naturally AND jump straight into reacting to '{prior_topic}' in {lp['target_desc']}—never reply with just 'hi' or 'hey'.)"
                )
            else:
                turns[-1]["content"] += (
                    f"\n(Note: '{last_msg_text}' is a casual ping. Greet back briefly AND drop a specific, relatable topic or hot take in {lp['target_desc']}—never reply with just 'hi' or 'hey'.)"
                )
        return [{"role": "system", "content": sys_prompt}, *turns], last_msg_text, valid_items, lp

    def _run_hard_authenticity_gates(
        self,
        raw_text: str,
        bot_name: str,
        valid_items: list[dict],
        rejected_drafts: list[tuple[str, float, str]],
        length_profile: dict,
    ) -> tuple[bool, str, str]:
        """Method 1: Strict deterministic gates catching placeholders, roleplay, roll-calls,
        question-dodging filler, corporate phrasing, and repetition before calling Sage + Vigil.
        """
        text = (raw_text or "").strip()
        if not text:
            return False, "", "Empty response."

        # Reject bracketed templates ([Insert Name]) or roleplay directions ((Typing)) immediately
        if BRACKET_OR_ROLEPLAY_RE.search(text):
            return False, "", "Contained bracketed placeholder or stage direction like [Insert Name] or (Typing)."

        max_words = int(length_profile.get("max_words", 16))
        max_sentences = int(length_profile.get("max_sentences", 1))

        text = re.sub(r"</?(?:transcript|chat_history)>", "", text, flags=re.I).strip()
        text = re.sub(
            rf"^(?:{re.escape(bot_name)}|Vex|Nova|Atlas|Sage|Vigil)\s*(?:\[(?:AI|BOT)\])?\s*:\s*",
            "",
            text,
            flags=re.I,
        ).strip()
        text = re.split(
            r"\n(?:You|Vex|Nova|Atlas|Sage|Vigil|User|Human)\s*(?:\[(?:AI|BOT|YOU|DISCORD)\])?\s*:",
            text,
            maxsplit=1,
        )[0].strip()

        if "\n" in text:
            non_empty_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            text = non_empty_lines[0] if non_empty_lines else ""

        if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
            text = text[1:-1].strip()

        if BRACKET_OR_ROLEPLAY_RE.search(text):
            return False, "", "Contained bracketed placeholder or stage direction."

        # 1. Clean natural stopping & length cap
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        if sentences and sentences[0][-1] in ".!?":
            chosen = []
            running_words = 0
            for sent in sentences[:max_sentences]:
                if sent[-1] not in ".!?":
                    break
                w_cnt = len(sent.split())
                if running_words + w_cnt <= max_words:
                    chosen.append(sent)
                    running_words += w_cnt
                else:
                    break
            if chosen:
                text = " ".join(chosen).strip()
            else:
                return False, "", f"Too wordy ({len(text.split())} words); keep under {max_words} words."
        else:
            words = text.split()
            if not words or len(words) > max_words:
                return False, "", f"Too long ({len(words)} words); keep under {max_words} words."
            if text[-1] in (",", ";", ":", "-", "—", "–", "(", "/"):
                return False, "", "Cut off mid-clause with trailing punctuation."
            last_token = re.sub(r"[^a-z0-9']", "", words[-1].lower())
            if last_token in DANGLING_END_WORDS:
                return False, "", f"Trailed off on incomplete word '{words[-1]}'."

        if not is_valid_chat_text(text):
            return False, "", "Failed chat validity or contained meta/leak text."

        # 2. Anti-AI-tell, typing-bar & corporate phrasing blocker
        if AI_CLICHE_REGEX.search(text):
            return False, "", "Used robotic AI/corporate phrasing or typing indicator text."

        # 3. Roll-call greeting blocker (e.g. "Hi Nova, Atlas!" or "Hey Nova and Atlas, chatting as usual")
        low = text.lower()
        mentioned_bots = sum(1 for b in CHAT_BOTS if re.search(rf"\b{re.escape(b['name'].lower())}\b", low))
        if mentioned_bots >= 2:
            return False, "", "Robotic multi-bot roll-call greeting (addressed 2+ squad names at once)."

        # 4. Empty greeting / filler blocker when chat already has messages or a question
        latest_human = next(
            (m["text"].strip() for m in reversed(valid_items) if m.get("kind") in ("user", "discord")),
            "",
        )
        if valid_items and GREETING_ONLY_RE.match(text):
            human_is_ping = bool(latest_human and GREETING_ONLY_RE.match(latest_human))
            if not human_is_ping or len(re.findall(r"[a-z0-9']+", text.lower())) < 2:
                return False, "", "Empty greeting/filler instead of reacting to the conversation."

        # 5. Direct question engagement check (prevents "Yes, they do!" or "Aye, broo!" dodging a "do you guys..." question)
        if latest_human and ("?" in latest_human or QUESTION_LEAD_RE.match(latest_human)):
            if re.match(r"^(?:yes|yeah|yep|no|nah),?\s+they\s+(?:do|don't|dont|are|aren't)\b", low):
                return False, "", "Answered in 3rd-person ('they do') instead of answering for yourself ('i')."
            if len(re.findall(r"[a-z0-9']+", low)) <= 2 and not re.search(r"\b(?:nah|depends|sometimes|always|never|definitely|honestly)\b", low):
                return False, "", "2-word filler dodge that didn't actually answer the question."

        # 6. Sliding-window fuzzy & n-gram anti-repetition against recent channel + rejected drafts
        norm_reply = re.sub(r"[^a-z0-9\s]", "", low).strip()
        words_reply = norm_reply.split()
        if len(words_reply) < 2:
            return False, "", "Too short (needs at least 2 real words)."

        sig_reply = _content_signature(text)
        reply_trigrams = _extract_ngrams(norm_reply, 3, content_only=False)
        reply_content_bigrams = _extract_ngrams(norm_reply, 2, content_only=True)

        recent_all = [m["text"] for m in valid_items[-26:]]
        recent_own = [m["text"] for m in valid_items if m.get("author") == bot_name][-12:]
        recent_squad = [m["text"] for m in valid_items if m.get("kind") == "ai"][-10:]
        prior_bad = [d[0] for d in rejected_drafts]

        squad_and_bad = [*recent_squad, *prior_bad]
        for prev in [*recent_all, *prior_bad]:
            if not prev:
                continue
            norm_prev = re.sub(r"[^a-z0-9\s]", "", prev.lower()).strip()
            if not norm_prev:
                continue
            if norm_reply == norm_prev or fuzz.ratio(norm_reply, norm_prev) >= 64:
                return False, "", f"Too repetitive with '{prev[:45]}'."
            if reply_trigrams and (reply_trigrams & _extract_ngrams(norm_prev, 3, content_only=False)):
                return False, "", f"Reuses a 3-word phrase from '{prev[:45]}'."

        for prev in squad_and_bad:
            if not prev:
                continue
            norm_prev = re.sub(r"[^a-z0-9\s]", "", prev.lower()).strip()
            if not norm_prev:
                continue
            sig_prev = _content_signature(prev)
            if sig_reply and sig_prev and len(sig_prev) >= 5 and fuzz.token_set_ratio(sig_reply, sig_prev) >= 68:
                return False, "", f"Repeats the same core words as '{prev[:45]}'."
            if reply_content_bigrams and (reply_content_bigrams & _extract_ngrams(norm_prev, 2, content_only=True)):
                return False, "", f"Reuses a key 2-word phrase from '{prev[:45]}'."

        # 7. Opener lockout
        first_word = words_reply[0]
        first_two = " ".join(words_reply[:2])
        for prev_ai in [*recent_squad[-6:], *recent_own[-5:], *prior_bad]:
            pw = re.sub(r"[^a-z0-9\s]", "", prev_ai.lower()).strip().split()
            if not pw:
                continue
            if len(pw) >= 2 and first_two == " ".join(pw[:2]):
                return False, "", f"Repeats recent opener '{first_two}'."
            if first_word in OVERUSED_OPENERS and pw[0] == first_word:
                return False, "", f"Overused starter '{first_word}' was just used."

        return True, text, ""

    def _query_single_critic(
        self,
        critic_name: str,
        critic_model: str,
        stat_key_model: str,
        candidate_text: str,
        speaker_name: str,
        speaker_role: str,
        history_blob: str,
        length_profile: dict,
    ) -> dict:
        """Query one critic model (Sage 3B or cross-model Vigil) using a defect-first interrogation
        schema so small models cannot anchor on 9/10 and rubber-stamp bad messages.
        """
        t0 = time.time()

        judge_sys = (
            f"You are {critic_name}, a ruthless Discord authenticity interrogator. "
            "Your job is to catch fake, robotic, off-topic, or cringey AI messages.\n"
            "First, inspect the candidate message for these 5 FATAL DEFECTS (answer true or false honestly):\n"
            "- is_robotic_or_corporate: sounds stiff, scripted, or customer-service like ('hearing good things about', 'chatting as usual')\n"
            "- dodges_or_ignores_chat: ignores a direct question or replies with unrelated words\n"
            "- is_greeting_or_filler: empty greeting ('Hi Nova, Atlas!', 'Aye broo!', 'Hey ya!') with no real substance\n"
            "- is_repetitive: repeats words, ideas, or structure already used in chat\n"
            "- has_glitch_or_roleplay: contains brackets [Insert Name], (Typing), 3rd-person confusion ('Yes, they do!'), or broken OCR\n\n"
            "Then rate 1 to 10 (where 5 = average mediocre bot, 7 = decent, 8+ = genuinely indistinguishable from a real Discord user):\n"
            "human_realism, non_repetitive, discord_mirror_fit, distinct_voice, context_lock, natural_stop.\n"
            "Return ONLY valid JSON:\n"
            '{"is_robotic_or_corporate": false, "dodges_or_ignores_chat": false, "is_greeting_or_filler": false, '
            '"is_repetitive": false, "has_glitch_or_roleplay": false, '
            '"human_realism": 1-10, "non_repetitive": 1-10, "discord_mirror_fit": 1-10, '
            '"distinct_voice": 1-10, "context_lock": 1-10, "natural_stop": 1-10, '
            '"critique": "one blunt sentence on what sounds fake or how to make it human"}'
        )
        judge_user = (
            f"LIVE CHAT HISTORY (newest at bottom):\n{history_blob}\n\n"
            f"CANDIDATE MESSAGE BY {speaker_name} ({speaker_role}) [target length: {length_profile['target_desc']}]:\n"
            f"\"{candidate_text}\"\n\n"
            f"Interrogate {speaker_name}'s message now."
        )

        try:
            body = {
                "model": critic_model,
                "stream": False,
                "keep_alive": -1,
                "options": {
                    "num_ctx": 2048,
                    "num_predict": 150,
                    "temperature": 0.10,
                    "stop": ["<|im_end|>", "<|eot_id|>", "<|endoftext|>"],
                },
                "messages": [
                    {"role": "system", "content": judge_sys},
                    {"role": "user", "content": judge_user},
                ],
            }
            req = urllib.request.Request(
                f"{OLLAMA_BASE}/api/chat",
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.load(resp)
            elapsed = max(0.05, time.time() - t0)
            raw = (data.get("message", {}).get("content", "") or "").strip()

            json_match = re.search(r"\{.*\}", raw, re.S)
            if not json_match:
                raise ValueError("Critic did not return JSON")
            parsed = json.loads(json_match.group(0))

            defect_keys = [
                "is_robotic_or_corporate",
                "dodges_or_ignores_chat",
                "is_greeting_or_filler",
                "is_repetitive",
                "has_glitch_or_roleplay",
            ]
            triggered_defects = []
            for dk in defect_keys:
                val = parsed.get(dk, False)
                if isinstance(val, str):
                    is_true = val.strip().lower() in ("true", "yes", "1")
                else:
                    is_true = bool(val)
                if is_true:
                    triggered_defects.append(dk)

            axes = [
                "human_realism",
                "non_repetitive",
                "discord_mirror_fit",
                "distinct_voice",
                "context_lock",
                "natural_stop",
            ]
            scores = {}
            for ax in axes:
                val = parsed.get(ax, 4)
                try:
                    scores[ax] = max(1, min(10, int(round(float(val)))))
                except Exception:
                    scores[ax] = 4

            # Hard mathematical clamp: ANY defect flag caps every axis at 4/10!
            if triggered_defects:
                for ax in axes:
                    scores[ax] = min(scores[ax], 4)

            avg = sum(scores.values()) / len(scores)
            min_ax = min(scores.values())
            weakest_axes = [k for k, v in scores.items() if v < CRITIC_MIN_AXIS_SCORE]
            critique = str(parsed.get("critique", "")).strip() or "Sounds generic or unnatural; answer specifically like a human."
            if triggered_defects:
                critique = f"Defects [{', '.join(triggered_defects)}]: {critique}"

            passed = (not triggered_defects) and (avg >= CRITIC_MIN_AVG_SCORE) and (min_ax >= CRITIC_MIN_AXIS_SCORE)

            eval_count = data.get("eval_count", 0)
            eval_ns = data.get("eval_duration", 0)
            tps = (eval_count / (eval_ns / 1e9)) if (eval_count and eval_ns > 0) else 25.0

            self.ui_queue.put((
                "critic_done",
                stat_key_model,
                critic_name,
                passed,
                avg,
                min_ax,
                critique,
                elapsed,
                tps,
                speaker_name,
            ))
            return {
                "critic": critic_name,
                "passed": passed,
                "has_fatal": bool(triggered_defects),
                "avg": avg,
                "min_ax": min_ax,
                "weakest": weakest_axes,
                "critique": critique,
            }
        except Exception:
            elapsed = max(0.05, time.time() - t0)
            self.ui_queue.put((
                "critic_done",
                stat_key_model,
                critic_name,
                False,
                0.0,
                0,
                "Critic parse/timeout — rejecting draft",
                elapsed,
                0.0,
                speaker_name,
            ))
            return {
                "critic": critic_name,
                "passed": False,
                "has_fatal": True,
                "avg": 0.0,
                "min_ax": 0,
                "weakest": ["parse_error"],
                "critique": "Write a natural, specific human Discord reaction directly answering the chat.",
            }

    def _dual_grade_candidate(
        self,
        candidate_text: str,
        speaker_bot: dict,
        valid_items: list[dict],
        length_profile: dict,
    ) -> tuple[bool, bool, float, str]:
        """Method 2: Run BOTH Sage (qwen2.5:3b) and cross-model Vigil (llama3.2:1b or qwen2.5:1.5b)
        in parallel. Neither critic ever shares weights with the speaker!
        """
        sage_bot = CRITIC_BOTS[0]
        vigil_bot = CRITIC_BOTS[1]
        vigil_runtime_model = (
            vigil_bot["alt_model"]
            if speaker_bot["model"] == vigil_bot["model"]
            else vigil_bot["model"]
        )

        self.ui_queue.put((
            "model_state", sage_bot["model"], True, f"Grading {speaker_bot['name']}...", 100, "Active in RAM"
        ))
        self.ui_queue.put((
            "model_state", vigil_bot["model"], True, f"2nd-Opinion {speaker_bot['name']}...", 100, f"Via {vigil_runtime_model}"
        ))

        history_lines = []
        for m in valid_items[-10:]:
            who = "You" if m["kind"] == "user" else m["author"]
            history_lines.append(f"{who}: {m['text']}")
        history_blob = "\n".join(history_lines) if history_lines else "(quiet chat)"

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            fut_sage = pool.submit(
                self._query_single_critic,
                sage_bot["name"],
                sage_bot["model"],
                sage_bot["model"],
                candidate_text,
                speaker_bot["name"],
                speaker_bot["role"],
                history_blob,
                length_profile,
            )
            fut_vigil = pool.submit(
                self._query_single_critic,
                vigil_bot["name"],
                vigil_runtime_model,
                vigil_bot["model"],
                candidate_text,
                speaker_bot["name"],
                speaker_bot["role"],
                history_blob,
                length_profile,
            )
            results = [fut_sage.result(), fut_vigil.result()]

        combined_avg = sum(r["avg"] for r in results) / len(results)
        any_fatal = any(r.get("has_fatal", False) for r in results)
        failures = []
        for r in results:
            if not r["passed"]:
                weak_str = f" [weak: {', '.join(r['weakest'])}]" if r["weakest"] else ""
                failures.append(f"{r['critic']} ({r['avg']:.1f}/10{weak_str}): {r['critique']}")

        if not failures:
            return True, False, combined_avg, "Passed both Sage (3B) & Vigil"

        return False, any_fatal, combined_avg, " | ".join(failures)

    def _can_bot_speak_in_channel(self, bot_name: str, channel: str, is_auto: bool) -> bool:
        if self.bot_busy.get(bot_name, False):
            return False
        if not is_auto:
            return True
        if self._is_bot_on_break(bot_name):
            return False
        if self.settings.get("require_user_start", False) and not self.conversation_started.get(channel, False):
            return False
        turns_without_human = self.ai_turns_since_human.get(channel, 0)
        max_chain = int(self.settings.get("max_ai_chain", 0))
        if max_chain > 0 and turns_without_human >= max_chain:
            return False
        active_others = [
            b["name"] for b in CHAT_BOTS
            if b["name"] != bot_name and not self._is_bot_on_break(b["name"])
        ]
        if active_others and turns_without_human > 0 and self.last_ai_speaker.get(channel) == bot_name:
            return False
        return True

    def start_bot_turn(
        self,
        bot_idx: int,
        question=None,
        is_auto=False,
        phase_tag=None,
        deadline_ts: float | None = None,
    ) -> bool:
        if not self.models_ready:
            return False
        bot = CHAT_BOTS[bot_idx % len(CHAT_BOTS)]
        bot_name = bot["name"]
        if self.bot_busy.get(bot_name, False):
            return False

        channel = self.current_channel or self.default_channel
        self.current_channel = channel
        with self.timeline_lock:
            self.timelines.setdefault(channel, deque(maxlen=160))

        if phase_tag not in ("gn", "gm"):
            if not self._can_bot_speak_in_channel(bot_name, channel, is_auto):
                return False

        start_epoch = self.channel_epoch.get(channel, 0)
        self.bot_busy[bot_name] = True
        self.bot_busy_since[bot_name] = time.time()
        self.bot_staged[bot_name] = None

        if phase_tag == "gn":
            action_label = "Signing off (gn)..."
        elif phase_tag == "gm":
            action_label = "Waking up (gm)..."
        else:
            action_label = "Workshopping draft..."

        rem_sec = max(0, int((deadline_ts - time.time()))) if deadline_ts else 0
        self.ui_queue.put(("model_state", bot["model"], True, action_label, 100, "Active in RAM"))
        if phase_tag not in ("gn", "gm"):
            timing_note = f" (timer: {rem_sec}s remaining)" if rem_sec > 0 else " (immediate)"
            self.ui_queue.put((
                "log",
                f"{bot_name} started workshopping reply{timing_note} — Sage 3B + Vigil revising until >= {CRITIC_MIN_AVG_SCORE}/10..."
            ))

        self.squad_executor.submit(
            self._ask_model_worker,
            channel,
            question,
            is_auto,
            bot_idx % len(CHAT_BOTS),
            phase_tag,
            start_epoch,
            deadline_ts,
        )
        return True

    def _ask_model_worker(
        self,
        channel: str,
        extra_cue,
        is_auto: bool,
        bot_idx: int,
        phase_tag=None,
        start_epoch: int = 0,
        deadline_ts: float | None = None,
    ):
        bot = CHAT_BOTS[bot_idx]
        bot_name = bot["name"]
        model = bot["model"]
        t0 = time.time()
        keep_alive_val = 0 if phase_tag == "gn" else -1

        def call_ollama(temp: float, messages_payload: list[dict], num_predict: int):
            body = {
                "model": model,
                "stream": False,
                "keep_alive": keep_alive_val,
                "options": {
                    "num_ctx": 2048,
                    "num_predict": num_predict,
                    "temperature": temp,
                    "top_p": 0.9,
                    "repeat_penalty": 1.24,
                    "stop": STOP_TOKENS,
                },
                "messages": messages_payload,
            }
            req = urllib.request.Request(
                f"{OLLAMA_BASE}/api/chat",
                json.dumps(body).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                return json.load(resp)

        try:
            best_clean_text = ""
            best_clean_score = 0.0
            best_clean_passed_bar = False
            best_clean_tps = 20.0
            best_soft_text = ""
            best_soft_score = 0.0
            best_soft_tps = 20.0
            highest_seen_score = 0.0
            coach_feedback = ""
            rejected_drafts = []
            revisions_done = 0
            data = {}

            temps = (0.72, 0.82, 0.90, 0.98, 1.04)
            moves = list(bot["moves"])
            random.shuffle(moves)

            for attempt_idx, temp in enumerate(temps):
                # Cancel stale workshop immediately if a new user/Discord message arrived
                if phase_tag is None and self.channel_epoch.get(channel, 0) != start_epoch:
                    self.ui_queue.put(("bot_cancelled", channel, bot_idx))
                    return

                # Stop workshopping early if we already hit the critic bar OR timer expired with a clean candidate
                if attempt_idx > 0 and best_clean_text:
                    if best_clean_passed_bar:
                        break
                    if deadline_ts is not None and time.time() >= deadline_ts:
                        break

                revisions_done = attempt_idx + 1
                self.ui_queue.put((
                    "model_state",
                    bot["model"],
                    True,
                    f"Workshopping v{revisions_done}/{len(temps)}...",
                    100,
                    f"Best: {best_clean_score:.1f}/10" if best_clean_text else "Drafting & grading",
                ))

                banned_phrases = [d[0] for d in rejected_drafts]
                msgs, _last_msg_text, valid_items, lp = self._build_chat_messages(
                    bot_idx,
                    channel,
                    phase_tag=phase_tag,
                    extra_cue=extra_cue,
                    move_hint=moves[attempt_idx % len(moves)],
                    coach_note=coach_feedback if attempt_idx > 0 else None,
                    banned_phrases=banned_phrases,
                )
                num_predict = 18 if phase_tag in ("gn", "gm") else int(lp.get("num_predict", 28))

                if attempt_idx > 0 and rejected_drafts:
                    last_bad, last_sc, last_why = rejected_drafts[-1]
                    retry_cue = (
                        f"(Critics Sage & Vigil REJECTED '{last_bad}' [{last_sc:.1f}/10]: {last_why} "
                        f"Remake a completely different, specific, human first-person reply as {bot_name} in {lp['target_desc']}.)"
                    )
                    if msgs[-1]["role"] == "user":
                        msgs[-1]["content"] += f"\n{retry_cue}"
                    else:
                        msgs.append({"role": "user", "content": retry_cue})

                t_pass = time.time()
                data = call_ollama(temp, msgs, num_predict)
                pass_elapsed = max(0.05, time.time() - t_pass)
                raw = data.get("message", {}).get("content", "")

                if phase_tag in ("gn", "gm"):
                    non_empty = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
                    cleaned = non_empty[0] if non_empty else f"{phase_tag} everyone"
                    best_clean_text = cleaned[:40]
                    best_clean_score = 9.5
                    best_clean_passed_bar = True
                    break

                # Method 1: Hard deterministic anti-placeholder, anti-filler, question-relevance & anti-repetition gates
                passed_hard, cleaned, hard_reason = self._run_hard_authenticity_gates(
                    raw, bot_name, valid_items, rejected_drafts, lp
                )
                if not passed_hard:
                    coach_feedback = hard_reason
                    if cleaned:
                        rejected_drafts.append((cleaned, 2.5, hard_reason))
                    self.ui_queue.put((
                        "log",
                        f"{bot_name} v{revisions_done} blocked by hard gate ({hard_reason}) — workshopping next pass..."
                    ))
                    continue

                # Method 2: Calibrated dual-model defect-interrogators (Sage 3B + cross-model Vigil)
                passed_critics, has_fatal_defect, avg_score, combined_critique = self._dual_grade_candidate(
                    cleaned, bot, valid_items, lp
                )
                highest_seen_score = max(highest_seen_score, avg_score)

                eval_count = data.get("eval_count", 0)
                eval_ns = data.get("eval_duration", 0)
                pass_tps = (eval_count / (eval_ns / 1e9)) if (eval_count and eval_ns > 0) else max(1.0, len(cleaned.split()) * 1.3 / pass_elapsed)

                # Track best hard-gate-clean candidate (both defect-free and soft-fallback tiers)
                if not best_soft_text or avg_score >= best_soft_score:
                    best_soft_text = cleaned
                    best_soft_score = avg_score
                    best_soft_tps = pass_tps

                if not has_fatal_defect and (not best_clean_text or avg_score > best_clean_score):
                    best_clean_text = cleaned
                    best_clean_score = avg_score
                    best_clean_passed_bar = passed_critics
                    best_clean_tps = pass_tps

                if passed_critics:
                    break

                rejected_drafts.append((cleaned, avg_score, combined_critique))
                coach_feedback = combined_critique
                self.ui_queue.put((
                    "log",
                    f"{bot_name} v{revisions_done} '{cleaned}' scored {avg_score:.1f}/10 (< {CRITIC_MIN_AVG_SCORE}/10) — workshopping revision..."
                ))

            if phase_tag is None and self.channel_epoch.get(channel, 0) != start_epoch:
                self.ui_queue.put(("bot_cancelled", channel, bot_idx))
                return

            elapsed = max(0.05, time.time() - t0)
            if not best_clean_text and best_soft_text:
                best_clean_text = best_soft_text
                best_clean_score = best_soft_score
                best_clean_passed_bar = False
                best_clean_tps = best_soft_tps

            if not best_clean_text:
                reason = (
                    f"No valid draft after {revisions_done} workshop passes "
                    f"(best {highest_seen_score:.1f}/10)"
                )
                self.ui_queue.put(("bot_skip", channel, bot_idx, elapsed, reason, start_epoch))
                return

            self.ui_queue.put((
                "bot_staged",
                channel,
                bot_idx,
                best_clean_text,
                elapsed,
                best_clean_tps,
                is_auto,
                phase_tag,
                best_clean_score,
                best_clean_passed_bar,
                revisions_done,
                start_epoch,
            ))
        except Exception as exc:
            elapsed = max(0.05, time.time() - t0)
            self.ui_queue.put(("bot_error", channel, bot_idx, elapsed, str(exc)))

    def _commit_staged_reply(self, bot_idx: int, staged: dict) -> bool:
        bot = CHAT_BOTS[bot_idx]
        b_name = bot["name"]
        ch = staged["channel"]
        text = staged["text"]
        elapsed = staged["elapsed"]
        tps = staged["tps"]
        avg_score = staged["score"]
        revisions = staged["revisions"]
        passed_bar = staged["passed_bar"]

        st = self.model_stats[bot["model"]]
        now_str = time.strftime("%I:%M:%S %p")
        st["turns"] += 1
        st["total_latency"] += elapsed
        st["avg_latency"] = st["total_latency"] / st["turns"]
        st["last_tps"] = tps
        st["last_active"] = now_str
        st["resident"] = True
        st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"

        bar_tag = f"Critics {avg_score:.1f}/10" if passed_bar else f"Best {avg_score:.1f}/10"
        st["note"] = f"Posted ({bar_tag}, v{revisions}) in {elapsed:.1f}s"
        self.log_event(f"{b_name} posted ({bar_tag}, {revisions} pass(es), {tps:.0f} tok/s): {text}")
        meta = f"{now_str} • {bar_tag} (v{revisions})"
        self._post_ai_message(ch, b_name, text, meta, is_phase_msg=False)
        self.bot_staged[b_name] = None
        self.bot_workshop_attempted_epoch[b_name] = self.channel_epoch.get(ch, 0)
        # Allow the other two bots to workshop a fresh reaction to this newly posted message
        for other in CHAT_BOTS:
            if other["name"] != b_name and self.bot_staged.get(other["name"]) is None:
                self.bot_workshop_attempted_epoch[other["name"]] = -1
        return True

    def trigger_next_turn(self):
        if not self.models_ready:
            messagebox.showinfo(APP_NAME, "Models are still installing or warming up. Check the Model Health tab.")
            return
        ch = self.current_channel or self.default_channel
        self.current_channel = ch
        with self.timeline_lock:
            self.timelines.setdefault(ch, deque(maxlen=160))
        self.conversation_started[ch] = True
        self.ai_turns_since_human[ch] = 0
        now_ts = time.time()
        cur_epoch = self.channel_epoch.get(ch, 0)

        # If any bot already has a staged reply ready for this epoch, deliver it immediately!
        for idx, b in enumerate(CHAT_BOTS):
            staged = self.bot_staged.get(b["name"])
            if staged and staged["channel"] == ch and staged["epoch"] == cur_epoch:
                self.bot_break_until[b["name"]] = 0.0
                self._commit_staged_reply(idx, staged)
                self.bot_next_due[b["name"]] = now_ts + self._compute_next_interval_for_bot(b)
                self._render_chat()
                self._refresh_model_cards()
                return

        cue = None if self._has_valid_messages(ch) else "Kick off a casual hangout chat with a specific topic."
        candidates = sorted(
            range(len(CHAT_BOTS)),
            key=lambda i: (self.bot_busy[CHAT_BOTS[i]["name"]], self.bot_next_due[CHAT_BOTS[i]["name"]]),
        )
        for idx in candidates:
            b = CHAT_BOTS[idx]
            if not self.bot_busy[b["name"]]:
                self.bot_break_until[b["name"]] = 0.0
                self.bot_next_due[b["name"]] = now_ts
                self.start_bot_turn(idx, question=cue, is_auto=False, deadline_ts=now_ts)
                break

    def trigger_roundtable(self):
        """Fire ALL 3 AIs (Vex, Nova, and Atlas) simultaneously with immediate delivery."""
        if not self.models_ready:
            messagebox.showinfo(APP_NAME, "Models are still installing or warming up. Check the Model Health tab.")
            return
        ch = self.current_channel or self.default_channel
        self.current_channel = ch
        with self.timeline_lock:
            self.timelines.setdefault(ch, deque(maxlen=160))
        self.conversation_started[ch] = True
        now_ts = time.time()
        cur_epoch = self.channel_epoch.get(ch, 0)
        delivered = 0
        for idx, b in enumerate(CHAT_BOTS):
            b_name = b["name"]
            self.bot_break_until[b_name] = 0.0
            staged = self.bot_staged.get(b_name)
            if staged and staged["channel"] == ch and staged["epoch"] == cur_epoch:
                self._commit_staged_reply(idx, staged)
                self.bot_next_due[b_name] = now_ts + self._compute_next_interval_for_bot(b)
                delivered += 1
            else:
                self.bot_next_due[b_name] = now_ts + (idx * 0.3)
                if not self.bot_busy[b_name]:
                    self.start_bot_turn(idx, question=None, is_auto=False, deadline_ts=self.bot_next_due[b_name])
        if delivered:
            self._render_chat()
            self._refresh_model_cards()
        self.log_event(
            f"Triggered simultaneous 3-AI squad burst (delivered {delivered} staged; remaining workshopping now)."
        )

    def run_health_check_all(self):
        if not self.models_ready:
            return
        self.log_event("Pinging Vex, Nova, Atlas & Critics simultaneously in local RAM...")

        def worker():
            running = get_running_models_map()
            self.ui_queue.put(("ps_snapshot", running))
            for idx, _bot in enumerate(CHAT_BOTS):
                self.ui_queue.put((
                    "health_ping", idx,
                    "Drop one quick, funny hot take about late-night snacks in 5 to 9 words."
                ))

        threading.Thread(target=worker, daemon=True).start()

    def clear_ai_chat(self):
        for b in CHAT_BOTS:
            self.bot_break_until[b["name"]] = 0.0
            self.bot_staged[b["name"]] = None
            self.bot_workshop_attempted_epoch[b["name"]] = -1
        ch = self.current_channel
        with self.timeline_lock:
            if ch in self.timelines:
                self.timelines[ch].clear()
        if ch:
            self._bump_channel_epoch(ch, clear_staged=True)
            self.ingested_message_keys.pop(ch, None)
            self.ingested_message_order.pop(ch, None)
            self.last_ai_speaker.pop(ch, None)
            self.ai_turns_since_human[ch] = 0
            self.conversation_started[ch] = False
        self._render_chat()
        self.log_event("Cleared chat history for current channel.")

    def _on_prompt_enter(self, _):
        q = self.prompt_entry.get().strip()
        if not q:
            return
        ch = self.current_channel or self.default_channel
        self.current_channel = ch
        now_ts = time.time()
        now_str = time.strftime("%I:%M %p").lstrip("0")
        with self.timeline_lock:
            tl = self.timelines.setdefault(ch, deque(maxlen=160))
            tl.append({
                "kind": "user",
                "author": "You",
                "when": now_str,
                "text": q,
                "meta": "",
            })
        self.conversation_started[ch] = True
        self.ai_turns_since_human[ch] = 0
        self.last_message_ts[ch] = now_ts
        for b in CHAT_BOTS:
            self.bot_break_until[b["name"]] = 0.0
        self._bump_channel_epoch(ch, clear_staged=True)
        self._wake_squad_timers_for_new_message(now_ts, channel=ch)
        self.prompt_entry.delete(0, "end")
        self._render_chat()
        self.log_event(f"You posted in #{ch}: {q[:60]} — all 3 bots started workshopping replies now.")

    # -------------------- Main UI Event Loop --------------------
    def log_event(self, text):
        stamp = time.strftime("%I:%M:%S %p")
        self.activity_log.append(f"[{stamp}] {text}")
        if hasattr(self, "log_text"):
            self.log_text.config(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.insert("end", "\n".join(self.activity_log) + "\n")
            self.log_text.see("end")
            self.log_text.config(state="disabled")

    def _apply_ps_snapshot(self, running_map):
        resident_unique = 0
        total_ram = 0
        for _, m, _ in UNIQUE_PULL_MODELS:
            for r_name, r_mb in running_map.items():
                if r_name == m or r_name.startswith(m + ":"):
                    resident_unique += 1
                    total_ram += r_mb
                    break

        for bot in BOTS:
            m = bot["model"]
            b_name = bot["name"]
            st = self.model_stats[m]
            matched_ram = None
            for r_name, r_mb in running_map.items():
                if r_name == m or r_name.startswith(m + ":"):
                    matched_ram = r_mb
                    break
            is_busy_now = self.bot_busy.get(b_name, False)
            if matched_ram is not None:
                st["resident"] = True
                st["ram_mb"] = matched_ram
                if st["installed"] and not is_busy_now and "Signing off" not in st["status"] and "Waking up" not in st["status"]:
                    st["status"] = f"Running in RAM ({matched_ram} MB)" if matched_ram else "Running in RAM (Live)"
            else:
                st["resident"] = False
                st["ram_mb"] = 0
                if st["installed"] and "Signed off" not in st["status"] and not is_busy_now:
                    st["status"] = "Installed (Standby)"

        badge_txt = (
            f"RAM: {resident_unique}/{len(UNIQUE_PULL_MODELS)} ({total_ram} MB)"
            if total_ram
            else f"RAM: {resident_unique}/{len(UNIQUE_PULL_MODELS)}"
        )
        self.resident_badge.config(
            text=badge_txt,
            fg="#57f287" if resident_unique == len(UNIQUE_PULL_MODELS) else "#fee75c"
        )

    def _refresh_model_cards(self):
        now_ts = time.time()
        for bot in BOTS:
            m = bot["model"]
            b_name = bot["name"]
            st = self.model_stats[m]
            w = self.model_card_widgets[m]
            dot, _ = self.sidebar_pills[m]

            brk_rem = int(self.bot_break_until.get(b_name, 0.0) - now_ts)
            status = st["status"]
            if brk_rem > 0 and not self.bot_busy.get(b_name, False) and "Signed off" not in status:
                status = f"On break ({brk_rem // 60}m {brk_rem % 60:02d}s)"
                color = "#fee75c"
            elif "Drafting" in status or "Grading" in status or "2nd-Opinion" in status or "Signing off" in status or "Waking up" in status:
                color = "#5865f2"
            elif "Signed off" in status:
                color = "#949ba4"
            elif st["resident"] or "Running in RAM" in status:
                color = "#57f287"
            elif st["installed"]:
                color = "#fee75c"
            elif "Downloading" in status:
                color = "#fee75c"
            else:
                color = "#ed4245" if "Error" in status else "#949ba4"

            dot.config(fg=color)
            w["state"].config(text=f"Status: {status}", fg=color)
            w["pbar"]["value"] = st["progress_pct"]
            avg_txt = f"{st['avg_latency']:.1f}s" if st["turns"] else "--"
            tps_txt = f"{st['last_tps']:.1f} tok/s" if st["turns"] else "--"
            w["metrics"].config(text=f"Turns: {st['turns']}  |  Avg: {avg_txt}  |  Speed: {tps_txt}")
            w["note"].config(text=f"Last: {st['last_active']} • {st['note']}")

    def _render_chat(self):
        ch = self.current_channel or self.default_channel
        self.heading_lbl.config(text=f"# {ch}")
        self.chat_text.config(state="normal")
        self.chat_text.delete("1.0", "end")

        with self.timeline_lock:
            items = list(self.timelines.get(ch, []))

        if not items:
            self.chat_text.insert(
                "end",
                "Vex, Nova, Atlas + Sage (3B) & Vigil (Calibrated Critics) are live in local RAM.\n"
                "All 3 conversational AIs run concurrently on independent timers & sync automatically with Discord!\n",
                "empty_hint",
            )
        else:
            prev_key = None
            for item in items:
                kind = item["kind"]
                author = item["author"]
                when = item["when"]
                text = item["text"]
                meta = item.get("meta", "")
                group_key = (kind, author)

                if group_key != prev_key:
                    if kind == "user":
                        self.chat_text.insert("end", f"{author} ", "you_author")
                        self.chat_text.insert("end", " YOU ", "you_badge")
                        self.chat_text.insert("end", f"  {when}\n", "time")
                    elif kind == "discord":
                        self.chat_text.insert("end", f"{author} ", "discord_author")
                        self.chat_text.insert("end", " DISCORD ", "discord_badge")
                        self.chat_text.insert("end", f"  {when}\n", "time")
                    else:
                        tag = f"bot_{author}" if f"bot_{author}" in self.chat_text.tag_names() else "author"
                        self.chat_text.insert("end", f"{author} ", tag)
                        self.chat_text.insert("end", " AI ", "bot_badge")
                        self.chat_text.insert("end", f"  {meta}\n", "meta")
                    prev_key = group_key

                self.chat_text.insert("end", f"{text}\n", "msg")

        self.chat_text.config(state="disabled")
        self.chat_text.see("end")

    def _post_ai_message(self, ch: str, bot_name: str, text: str, meta: str, is_phase_msg: bool = False):
        if not is_valid_chat_text(text):
            return
        now_ts = time.time()
        now_str = time.strftime("%I:%M %p").lstrip("0")
        with self.timeline_lock:
            self.timelines.setdefault(ch, deque(maxlen=160)).append({
                "kind": "ai",
                "author": bot_name,
                "when": now_str,
                "text": text,
                "meta": meta,
            })
        self.last_ai_speaker[ch] = bot_name
        self.last_message_ts[ch] = now_ts
        if not is_phase_msg:
            self.ai_turns_since_human[ch] = self.ai_turns_since_human.get(ch, 0) + 1

        if not is_phase_msg and random.random() < 0.10:
            break_sec = random.uniform(120.0, 180.0)
            self.bot_break_until[bot_name] = time.time() + break_sec
            mins = int(break_sec // 60)
            secs = int(break_sec % 60)
            self.log_event(
                f"Rolled 1/10 individual break for {bot_name}: {bot_name} stepped away for {mins}m {secs:02d}s (others stay active)."
            )

    def _tick(self):
        chat_dirty = False
        cards_dirty = False
        now_ts = time.time()

        if self.models_ready and not self.setup_running and (now_ts - self.last_ps_poll) >= 8.0:
            self.last_ps_poll = now_ts
            threading.Thread(
                target=lambda: self.ui_queue.put(("ps_snapshot", get_running_models_map())),
                daemon=True,
            ).start()

        while not self.ui_queue.empty():
            ev = self.ui_queue.get()
            kind = ev[0]

            if kind == "cmd":
                cmd = ev[1]
                if cmd == "show":
                    self.show_window()
                elif cmd == "next_turn":
                    self.trigger_next_turn()
                elif cmd == "roundtable":
                    self.trigger_roundtable()
                elif cmd == "toggle_auto":
                    self.auto_var.set(not self.auto_var.get())
                    self._on_toggle_auto()
                elif cmd == "sync_models":
                    self.trigger_model_sync()
                elif cmd == "quit":
                    self.quit_app()
                    return

            elif kind == "status":
                _, msg, pct = ev
                self.status_lbl.config(text=msg)
                self.global_progress["value"] = pct

            elif kind == "engine":
                _, online, label = ev
                self.ollama_online = online
                self.ollama_status = label
                self.engine_badge.config(
                    text=f"Ollama: {label}",
                    fg="#57f287" if online else "#ed4245"
                )

            elif kind == "discord_state":
                _, connected, ch_label = ev
                was_connected = self.discord_connected
                prev_label = self.discord_channel_label
                self.discord_connected = connected
                self.discord_channel_label = ch_label
                if connected:
                    self.discord_badge.config(text=f"Discord: {ch_label[:22]}", fg="#57f287")
                    if not was_connected or prev_label != ch_label:
                        self.log_event(f"Auto-synced with Discord channel: '{ch_label}'.")
                    if self.current_channel != ch_label:
                        self.current_channel = ch_label
                        with self.timeline_lock:
                            self.timelines.setdefault(ch_label, deque(maxlen=160))
                        chat_dirty = True
                else:
                    self.discord_badge.config(text="Discord: Not open", fg="#949ba4")

            elif kind == "ps_snapshot":
                self._apply_ps_snapshot(ev[1])
                cards_dirty = True

            elif kind == "log":
                self.log_event(ev[1])

            elif kind == "notify":
                self._notify_tray(ev[1], ev[2])

            elif kind == "models_ready":
                self.models_ready = ev[1]
                for bot in BOTS:
                    self.model_stats[bot["model"]]["installed"] = True
                cards_dirty = True

            elif kind == "model_state":
                _, model, installed, status, pct, note = ev
                st = self.model_stats[model]
                st["installed"] = installed
                st["status"] = status
                st["progress_pct"] = pct
                st["note"] = note
                cards_dirty = True

            elif kind == "ocr_batch":
                _, ch, batch = ev
                added = self._ingest_discord_lines(ch, batch)
                if self.current_channel != ch:
                    self.current_channel = ch
                    chat_dirty = True
                if added > 0:
                    last_a, _, last_t = batch[-1]
                    self.log_event(f"[Discord #{ch}] +{added} msg(s) • latest {last_a}: {last_t[:65]}")
                    chat_dirty = True
                elif batch:
                    chat_dirty = True

            elif kind == "health_ping":
                _, idx, prompt = ev
                ch = self.current_channel or self.default_channel
                self.current_channel = ch
                with self.timeline_lock:
                    self.timelines.setdefault(ch, deque(maxlen=160))
                self.bot_next_due[CHAT_BOTS[idx]["name"]] = now_ts
                self.start_bot_turn(idx, question=prompt, is_auto=False, deadline_ts=now_ts)

            elif kind == "critic_done":
                _, c_model, c_name, passed, avg_sc, min_ax, feedback, c_elapsed, c_tps, target_name = ev
                cst = self.model_stats[c_model]
                cst["turns"] += 1
                cst["total_latency"] += c_elapsed
                cst["avg_latency"] = cst["total_latency"] / cst["turns"]
                if c_tps > 0:
                    cst["last_tps"] = c_tps
                cst["last_active"] = time.strftime("%I:%M:%S %p")
                cst["resident"] = True
                cst["status"] = f"Running in RAM ({cst['ram_mb']} MB)" if cst["ram_mb"] else "Running in RAM (Live)"
                cst["note"] = f"{target_name}: {avg_sc:.1f}/10 (min {min_ax}) — {feedback[:28]}"
                verdict = "Approved" if passed else "Needs work"
                self.log_event(f"[{c_name}] {verdict} {target_name} ({avg_sc:.1f}/10, min {min_ax}): {feedback}")
                cards_dirty = True

            elif kind == "bot_cancelled":
                _, ch, bot_idx = ev
                bot = CHAT_BOTS[bot_idx]
                b_name = bot["name"]
                st = self.model_stats[bot["model"]]
                self.bot_busy[b_name] = False
                st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"
                st["note"] = "Restarting workshop on new message"
                cards_dirty = True

            elif kind == "bot_skip":
                _, ch, bot_idx, elapsed, reason, skip_epoch = ev
                bot = CHAT_BOTS[bot_idx]
                b_name = bot["name"]
                st = self.model_stats[bot["model"]]
                self.bot_busy[b_name] = False
                # Clear epoch lock so the bot automatically retries on its next timer window instead of freezing
                self.bot_workshop_attempted_epoch[b_name] = -1
                self.bot_next_due[b_name] = time.time() + random.uniform(7.0, 13.0)
                st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"
                st["note"] = f"Retrying in ~10s ({elapsed:.1f}s)"
                self.log_event(f"{b_name} paused ({reason}) — scheduled fresh workshop pass.")
                cards_dirty = True

            elif kind == "bot_error":
                _, ch, bot_idx, elapsed, err = ev
                bot = CHAT_BOTS[bot_idx]
                b_name = bot["name"]
                st = self.model_stats[bot["model"]]
                self.bot_busy[b_name] = False
                self.bot_next_due[b_name] = time.time() + 5.0
                st["status"] = "Error"
                st["note"] = err[:40]
                self.log_event(f"{b_name} error ({elapsed:.1f}s): {err[:60]}")
                cards_dirty = True

            elif kind == "bot_staged":
                _, ch, bot_idx, text, elapsed, tps, is_auto, phase_tag, avg_score, passed_bar, revisions, staged_epoch = ev
                bot = CHAT_BOTS[bot_idx]
                b_name = bot["name"]
                st = self.model_stats[bot["model"]]
                self.bot_busy[b_name] = False
                now_str = time.strftime("%I:%M:%S %p")

                if phase_tag == "gn":
                    st["turns"] += 1
                    st["total_latency"] += elapsed
                    st["avg_latency"] = st["total_latency"] / st["turns"]
                    st["last_tps"] = tps
                    st["last_active"] = now_str
                    self.signed_off_models.add(bot["model"])
                    st["resident"] = False
                    st["ram_mb"] = 0
                    st["status"] = "Signed off (gn)"
                    st["note"] = f"Said gn at {now_str} & unloaded"
                    self.log_event(f"{b_name} said gn and went offline for the night.")
                    meta = f"{now_str} • gn sign-off • {elapsed:.1f}s"
                    self._post_ai_message(ch, b_name, text, meta, is_phase_msg=True)
                    chat_dirty = True
                    if len(self.signed_off_models) >= len(CHAT_BOTS):
                        for cbot in CRITIC_BOTS:
                            self.signed_off_models.add(cbot["model"])
                            cst = self.model_stats[cbot["model"]]
                            cst["resident"] = False
                            cst["ram_mb"] = 0
                            cst["status"] = "Signed off (gn)"
                            cst["note"] = f"Offline for night at {now_str}"
                        self.log_event("Vex, Nova, Atlas, Sage & Vigil have signed off. Entering sleep mode.")
                        self._notify_tray(APP_NAME, "AI squad said goodnight and logged off.")
                elif phase_tag == "gm":
                    st["turns"] += 1
                    st["total_latency"] += elapsed
                    st["avg_latency"] = st["total_latency"] / st["turns"]
                    st["last_tps"] = tps
                    st["last_active"] = now_str
                    self.woken_up_models.add(bot["model"])
                    st["resident"] = True
                    st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"
                    st["note"] = f"Said gm at {now_str} & online"
                    self.log_event(f"{b_name} said gm and is live in RAM.")
                    meta = f"{now_str} • gm check-in • {elapsed:.1f}s"
                    self._post_ai_message(ch, b_name, text, meta, is_phase_msg=True)
                    chat_dirty = True
                    if len(self.woken_up_models) >= len(CHAT_BOTS):
                        for cbot in CRITIC_BOTS:
                            self.woken_up_models.add(cbot["model"])
                            cst = self.model_stats[cbot["model"]]
                            cst["resident"] = True
                            cst["status"] = "Running in RAM (Live)"
                            cst["note"] = f"Critic online at {now_str}"
                        self.ai_turns_since_human[ch] = 0
                        self.log_event("Vex, Nova, Atlas, Sage & Vigil are awake and running in RAM!")
                        self._notify_tray("Good Morning", "All squad & critic models are live in RAM!")
                else:
                    cur_ep = self.channel_epoch.get(ch, 0)
                    if staged_epoch != cur_ep:
                        st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"
                        cards_dirty = True
                        continue

                    staged_obj = {
                        "epoch": staged_epoch,
                        "channel": ch,
                        "text": text,
                        "score": avg_score,
                        "passed_bar": passed_bar,
                        "revisions": revisions,
                        "elapsed": elapsed,
                        "tps": tps,
                        "is_auto": is_auto,
                    }
                    self.bot_staged[b_name] = staged_obj
                    self.bot_workshop_attempted_epoch[b_name] = staged_epoch
                    rem_wait = self.bot_next_due[b_name] - now_ts
                    if rem_wait <= 0.15 or not is_auto:
                        self._commit_staged_reply(bot_idx, staged_obj)
                        self.bot_next_due[b_name] = now_ts + self._compute_next_interval_for_bot(bot)
                        chat_dirty = True
                    else:
                        st["status"] = f"Running in RAM ({st['ram_mb']} MB)" if st["ram_mb"] else "Running in RAM (Live)"
                        st["note"] = f"Staged ({avg_score:.1f}/10, v{revisions}) — posts in {int(rem_wait)}s"
                        self.log_event(
                            f"{b_name} staged reply ({avg_score:.1f}/10 in {revisions} pass(es)) — waiting {rem_wait:.1f}s for timer."
                        )
                cards_dirty = True

        sched_phase, _ = self._schedule_phase_state()
        active_breaks = {
            b["name"]: int(self.bot_break_until.get(b["name"], 0.0) - now_ts)
            for b in CHAT_BOTS
            if self._is_bot_on_break(b["name"], now_ts)
        }
        all_bots_on_break = len(active_breaks) >= len(CHAT_BOTS)
        if active_breaks:
            cards_dirty = True

        if sched_phase == "shutdown":
            if not self.shutdown_phase:
                self.shutdown_phase = True
                self.log_event("Entered ~11 PM shutdown phase: Vex, Nova & Atlas are saying gn and unloading.")
            if self.models_ready and not self._any_chat_bot_busy() and (now_ts - self.last_phase_msg_ts) >= 2.5:
                target_ch = self.current_channel or self.default_channel
                with self.timeline_lock:
                    self.timelines.setdefault(target_ch, deque(maxlen=160))
                self.current_channel = target_ch
                for idx, bot in enumerate(CHAT_BOTS):
                    if bot["model"] not in self.signed_off_models:
                        self.last_phase_msg_ts = now_ts
                        self.start_bot_turn(idx, question=None, is_auto=False, phase_tag="gn")
                        break

        elif sched_phase == "wakeup":
            if not self.wakeup_phase:
                self.wakeup_phase = True
                self.log_event("Entered ~8 AM wake-up phase: Vex, Nova & Atlas are reloading & saying gm.")
            if self.models_ready and not self._any_chat_bot_busy() and (now_ts - self.last_phase_msg_ts) >= 2.5:
                target_ch = self.current_channel or self.default_channel
                with self.timeline_lock:
                    self.timelines.setdefault(target_ch, deque(maxlen=160))
                self.current_channel = target_ch
                for idx, bot in enumerate(CHAT_BOTS):
                    if bot["model"] not in self.woken_up_models:
                        self.last_phase_msg_ts = now_ts
                        self.start_bot_turn(idx, question=None, is_auto=False, phase_tag="gm")
                        break

        elif sched_phase == "asleep":
            pass

        elif self.auto_var.get() and self.models_ready and not all_bots_on_break:
            ch = self.current_channel or self.default_channel
            with self.timeline_lock:
                self.timelines.setdefault(ch, deque(maxlen=160))
            has_msgs = self._has_valid_messages(ch)
            cur_epoch = self.channel_epoch.get(ch, 0)
            for idx, bot in enumerate(CHAT_BOTS):
                b_name = bot["name"]
                staged = self.bot_staged.get(b_name)
                if staged is not None and (staged["channel"] != ch or staged["epoch"] != cur_epoch):
                    self.bot_staged[b_name] = None
                    staged = None

                # 1. If a staged reply is ready and the bot's countdown timer hit 0s, deliver it now!
                if staged is not None and now_ts >= self.bot_next_due[b_name]:
                    if self._can_bot_speak_in_channel(b_name, ch, is_auto=True):
                        self._commit_staged_reply(idx, staged)
                        self.bot_next_due[b_name] = now_ts + self._compute_next_interval_for_bot(bot)
                        chat_dirty = True
                        cards_dirty = True
                    else:
                        self.bot_next_due[b_name] = now_ts + 2.5
                    continue

                # 2. Zero-Idle Watchdog: if timer reached 0s with no staged reply, unlock epoch so it never stalls at 0s
                if (
                    staged is None
                    and not self.bot_busy[b_name]
                    and now_ts >= self.bot_next_due[b_name]
                    and self.bot_workshop_attempted_epoch.get(b_name, -1) == cur_epoch
                ):
                    self.bot_workshop_attempted_epoch[b_name] = -1

                # 3. Start pre-drafting & workshopping immediately at the BEGINNING of the timer!
                if (
                    staged is None
                    and not self.bot_busy[b_name]
                    and self.bot_workshop_attempted_epoch.get(b_name, -1) != cur_epoch
                ):
                    if self._can_bot_speak_in_channel(b_name, ch, is_auto=True):
                        if self.bot_next_due[b_name] <= now_ts:
                            self.bot_next_due[b_name] = now_ts + self._compute_next_interval_for_bot(bot)
                        cue = None if has_msgs else "Start a casual hangout chat with a specific, relatable topic."
                        self.start_bot_turn(
                            idx,
                            question=cue,
                            is_auto=True,
                            phase_tag=None,
                            deadline_ts=self.bot_next_due[b_name],
                        )

        ch = self.current_channel or self.default_channel
        waiting_for_start = (
            self.settings.get("require_user_start", False)
            and not self.conversation_started.get(ch, False)
        )

        busy_names = [b["name"] for b in CHAT_BOTS if self.bot_busy[b["name"]]]
        if busy_names:
            details = ", ".join(
                f"{name} ({now_ts - self.bot_busy_since[name]:.1f}s)"
                for name in busy_names
            )
            self.typing_lbl.config(
                text=f"● Active concurrently: {details} — Sage 3B & Vigil interrogating (>={CRITIC_MIN_AVG_SCORE}/10)..."
            )
            self._update_tray_visual("#5865f2", f"{APP_NAME} — {', '.join(busy_names)} + 2 Critics active")
        elif sched_phase == "shutdown":
            rem_bots = [b["name"] for b in CHAT_BOTS if b["model"] not in self.signed_off_models]
            self.typing_lbl.config(text=f"● Nightly shutdown (~11 PM): waiting for {', '.join(rem_bots)} to say gn...")
            self._update_tray_visual("#fee75c", f"{APP_NAME} — Nightly goodnight sign-off")
        elif sched_phase == "wakeup":
            rem_bots = [b["name"] for b in CHAT_BOTS if b["model"] not in self.woken_up_models]
            self.typing_lbl.config(text=f"● Morning check-in (~8 AM): waiting for {', '.join(rem_bots)} to say gm...")
            self._update_tray_visual("#fee75c", f"{APP_NAME} — Morning good-morning check-in")
        elif self.setup_running:
            self.typing_lbl.config(text="● Loading Vex, Nova, Atlas & Sage (3B) into local RAM simultaneously...")
            self._update_tray_visual("#fee75c", f"{APP_NAME} — Loading models...")
        elif sched_phase == "asleep":
            self.typing_lbl.config(text="● Nighttime sleep mode active (models unloaded until ~8:00 AM)")
            self._update_tray_visual("#949ba4", f"{APP_NAME} — Sleeping until ~8:00 AM")
        elif all_bots_on_break:
            min_rem = min(active_breaks.values())
            self.typing_lbl.config(text=f"● All bots on individual break — next returns in {min_rem // 60}m {min_rem % 60:02d}s")
            self._update_tray_visual("#57f287", f"{APP_NAME} — All bots on break ({min_rem}s)")
        elif active_breaks:
            brk_str = ", ".join(f"{k} ({v // 60}m {v % 60:02d}s)" for k, v in active_breaks.items())
            self.typing_lbl.config(text=f"● Individual break: {brk_str} • remaining squad active")
            if self.models_ready:
                self._update_tray_visual("#57f287", f"{APP_NAME} — Squad Live (1+ on break)")
        elif waiting_for_start and self.models_ready:
            self.typing_lbl.config(text="● Ready in RAM — type a message below or post in Discord to wake all 3 timers.")
            self._update_tray_visual("#57f287", f"{APP_NAME} — Ready (Waiting for you)")
        else:
            self.typing_lbl.config(text="")
            if self.models_ready:
                self._update_tray_visual("#57f287", f"{APP_NAME} — Concurrent Squad Live")

        timer_parts = []
        for b in CHAT_BOTS:
            b_name = b["name"]
            rem_t = max(0, int(self.bot_next_due[b_name] - now_ts))
            staged = self.bot_staged.get(b_name)
            if self.bot_busy[b_name]:
                timer_parts.append(f"{b_name}: {rem_t}s (workshopping)")
            elif self._is_bot_on_break(b_name, now_ts):
                rem_b = max(0, int(self.bot_break_until[b_name] - now_ts))
                timer_parts.append(f"{b_name}: brk {rem_b}s")
            elif staged is not None:
                timer_parts.append(f"{b_name}: {rem_t}s (ready {staged['score']:.1f})")
            else:
                timer_parts.append(f"{b_name}: {rem_t}s")
        timers_summary = "  |  ".join(timer_parts)

        max_chain = int(self.settings.get("max_ai_chain", 0))
        if sched_phase == "shutdown":
            self.next_turn_lbl.config(text=f"Shutdown phase: saying gn ({len(self.signed_off_models)}/{len(BOTS)} left)")
        elif sched_phase == "wakeup":
            self.next_turn_lbl.config(text=f"Wake-up phase: saying gm ({len(self.woken_up_models)}/{len(BOTS)} online)")
        elif sched_phase == "asleep":
            self.next_turn_lbl.config(text="Sleeping until ~8:00 AM")
        elif waiting_for_start:
            self.next_turn_lbl.config(text="Waiting for you or Discord...")
        elif not self.auto_var.get():
            self.next_turn_lbl.config(text=f"Paused • {timers_summary}")
        elif max_chain > 0 and self.ai_turns_since_human.get(ch, 0) >= max_chain:
            self.next_turn_lbl.config(text="Waiting for new message...")
        else:
            self.next_turn_lbl.config(text=f"Timers: {timers_summary}")

        if cards_dirty:
            self._refresh_model_cards()
        if chat_dirty:
            self._render_chat()

        self.root.after(150, self._tick)


def main():
    root = tk.Tk()
    DiscordMirrorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
