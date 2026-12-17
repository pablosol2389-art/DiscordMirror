"""Log visible Discord messages by OCR (Windows) with automatic format-aware
cropping, username/timestamp header parsing, and strict once-per-message deduplication.

Screenshots stay in memory and are never saved to disk.
"""
import ctypes
import os
import re
import shutil
import sys
import time
import tkinter as tk
from collections import deque
from ctypes import wintypes

import mss
import pytesseract
from PIL import Image, ImageOps
from rapidfuzz import fuzz


def _find_tesseract():
    bases = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            bases.append(meipass)
        bases.append(os.path.dirname(sys.executable))
    else:
        bases.append(os.path.dirname(os.path.abspath(__file__)))

    candidates = []
    for base in bases:
        candidates.append(os.path.join(base, "tesseract", "tesseract.exe"))
    candidates.extend([
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
    ])

    for path in candidates:
        if path and os.path.exists(path):
            tessdata_dir = os.path.join(os.path.dirname(path), "tessdata")
            if os.path.isdir(tessdata_dir):
                os.environ.setdefault("TESSDATA_PREFIX", tessdata_dir)
            return path
    found = shutil.which("tesseract")
    return found if found else candidates[0]


TESSERACT_CMD = _find_tesseract()
pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
OUTPUT = "discord_log.txt"
KEEP = 35       # hold up to this many newest messages per channel
INTERVAL = 1.5  # seconds between captures for tight live sync

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
try:
    dwmapi = ctypes.windll.dwmapi
except Exception:
    dwmapi = None

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # correct pixels on scaled screens
except Exception:
    pass

# Matches Discord message headers even when guild badges, boost icons, or OCR artifacts sit between name & timestamp:
# e.g. "GATINHO JEDAI BR SEAF 12:13 pm", "Samantha '@ GGG (0) & 12:13 pm", "Name Today at 3:42 PM", "Name — 12/15/26, 3:42 PM"
# Case-sensitive outer pattern prevents lowercase prose words from matching uppercase guild tags.
HEADER = re.compile(
    r"^(?:[^A-Za-z0-9_@]{1,4}\s+)?(?P<prefix>.{1,56}?)\s+"
    r"(?P<when>(?:(?i:Today|Yesterday)\s+(?i:at)\s+|\d{1,2}/\d{1,2}/\d{2,4},?\s*)?"
    r"\d{1,2}:\d{2}(?::\d{2})?\s*(?i:[AP]M))(?:\s*•.*)?$"
)

# Standalone timestamp pattern (used when OCR splits a header line or places timestamp at end)
TIMESTAMP_TAIL_RE = re.compile(
    r"(?P<when>(?:(?i:Today|Yesterday)\s+(?i:at)\s+|\d{1,2}/\d{1,2}/\d{2,4},?\s*)?"
    r"\d{1,2}:\d{2}(?::\d{2})?\s*(?i:[AP]M))(?:\s*•.*)?$"
)

PROSE_TIME_PREPS_RE = re.compile(
    r"\b(?:at|around|by|until|till|before|after|from|since|for|to|about|maybe|like|past|near|between|is|was|are|were)\s*$",
    re.I,
)

# Inline Discord reply-quote preview lines above a message (e.g. "┌ @aeri Nuh uh", "(— @SinsNotFound #BR GGG")
REPLY_PREVIEW_RE = re.compile(
    r"^(?:[┌╭├|(\[\\/_~=\-—–]{1,4}\s*[&*@•]?\s*@?[A-Za-z0-9_.\-]{2,32}\b|@\w+\s+(?:@[A-Z0-9]{2,6}\s+)?\S+)",
    re.I,
)

