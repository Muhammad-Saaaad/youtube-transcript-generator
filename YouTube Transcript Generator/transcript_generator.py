"""
YouTube Transcript Generator
----------------------------
Paste a YouTube link, get the transcript printed on screen and saved
as a .txt file in the 'transcripts' folder next to this script.

No API key required. Uses yt-dlp to read the video's existing
captions/subtitles (creator-made or YouTube auto-generated). yt-dlp is
far more resilient to YouTube's request blocking than the simpler
caption libraries.
"""

import os
import re
import sys
import json
import glob
import shutil
import tempfile
import datetime

# Windows terminals often default to cp1252, which can't print many
# transcript characters. Force UTF-8 so any language displays correctly.
for _stream in (sys.stdout, sys.stdin, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def pause(msg="Press Enter to close..."):
    """input() that won't crash if there's no interactive stdin."""
    try:
        input(msg)
    except EOFError:
        pass


try:
    import yt_dlp
except ImportError:
    print("\n[!] Required library 'yt-dlp' is missing.")
    print("    The launcher should install it automatically.")
    print("    To install manually run:  py -m pip install yt-dlp\n")
    pause("Press Enter to close...")
    sys.exit(1)


HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "transcripts")

# Try to read captions while signed in via your browser, which makes
# YouTube far less likely to block the request. We try these in order
# and silently skip any browser that isn't installed / isn't readable.
BROWSER_COOKIE_CANDIDATES = ["chrome", "edge", "firefox", "brave", "opera"]

# Whisper fallback (used only when a video has NO captions). 'base' is
# already downloaded and is the fastest sensible choice on a CPU-only
# machine. Other options: tiny, base, small, medium, large (slower/better).
WHISPER_MODEL = "base"


def extract_video_id(url_or_id: str) -> str | None:
    """Pull the 11-character video id out of any common YouTube URL form."""
    s = url_or_id.strip()

    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s

    m = re.search(
        r"(?:v=|/v/|youtu\.be/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})", s
    )
    return m.group(1) if m else None


def safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return name.strip()[:80] or "transcript"


class _SilentLogger:
    """Swallow yt-dlp's own messages; we report the failure ourselves.

    Without this, every fallback browser that isn't installed (or whose
    cookie file is locked) prints its own ERROR line and buries the real one.
    """

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


def _extract(ydl, url):
    """extract_info that still fails for unavailable/private videos.

    'ignore_no_formats_error' also lets yt-dlp return an empty stub for a
    video that doesn't exist. If we got neither formats nor captions,
    ask again without it so yt-dlp raises the real reason.
    """
    info = ydl.extract_info(url, download=False)
    if not (
        info.get("formats")
        or info.get("subtitles")
        or info.get("automatic_captions")
    ):
        ydl.params["ignore_no_formats_error"] = False
        info = ydl.extract_info(url, download=False)
    return info


def _build_ydl(cookies_from_browser=None):
    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        # We only read captions, so never fail just because YouTube didn't
        # hand out a downloadable video/audio format.
        "ignore_no_formats_error": True,
        # Let yt-dlp pick its default YouTube clients: forcing old ones
        # (e.g. "android") now returns almost no formats and breaks extraction.
    }
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    return yt_dlp.YoutubeDL(opts)


def get_info(url: str):
    """
    Extract video info. First try with no cookies; if that fails (often a
    YouTube block), retry using cookies from any installed browser.
    Returns (info_dict, note_string).

    If everything fails, the error from the plain (no-cookie) attempt is
    raised: that is the real YouTube problem. The browser retries mostly
    fail with "couldn't read cookies", which would only mislead.
    """
    try:
        with _build_ydl() as ydl:
            return _extract(ydl, url), None
    except Exception as e:
        first_err = e

    for browser in BROWSER_COOKIE_CANDIDATES:
        try:
            with _build_ydl(cookies_from_browser=browser) as ydl:
                return _extract(ydl, url), f"used {browser} login cookies"
        except Exception:
            continue

    raise first_err


