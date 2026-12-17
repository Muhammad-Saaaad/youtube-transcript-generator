"""
YouTube Video Downloader
------------------------
Paste a YouTube link, get the video downloaded at 4K (2160p) if it
exists, otherwise at the highest available resolution.

Run as-is (or via "YouTube Video Downloader.bat") for the video track
only - no audio, so the finished file has no music or any sound.

Run with --audio (or via "YouTube Video Downloader With Audio.bat") to
merge in the best audio track as well; those files are saved to the
separate 'downloads_with_audio' folder.

No API key required. Uses yt-dlp. Tries your browser's login cookies
automatically when YouTube blocks anonymous downloads, the same way
the transcript generator does.
"""

import os
import re
import sys
import shutil
import subprocess
from fractions import Fraction

# Windows terminals often default to cp1252, which can't print many
# video titles. Force UTF-8 so any language displays correctly.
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
WITH_AUDIO = "--audio" in sys.argv
OUT_DIR = os.path.join(HERE, "downloads_with_audio" if WITH_AUDIO else "downloads")

# Try to read/download while signed in via your browser, which makes
# YouTube far less likely to block the request. We try these in order
# and silently skip any browser that isn't installed / isn't readable.
BROWSER_COOKIE_CANDIDATES = ["chrome", "edge", "firefox", "brave", "opera"]

TARGET_HEIGHT = 2160  # 4K. Download this if available, else the highest.


def extract_video_id(url_or_id: str) -> str | None:
    """Pull the 11-character video id out of any common YouTube URL form."""
    s = url_or_id.strip()

    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s

    m = re.search(
        r"(?:v=|/v/|youtu\.be/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})", s
    )
    return m.group(1) if m else None