IGNORED_PHRASES = (
    "(no channel messages captured yet)",
    "(response is inaccessible due to lack of channel messages)",
    "(no messages yet)",
    "</transcript>",
    "<transcript>",
    "</chat_history>",
    "<chat_history>",
    "vex, nova, and atlas are standing by",
    "vex, nova, atlas & sage",
    "vex, nova, atlas + sage",
    "type a message below",
    "mark as read",
    "jump to present",
    "you're viewing older messages",
    "several people are typing",
)

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _get_window_rect_exact(hwnd):
    r = wintypes.RECT()
    if dwmapi is not None:
        try:
            res = dwmapi.DwmGetWindowAttribute(
                hwnd, wintypes.DWORD(9), ctypes.byref(r), ctypes.sizeof(r)
            )
            if res == 0 and (r.right - r.left) > 100 and (r.bottom - r.top) > 100:
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _is_discord_title(title: str) -> bool:
    if not title:
        return False
    t = title.strip()
    if t.startswith("Discord Mirror"):
        return False
    if t == "Discord" or t.endswith(" - Discord"):
        return True
    if " - Discord - " in t:
        return True
    return False


def find_discord_window():
    """Find the topmost visible Discord window (even if Discord Mirror is in the foreground).
    Returns (hwnd, title, (left, top, right, bottom)) or None.
    """
    fg = user32.GetForegroundWindow()
    if fg and user32.IsWindowVisible(fg) and not user32.IsIconic(fg):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(fg, buf, 256)
        if _is_discord_title(buf.value):
            rect = _get_window_rect_exact(fg)
            if (rect[2] - rect[0]) > 200 and (rect[3] - rect[1]) > 200:
                return fg, buf.value, rect

    found = []

    def enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0 or length > 250:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if _is_discord_title(title):
            rect = _get_window_rect_exact(hwnd)
            if (rect[2] - rect[0]) > 200 and (rect[3] - rect[1]) > 200:
                found.append((hwnd, title, rect))
                return False
        return True

    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return found[0] if found else None


def discord_window():
    """Return the window rectangle of Discord if open and not minimized, else None."""
    info = find_discord_window()
    return info[2] if info else None


def capture_window_image(hwnd, rect, screen=None, exclude_rect=None):
    """Capture Discord window image even if covered by another window (PrintWindow PW_RENDERFULLCONTENT),
    falling back to mss screen grab (masking any overlapping window rect if provided).
    """
    left, top, right, bottom = rect
    width = right - left
    height = bottom - top
    if width <= 50 or height <= 50:
        return None

    try:
        hwnd_dc = user32.GetWindowDC(hwnd)
        if hwnd_dc:
            mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
            bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
            old_bmp = gdi32.SelectObject(mem_dc, bmp)
            ok = user32.PrintWindow(hwnd, mem_dc, 2)  # PW_RENDERFULLCONTENT = 2
            if ok:
                bmi = BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.biWidth = width
                bmi.biHeight = -height
                bmi.biPlanes = 1
                bmi.biBitCount = 24
                bmi.biCompression = 0
                stride = ((width * 3 + 3) & ~3)
                buf_size = stride * height
                raw = ctypes.create_string_buffer(buf_size)
                bits = gdi32.GetDIBits(mem_dc, bmp, 0, height, raw, ctypes.byref(bmi), 0)
                gdi32.SelectObject(mem_dc, old_bmp)
                gdi32.DeleteObject(bmp)
                gdi32.DeleteDC(mem_dc)
                user32.ReleaseDC(hwnd, hwnd_dc)
                if bits:
                    img = Image.frombuffer("RGB", (width, height), raw, "raw", "BGR", stride, 1)
                    extrema = img.resize((32, 32)).getextrema()
                    if any(hi > 12 for (_lo, hi) in extrema):
                        return img
            else:
                gdi32.SelectObject(mem_dc, old_bmp)
                gdi32.DeleteObject(bmp)
                gdi32.DeleteDC(mem_dc)
                user32.ReleaseDC(hwnd, hwnd_dc)
    except Exception:
        pass

    try:
        if screen is not None:
            shot = screen.grab((left, top, right, bottom))
            img = Image.frombytes("RGB", shot.size, shot.rgb)
        else:
            with mss.mss() as sct:
                shot = sct.grab((left, top, right, bottom))
                img = Image.frombytes("RGB", shot.size, shot.rgb)

        if exclude_rect is not None:
            ex_l = max(0, exclude_rect[0] - left)
            ex_t = max(0, exclude_rect[1] - top)
            ex_r = min(width, exclude_rect[2] - left)
            ex_b = min(height, exclude_rect[3] - top)
            if ex_r > ex_l and ex_b > ex_t:
                mask = Image.new("RGB", (ex_r - ex_l, ex_b - ex_t), (49, 51, 56))
                img.paste(mask, (ex_l, ex_t))
        return img
    except Exception:
        return None