def _ordered_unique(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def choose_track(info):
    """
    Pick the best caption track. Preference:
      1. Creator-made English   2. Creator-made (any/original)
      3. Auto English           4. Auto original-language   5. Any auto
    Returns (list_of_format_dicts, lang_code, kind) or (None, None, None).
    """
    subs = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    orig = info.get("language")

    english = ["en", "en-US", "en-GB", "en-orig"]

    manual_order = _ordered_unique(
        [l for l in english if l in subs] + list(subs.keys())
    )
    auto_order = _ordered_unique(
        [l for l in english if l in auto]
        + ([orig] if orig and orig in auto else [])
        + list(auto.keys())
    )

    for lang in manual_order:
        return subs[lang], lang, "creator-made"
    for lang in auto_order:
        return auto[lang], lang, "auto-generated"
    return None, None, None


def download_track_text(ydl, formats):
    """Download a caption track and return cleaned plain text."""
    # Prefer json3 (easiest to parse cleanly), then vtt.
    pref = {"json3": 0, "srv3": 1, "srv1": 2, "vtt": 3, "ttml": 4}
    fmts = sorted(formats, key=lambda f: pref.get(f.get("ext"), 9))

    for f in fmts:
        url = f.get("url")
        ext = f.get("ext")
        if not url:
            continue
        try:
            raw = ydl.urlopen(url).read().decode("utf-8", "replace")
        except Exception:
            continue

        if ext == "json3" or ext.startswith("srv"):
            text = parse_json3(raw)
        elif ext == "vtt":
            text = parse_vtt(raw)
        else:
            text = re.sub(r"<[^>]+>", " ", raw)

        text = clean_text(text)
        if text:
            return text
    return ""


def parse_json3(raw: str) -> str:
    try:
        data = json.loads(raw)
    except Exception:
        return ""
    lines = []
    for event in data.get("events", []):
        segs = event.get("segs") or []
        line = "".join(seg.get("utf8", "") for seg in segs)
        if line.strip():
            lines.append(line)
    return "\n".join(lines)


def parse_vtt(raw: str) -> str:
    lines = []
    for line in raw.splitlines():
        line = line.strip()
        if (
            not line
            or line == "WEBVTT"
            or line.startswith(("Kind:", "Language:", "NOTE"))
            or "-->" in line
            or re.fullmatch(r"\d+", line)
        ):
            continue
        line = re.sub(r"<[^>]+>", "", line)  # strip inline timing tags
        lines.append(line)
    return "\n".join(lines)


def clean_text(text: str) -> str:
    """Collapse whitespace and drop consecutive duplicate lines.

    YouTube auto-captions repeat lines because of the rolling display;
    removing back-to-back duplicates restores readable prose.
    """
    out = []
    prev = None
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if not line or line == prev:
            continue
        out.append(line)
        prev = line
    joined = " ".join(out)
    return re.sub(r"\s+", " ", joined).strip()


def yes_no(prompt, default=True):
    suffix = " [Y/n] " if default else " [y/N] "
    try:
        ans = input(prompt + suffix).strip().lower()
    except EOFError:
        return default
    if not ans:
        return default
    return ans.startswith("y")


def _audio_opts(tmpdir, browser=None):
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(tmpdir, "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        # Use yt-dlp's default YouTube clients; it keeps them up to date with
        # whatever YouTube currently serves.
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "128",
            }
        ],
    }
    if browser:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def download_audio(url, browser=None):
    """Download the best audio track to a temp .mp3. Returns (path, tmpdir).

    Downloading media triggers YouTube's bot check more often than reading
    captions, so we try the browser we already know works first, then fall
    back through any other installed browser's login cookies.
    """
    tmpdir = tempfile.mkdtemp(prefix="yt_audio_")

    attempts = []
    if browser:
        attempts.append(browser)
    attempts.append(None)  # try plain (no cookies) too
    attempts += [b for b in BROWSER_COOKIE_CANDIDATES if b != browser]

    # Keep the first error: it comes from a real attempt (known-good browser
    # or no cookies), not from a fallback browser that isn't installed.
    first_err = None
    for attempt in _ordered_unique(attempts):
        try:
            with yt_dlp.YoutubeDL(_audio_opts(tmpdir, attempt)) as ydl:
                ydl.download([url])
            files = glob.glob(os.path.join(tmpdir, "*.mp3")) or glob.glob(
                os.path.join(tmpdir, "*")
            )
            if files:
                return files[0], tmpdir
        except Exception as e:
            if first_err is None:
                first_err = e
            continue

    if first_err:
        raise first_err
    return None, tmpdir


def whisper_transcribe(audio_path):
    """Transcribe a local audio file with openai-whisper. Returns (text, lang)."""
    import whisper  # imported lazily; only needed for the fallback

    model = whisper.load_model(WHISPER_MODEL)
    # fp16=False avoids a warning/slowdown on CPU-only machines.
    result = model.transcribe(audio_path, fp16=False, verbose=False)
    text = re.sub(r"\s+", " ", result.get("text", "")).strip()
    return text, result.get("language")