def _ordered_unique(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def fmt_duration(seconds):
    if not seconds:
        return "?"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_size(num):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{int(num)} B" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return "?"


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


def _build_ydl(cookies_from_browser=None):
    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _SilentLogger(),
        # No forced player_client: yt-dlp's defaults track what YouTube
        # currently serves. Forcing old clients (e.g. "android") now returns
        # almost no formats. The download step uses the same defaults, so the
        # qualities listed here match what it can actually get.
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
            return ydl.extract_info(url, download=False), None
    except Exception as e:
        first_err = e

    for browser in BROWSER_COOKIE_CANDIDATES:
        try:
            with _build_ydl(cookies_from_browser=browser) as ydl:
                info = ydl.extract_info(url, download=False)
                return info, f"used {browser} login cookies"
        except Exception:
            continue

    raise first_err


def video_heights(info):
    """Distinct video resolutions on offer, highest first (e.g. [2160, 1440])."""
    heights = set()
    for f in info.get("formats") or []:
        if f.get("vcodec") and f.get("vcodec") != "none" and f.get("height"):
            heights.add(f["height"])
    return sorted(heights, reverse=True)


def _progress_hook(d):
    """One live-updating status line while yt-dlp downloads."""
    if d.get("status") == "downloading":
        pct = d.get("_percent_str", "  ?%").strip()
        speed = d.get("_speed_str", "?").strip()
        eta = d.get("_eta_str", "?").strip()
        print(f"\r    {pct}  |  {speed}  |  ETA {eta}   ", end="", flush=True)
    elif d.get("status") == "finished":
        print("\r    Download finished, finalizing...                    ", flush=True)


def _download_opts(browser=None):
    if WITH_AUDIO:
        # Best video up to 4K merged with the best audio track; the /best
        # fallback covers videos that only offer one combined format.
        fmt = f"bestvideo[height<={TARGET_HEIGHT}]+bestaudio/best"
    else:
        # Video-only formats up to 4K: 2160p if offered, otherwise the
        # best the video has. The /bestvideo fallback covers the rare
        # case where no format reports a height.
        fmt = f"bestvideo[height<={TARGET_HEIGHT}]/bestvideo"
    opts = {
        "format": fmt,
        "outtmpl": os.path.join(OUT_DIR, "%(title)s [%(id)s].%(ext)s"),
        "noprogress": True,
        "progress_hooks": [_progress_hook],
        "quiet": True,
        "no_warnings": True,
        "logger": _SilentLogger(),
        # Use yt-dlp's default YouTube clients (see _build_ydl).
    }
    if browser:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def _find_downloaded(info):
    """Locate the file yt-dlp actually wrote (path may change on remux)."""
    for rd in info.get("requested_downloads") or []:
        p = rd.get("filepath")
        if p and os.path.exists(p):
            return p
    # Fallback: newest file in the output folder matching this video id.
    vid = info.get("id")
    if vid:
        try:
            matches = [
                os.path.join(OUT_DIR, f)
                for f in os.listdir(OUT_DIR)
                if f"[{vid}]" in f
            ]
        except OSError:
            matches = []
        if matches:
            return max(matches, key=os.path.getmtime)
    return None


def probe_resolution(path):
    """Actual width/height/fps of the downloaded file, measured with ffprobe.

    YouTube's format labels are sometimes wrong, so this is the ground
    truth for what the file really contains. Returns (width, height, fps)
    or None when ffprobe isn't available or can't read the file.
    """
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,r_frame_rate",
                "-of", "csv=p=0", path,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception:
        return None
    parts = out.stdout.strip().split(",")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    fps = None
    if len(parts) > 2 and "/" in parts[2]:
        try:
            fps = round(float(Fraction(parts[2])))
        except Exception:
            pass
    return int(parts[0]), int(parts[1]), fps


def probe_has_audio(path):
    """True/False if the file has an audio track; None if unverifiable."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=codec_name", "-of", "csv=p=0", path,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception:
        return None
    return bool(out.stdout.strip())


def download_video(url, browser=None):
    """Download the video track (no audio) at 4K or the best available.

    Downloading media triggers YouTube's bot check more often than reading
    metadata, so we try the browser we already know works first, then fall
    back through any other installed browser's login cookies.
    Returns the path of the downloaded file.
    """
    attempts = _ordered_unique(
        ([browser] if browser else [])
        + [None]  # try plain (no cookies) too
        + [b for b in BROWSER_COOKIE_CANDIDATES if b != browser]
    )

    # Keep the first error: it comes from a real attempt (known-good browser
    # or no cookies), not from a fallback browser that isn't installed.
    first_err = None
    for attempt in attempts:
        label = f" (cookies: {attempt})" if attempt else ""
        print(f"[*] Downloading{label}...")
        try:
            with yt_dlp.YoutubeDL(_download_opts(attempt)) as ydl:
                info = ydl.extract_info(url, download=True)
            path = _find_downloaded(info)
            if path:
                return path
        except Exception as e:
            if first_err is None:
                first_err = e
            print("")  # leave the progress line clean before retrying
            continue

    if first_err:
        raise first_err
    return None


def main():
    print("=" * 60)
    print("             YOUTUBE VIDEO DOWNLOADER")
    print("         4K quality (or highest available)")
    if WITH_AUDIO:
        print("         video + audio")
    else:
        print("         video track only - no audio/music")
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
    print(f"[*] Length: {fmt_duration(info.get('duration'))}")

    if info.get("is_live"):
        print("\n[!] This is a live stream. Live streams can't be downloaded")
        print("    this way - try again once the stream has ended.")
        pause("\nPress Enter to close...")
        return

    heights = video_heights(info)
    if heights:
        qualities = ", ".join(f"{h}p" for h in heights)
        print(f"[*] Available video qualities: {qualities}")
        if max(heights) >= TARGET_HEIGHT:
            print(f"[*] 4K available -> downloading at {TARGET_HEIGHT}p")
        else:
            print(f"[*] 4K not available -> downloading the highest ({max(heights)}p)")
    else:
        print("[*] Available video qualities: could not determine")
        print(f"[*] Downloading the best video-only format (up to {TARGET_HEIGHT}p)")
    print()

    # Which browser (if any) we needed cookies from — reused for the download.
    browser = note.split()[1] if (note and note.startswith("used ")) else None

    os.makedirs(OUT_DIR, exist_ok=True)
    try:
        path = download_video(url, browser)
    except Exception as e:
        print("\n[!] Download failed.")
        print(f"    {str(e).splitlines()[0]}")
        pause("\nPress Enter to close...")
        return

    if not path:
        print("\n[!] Download failed.")
        pause("\nPress Enter to close...")
        return

    size = os.path.getsize(path) if os.path.exists(path) else 0
    print(f"\n[OK] Saved to: {path}")
    print(f"     Size: {fmt_size(size)}")
    res = probe_resolution(path)
    if res:
        w, h, fps = res
        label = f"{w}x{h} ({h}p{fps})" if fps else f"{w}x{h} ({h}p)"
        print(f"     Actual resolution: {label} (verified with ffprobe)")
    else:
        print("     Actual resolution: not verified (ffprobe not found)")
    if WITH_AUDIO:
        has_audio = probe_has_audio(path)
        if has_audio is True:
            print("     Audio track: present (verified with ffprobe)")
        elif has_audio is False:
            print("     Audio track: MISSING - the merge may have failed!")
    else:
        print("     Note: video track only - no audio/music was downloaded.")
    print()
    pause("Press Enter to close...")


if __name__ == "__main__":
    main()