def auto_crop_discord_message_column(full_img, scale: float = 1.0, custom_margins=None):
    """Automatically crop Discord's active message column (trimming left server/channel sidebars,
    top channel bar, bottom input box, right member sidebar, and masking left avatar icons)
    so OCR reads ONLY the username headers and message body text.
    """
    if full_img is None:
        return None, (0, 0, 0, 0)

    w, h = full_img.size
    s = max(1.0, float(scale or 1.0))

    if custom_margins is not None:
        l, t, r, b = (int(m * s) for m in custom_margins)
        if w - l - r < 140:
            l = min(l, int(w * 0.30))
            r = min(r, int(20 * s))
        if h - t - b < 90:
            t = min(t, int(80 * s))
            b = min(b, int(76 * s))
        mask_avatars = False
    else:
        if w >= int(1150 * s):
            l = int(312 * s)
            r = int(244 * s)   # Trim right-hand member list sidebar
        elif w >= int(820 * s):
            l = int(312 * s)
            r = int(18 * s)    # Scrollbar margin only
        else:
            l = int(76 * s)    # Compact view (server rail only)
            r = int(16 * s)

        t = int(82 * s)        # Window titlebar + channel topic header
        b = int(78 * s)        # Bottom "Message #channel" input box + typing bar
        mask_avatars = True

    crop_box = (max(0, l), max(0, t), min(w, w - r), min(h, h - b))
    cw = crop_box[2] - crop_box[0]
    ch = crop_box[3] - crop_box[1]
    if cw < 80 or ch < 60:
        return None, crop_box

    cropped = full_img.crop(crop_box).copy()

    # Mask the left circular avatar column (~54px wide) inside the message pane so profile pictures
    # never produce OCR symbol artifacts next to usernames or wrapped lines.
    if mask_avatars and cw > int(180 * s):
        avatar_strip_w = min(int(54 * s), int(cw * 0.16))
        if avatar_strip_w > 8:
            bg_sample = cropped.getpixel((min(cw - 4, avatar_strip_w + 12), min(ch - 4, 12)))
            mask = Image.new("RGB", (avatar_strip_w, ch), bg_sample)
            cropped.paste(mask, (0, 0))

    return cropped, crop_box


def _virtual_screen_rect():
    """Return (left, top, width, height) covering all monitors on Windows."""
    try:
        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        vw = user32.GetSystemMetrics(78)
        vh = user32.GetSystemMetrics(79)
        if vw > 0 and vh > 0:
            return vx, vy, vw, vh
    except Exception:
        pass
    return 0, 0, 1920, 1080