def transcribe_with_whisper(url, browser):
    """Full fallback: confirm, download audio, run Whisper, clean up.

    Returns (text, source_label) or (None, None) if it couldn't / declined.
    """
    try:
        import whisper  # noqa: F401
    except ImportError:
        print("[!] Whisper isn't installed, so I can't transcribe the audio.")
        print("    Install it with:  py -m pip install -U openai-whisper")
        return None, None

    print("\n[*] This video has no captions to read.")
    print(f"    Fallback: download the audio and transcribe it locally with")
    print(f"    Whisper (model '{WHISPER_MODEL}', CPU). This can take a few")
    print("    minutes depending on the video length.")
    if not yes_no("    Go ahead?"):
        print("[*] Skipped Whisper transcription.")
        return None, None

    tmpdir = None
    try:
        print("[*] Downloading audio...")
        audio_path, tmpdir = download_audio(url, browser=browser)
        if not audio_path or not os.path.exists(audio_path):
            print("[!] Could not download the audio.")
            return None, None

        print("[*] Transcribing with Whisper (please wait)...")
        text, lang = whisper_transcribe(audio_path)
        if not text:
            print("[!] Whisper produced an empty transcript.")
            return None, None
        return text, f"Whisper '{WHISPER_MODEL}' model, detected language: {lang}"
    except Exception as e:
        print("[!] Audio transcription failed:")
        print(f"    {str(e).splitlines()[0]}")
        return None, None
    finally:
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)


def save_transcript(title, url, source_label, text):
    os.makedirs(OUT_DIR, exist_ok=True)
    video_id = url.rsplit("=", 1)[-1]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    fname = safe_filename(f"{title}_{video_id}_{stamp}") + ".txt"
    fpath = os.path.join(OUT_DIR, fname)
    with open(fpath, "w", encoding="utf-8") as fh:
        fh.write(f"Title:  {title}\n")
        fh.write(f"Source: {url}\n")
        fh.write(f"Method: {source_label}\n")
        fh.write(f"Generated: {stamp}\n")
        fh.write("=" * 60 + "\n\n")
        fh.write(text + "\n")
    return fpath


def main():
    print("=" * 60)
    print("            YOUTUBE TRANSCRIPT GENERATOR")
    print("=" * 60)
    print()

    raw = input("Paste the YouTube video link (or video ID): ").strip()
    if not raw:
        print("\n[!] No link entered. Nothing to do.")
        pause("\nPress Enter to close...")
        return

    video_id = extract_video_id(raw)
    if not video_id:
        print("\n[!] Could not read a video ID from that input.")
        print("    Example: https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        pause("\nPress Enter to close...")
        return

    url = f"https://www.youtube.com/watch?v={video_id}"
    print(f"\n[*] Video ID: {video_id}")
    print("[*] Contacting YouTube...")

    try:
        info, note = get_info(url)
    except Exception as e:
        print("\n[!] Could not reach the video.")
        print(f"    {str(e).splitlines()[0]}")
        print("    Tip: check the link is public, or that you're signed in to")
        print("    YouTube in your browser.")
        pause("\nPress Enter to close...")
        return

    if note:
        print(f"[*] ({note})")

    title = info.get("title") or video_id
    print(f"[*] Title: {title}")

    # Which browser (if any) we needed cookies from — reused for audio download.
    browser = note.split()[1] if (note and note.startswith("used ")) else None

    # --- Method 1: existing captions ---
    full_text = ""
    source_label = ""
    formats, lang, kind = choose_track(info)
    if formats:
        print("[*] Reading captions...")
        with _build_ydl(cookies_from_browser=browser) as ydl:
            full_text = download_track_text(ydl, formats)
        if full_text:
            source_label = f"captions ({lang}, {kind})"

    # --- Method 2 (fallback): transcribe the audio with Whisper ---
    if not full_text:
        full_text, source_label = transcribe_with_whisper(url, browser)

    if not full_text:
        print("\n[!] Couldn't produce a transcript for this video.")
        pause("\nPress Enter to close...")
        return

    print(f"\n[*] Method used: {source_label}")
    print("-" * 60)
    print(full_text)
    print("-" * 60)

    fpath = save_transcript(title, url, source_label, full_text)
    print(f"\n[OK] Saved {len(full_text.split())} words to:")
    print(f"     {fpath}")
    print()
    pause("Press Enter to close...")


if __name__ == "__main__":
    main()
