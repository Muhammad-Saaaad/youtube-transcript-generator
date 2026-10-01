# YouTube Tools

Two double-click tools for YouTube videos, no API key required — both use
**yt-dlp**.

| Launcher | What it does |
|---|---|
| `YouTube Transcript Generator.bat` | Saves the video's captions/subtitles as a `.txt` file |
| `YouTube Video Downloader.bat` | Downloads the video at 4K (or highest available), video track only — no audio/music |
| `YouTube Video Downloader With Audio.bat` | Same download, but with the best audio track merged in |

## Layout

```
YouTube Transcript Generator.bat    <- double-click to run
YouTube Video Downloader.bat        <- double-click to run
YouTube Video Downloader With Audio.bat   <- double-click to run
YouTube Transcript Generator/
    transcript_generator.py         <- the transcript program
    video_downloader.py             <- the downloader program (both modes)
    transcripts/                    <- generated transcripts are saved here
    downloads/                      <- video-only downloads are saved here
    downloads_with_audio/           <- video+audio downloads are saved here
```

The `.bat` launchers install `yt-dlp` automatically if it's missing, then
run their Python script.

## Transcript Generator

Paste a YouTube link, get the transcript printed on screen and saved as a
`.txt` file in the `transcripts` folder. It reads the video's existing
captions/subtitles (creator-made or YouTube auto-generated). If a video has
no captions at all, it can optionally download the audio and transcribe it
locally with **OpenAI Whisper**.

## How it works

1. You paste a YouTube URL (or a bare 11-character video ID).
2. The script fetches the video info with yt-dlp. If YouTube blocks the
   request, it automatically retries using your browser's login cookies
   (Chrome, Edge, Firefox, Brave, or Opera — whichever is installed).
3. It picks the best caption track (creator-made English first, then any
   creator-made track, then auto-generated), downloads it, and cleans it
   into readable plain text.
4. If there are no captions, it offers to download the audio and transcribe
   it with Whisper (`base` model, runs on CPU).
5. The transcript is printed and saved to `transcripts/`.

## Requirements

- Windows with the [Python launcher](https://www.python.org/downloads/) (`py`)
- `yt-dlp` — installed automatically by the launcher, or manually:

  ```
  py -m pip install --upgrade yt-dlp
  ```

- Optional, only for the no-captions fallback:

  ```
  py -m pip install --upgrade openai-whisper
  ```

  (Whisper also needs [FFmpeg](https://ffmpeg.org/) on your PATH.)

## Usage

Double-click `YouTube Transcript Generator.bat`, or run directly:

```
cd "YouTube Transcript Generator"
py transcript_generator.py
```

Then paste the video link when prompted. Transcripts are saved as:

```
transcripts/<title>_<video-id>_<timestamp>.txt
```

## Video Downloader

Double-click `YouTube Video Downloader.bat`, or run directly:

```
cd "YouTube Transcript Generator"
py video_downloader.py
```

Then paste the video link (or bare video ID) when prompted. The video is
downloaded to the `downloads/` folder — **at 4K (2160p) if the video has
it, otherwise at the highest available resolution**. Only the video track
is downloaded (no audio), so the finished file has no music or any sound.

For the same download **with audio**, double-click
`YouTube Video Downloader With Audio.bat` instead: same 4K-or-highest
logic, but the best audio track is merged in (ffmpeg) and the file is
saved to the separate `downloads_with_audio/` folder.

```
downloads/<title> [<video-id>].<ext>
```

The extension depends on the codec YouTube serves (usually `.mp4` or
`.webm`). 4K files are typically several gigabytes — the available video
qualities are printed before downloading, live progress (%, speed, ETA)
is shown while it runs, and the file's actual resolution is verified with
`ffprobe` and printed once it finishes. `ffmpeg` on your PATH is
recommended.