def select_box(label, parent=None):
    """Drag a box on screen. Uses a child Toplevel if parent Tk exists so it never kills the app."""
    owns_root = parent is None
    win = tk.Tk() if owns_root else tk.Toplevel(parent)
    vx, vy, vw, vh = _virtual_screen_rect()

    win.overrideredirect(True)
    win.geometry(f"{vw}x{vh}+{vx}+{vy}")
    win.attributes("-alpha", 0.30, "-topmost", True)
    win.configure(bg="black")

    canvas = tk.Canvas(win, cursor="cross", bg="black", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_text(
        max(120, -vx + 480),
        max(40, -vy + 45),
        fill="white",
        font=("Segoe UI", 15, "bold"),
        text=f"Drag a box over the {label} messages (press Esc to cancel)",
    )
    state = {}

    def close_overlay():
        try:
            if not owns_root:
                win.grab_release()
        except Exception:
            pass
        try:
            win.destroy()
        except Exception:
            pass

    def press(e):
        state["start"] = (e.x_root, e.y_root, e.x, e.y)
        state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="#5865f2", width=3)

    def drag(e):
        if "start" not in state:
            return
        _, _, x, y = state["start"]
        canvas.coords(state["rect"], x, y, e.x, e.y)

    def release(e):
        if "start" in state:
            x, y = state["start"][:2]
            state["box"] = (
                min(x, e.x_root),
                min(y, e.y_root),
                max(x, e.x_root),
                max(y, e.y_root),
            )
        close_overlay()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    win.bind("<Escape>", lambda e: close_overlay())

    win.deiconify()
    win.lift()
    win.focus_force()
    if not owns_root:
        try:
            win.grab_set()
        except Exception:
            pass
        parent.wait_window(win)
    else:
        win.mainloop()
    return state.get("box")


def is_ignored_placeholder(line: str) -> bool:
    """Return True if text is an empty-transcript placeholder, XML tag, or telemetry line."""
    s = (line or "").strip()
    if not s:
        return True
    low = s.lower()
    if any(phrase in low for phrase in IGNORED_PHRASES):
        return True
    if re.search(r"\b\d+\.\d+s\s*•\s*\d+\s*tok/s\b", low):
        return True
    if "• gm check-in •" in low or "• gn sign-off •" in low:
        return True
    return False


def clean_ocr_message_line(line: str) -> str:
    """Strip common OCR avatar/icon edge noise from a Discord message line while keeping real text intact."""
    s = (line or "").strip()
    s = re.sub(r"^(?:[\\/|•·—–~_=]+|\.(?=\s)|,(?=\s)|\d(?=\s+[A-Z]))\s+", "", s).strip()
    s = re.sub(r"\s+(?:\(-:\)|\[[^\]]{1,4}\]|[^\w\s!?.,'\"()]{2,})$", "", s).strip()
    return s


def ocr_text_quality_score(text: str) -> float:
    """Score cleanliness of an OCR line (higher = cleaner, fewer OCR symbol artifacts)."""
    s = (text or "").strip()
    if not s:
        return 0.0
    alnum_spaces = sum(1 for c in s if c.isalnum() or c.isspace() or c in ".,!?'-")
    return alnum_spaces / max(1, len(s))


def is_noise(line):
    """Reaction pills, typing bars, unread banners, avatar OCR hallucinations, and UI chrome."""
    s = (line or "").strip()
    if len(s) < 2:
        return True
    if is_ignored_placeholder(s):
        return True
    if re.search(r"\b(?:is|are)\s+typing\b", s, re.I):
        return True
    if re.search(
        r"^\d+\s+new\s+messages?\s+since\b|^Message\s+[#@]|^New\s+Messages|^Jump\s+to\s+Present|"
        r"^Mark\s+As\s+Read|^Search\s+.*Comm|"
        r"^\W*(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\W*$",
        s,
        re.I,
    ):
        return True
    if re.fullmatch(r"(?:\S{1,4}\s*\d{1,3}\s*)+", s):
        return True
    if REPLY_PREVIEW_RE.match(s):
        return True
    if re.search(r"[—–_=~«»]{2,}|[A-Z]{4,}[—–\-_\"']{2,}[A-Z]{3,}", s):
        return True
    letters = sum(1 for c in s if c.isalpha())
    alnum = sum(1 for c in s if c.isalnum())
    if letters < 2:
        return True
    if (alnum / len(s)) < 0.48:
        return True
    return False


def _clean_extracted_author(raw_name: str, fallback: str) -> str:
    cand = (raw_name or "").strip(" -—–|•:@'\"&")
    # Iteratively strip trailing Discord guild/role tags, boost icons, and OCR badge artifacts
    # BEFORE stripping brackets/parens so complete tokens like [PRO] and (0) match intact.
    badge_tail_re = re.compile(
        r"\s+(?:\[(?:AI|BOT|APP|YOU|DISCORD|[A-Z0-9]{2,6})\]|\(\d+\)|@[\w.-]+|[^\w\s]+|"
        r"'@|&@|\b(?:GGG|SEAF|GMC|FWNB|PRO|MOD|DEV|BOT|APP|AI)\b)$"
    )
    for _ in range(8):
        stripped = badge_tail_re.sub("", cand).strip(" -—–|•:@'\"&")
        if stripped == cand:
            break
        cand = stripped
    cand = re.sub(r"\s+[^A-Za-z0-9\u00c0-\u024f]{1,3}$", "", cand).strip(" -—–|•:@'\"()[]&")
    if len(cand) < 2 or sum(1 for c in cand if c.isalpha()) < 2:
        return fallback
    return cand


def _extract_ocr_layout_lines(scaled_img) -> list[dict]:
    """Use Tesseract image_to_data to extract visual lines with bounding geometry so Discord's
    Username + Timestamp formatting headers can be cleanly separated from message body lines.
    """
    try:
        data = pytesseract.image_to_data(
            scaled_img,
            config="--psm 6",
            output_type=pytesseract.Output.DICT,
        )
    except Exception:
        raw_text = pytesseract.image_to_string(scaled_img, config="--psm 6")
        return [
            {"text": ln.strip(), "top": idx * 30, "bottom": idx * 30 + 22, "left": 0}
            for idx, ln in enumerate(raw_text.splitlines())
            if ln.strip()
        ]

    grouped = {}
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except Exception:
            conf = 0.0
        if conf >= 0 and conf < 28:
            continue
        key = (
            data["block_num"][i],
            data["par_num"][i],
            data["line_num"][i],
        )
        left = int(data["left"][i])
        top = int(data["top"][i])
        width = int(data["width"][i])
        height = int(data["height"][i])
        entry = grouped.get(key)
        if entry is None:
            grouped[key] = {
                "words": [(left, word)],
                "top": top,
                "bottom": top + height,
                "left": left,
                "right": left + width,
            }
        else:
            entry["words"].append((left, word))
            entry["top"] = min(entry["top"], top)
            entry["bottom"] = max(entry["bottom"], top + height)
            entry["left"] = min(entry["left"], left)
            entry["right"] = max(entry["right"], left + width)

    lines = []
    for entry in sorted(grouped.values(), key=lambda d: (d["top"], d["left"])):
        entry["words"].sort(key=lambda pair: pair[0])
        text = " ".join(w for _, w in entry["words"]).strip()
        if text:
            lines.append({
                "text": text,
                "top": entry["top"],
                "bottom": entry["bottom"],
                "left": entry["left"],
            })
    return lines


def _match_discord_header(line_text: str):
    """Parse Discord's 'Username [badges] Timestamp' header formatting.
    Returns (author, when) if the line is a header, else None.
    """
    s = (line_text or "").strip()
    if not s:
        return None

    m = HEADER.match(s)
    if m:
        prefix = m["prefix"].strip(" -—–|•:;")
        when = m["when"].strip()
    else:
        tm = TIMESTAMP_TAIL_RE.search(s)
        if not tm or tm.start() < 2:
            return None
        prefix = s[:tm.start()].strip(" -—–|•:;")
        when = tm["when"].strip()

    # Reject prose sentences containing inline times like "let's grab lunch at 12:30 PM"
    has_date_or_rel = bool(re.match(r"^(?:Today|Yesterday)\s+at\s+|\d{1,2}/\d{1,2}/\d{2,4}", when, re.I))
    if not has_date_or_rel and PROSE_TIME_PREPS_RE.search(prefix):
        return None
    if re.search(r"[.!?,;]", prefix):
        return None
    # Strip trailing dash/separator that Discord uses between name and date ("Name — 12/15/26, 3:42 PM")
    author = _clean_extracted_author(prefix, "")
    if not author or len(author) > 36 or len(author.split()) > 4:
        return None
    if not has_date_or_rel and PROSE_TIME_PREPS_RE.search(author):
        return None
    # Guard against full lowercase prose phrases ("see you soon 5:00 PM") unless it's a single handle token
    words = author.split()
    if len(words) >= 3 and all(w.islower() and w.isalpha() for w in words):
        return None
    return author, when


def read_messages(img, last_author=None, require_header_anchor: bool = True):
    """Parse Discord screenshot crop using formatting layout:
    1. Detects 'Username + Timestamp' headers to extract (author, when) without importing headers.
    2. Discards orphan partial lines above the first visible header when require_header_anchor=True.
    3. Strips reply-quote previews & UI chrome, and merges multi-line message bodies per message.
    """
    gray = ImageOps.grayscale(img)
    scaled = gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)
    if scaled.resize((1, 1)).getpixel((0, 0)) < 128:
        scaled = ImageOps.invert(scaled)
    scaled = ImageOps.autocontrast(scaled, cutoff=2)

    layout_lines = _extract_ocr_layout_lines(scaled)
    if not layout_lines:
        return

    has_any_header = any(_match_discord_header(ln["text"]) is not None for ln in layout_lines)
    enforce_anchor = require_header_anchor and has_any_header

    fallback_author = last_author if last_author and last_author != "?" else "Discord User"
    cur_author = fallback_author
    cur_when = ""
    seen_header = not enforce_anchor

    merged_messages = []
    cur_body_parts = []
    last_body_bottom = None

    def flush_current():
        nonlocal cur_body_parts, last_body_bottom
        if cur_body_parts:
            full_text = " ".join(cur_body_parts).strip()
            if full_text and not is_noise(full_text):
                merged_messages.append((cur_author, cur_when, full_text))
        cur_body_parts = []
        last_body_bottom = None

    for ln in layout_lines:
        line = ln["text"].strip()
        if not line:
            continue

        hdr = _match_discord_header(line)
        if hdr is not None:
            flush_current()
            cur_author, cur_when = hdr
            seen_header = True
            continue

        if not seen_header:
            continue

        if is_noise(line):
            continue

        cleaned = clean_ocr_message_line(line)
        if not cleaned or is_noise(cleaned):
            continue

        if cur_body_parts and last_body_bottom is not None and (ln["top"] - last_body_bottom) > 46:
            flush_current()

        cur_body_parts.append(cleaned)
        last_body_bottom = ln["bottom"]

    flush_current()

    for author, when, text in merged_messages:
        yield author, when, text


def main():
    boxes = {name: select_box(name) for name in ("CHANNEL", "THREAD")}
    time.sleep(1)
    print("Now open Discord.")
    while not (info := find_discord_window()):
        time.sleep(0.5)
    _, _, win = info
    margins = {
        name: (b[0] - win[0], b[1] - win[1], win[2] - b[2], win[3] - b[3])
        for name, b in boxes.items() if b
    }
    seen = {name: deque(maxlen=300) for name in margins}
    authors = {name: "Discord User" for name in margins}
    latest = deque(maxlen=KEEP)

    def save():
        with open(OUTPUT, "w", encoding="utf-8") as f:
            f.write("\n".join(latest) + "\n")

    try:
        with mss.mss() as screen:
            while True:
                info = find_discord_window()
                if info:
                    hwnd, _title, win = info
                    full_img = capture_window_image(hwnd, win, screen=screen)
                    if full_img is not None:
                        w, h = full_img.size
                        for name, (l, t, r, b) in margins.items():
                            crop_box = (max(0, l), max(0, t), min(w, w - r), min(h, h - b))
                            if crop_box[2] - crop_box[0] < 50 or crop_box[3] - crop_box[1] < 50:
                                continue
                            cropped = full_img.crop(crop_box)
                            for author, when, text in read_messages(cropped, authors[name]):
                                authors[name] = author
                                if any(fuzz.ratio(text, old) > 85 for old in seen[name]):
                                    continue
                                seen[name].append(text)
                                latest.append(f"[{name}] {author} {when}: {text}")
                                save()
                time.sleep(INTERVAL)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
