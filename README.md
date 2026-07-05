# YouTube Transcript Generator

Paste a YouTube link, get the transcript printed on screen and saved as a
`.txt` file in the `transcripts` folder.

No API key required. It uses **yt-dlp** to read the video's existing
captions/subtitles (creator-made or YouTube auto-generated). If a video has
no captions at all, it can optionally download the audio and transcribe it
locally with **OpenAI Whisper**.

## Layout

```
YouTube Transcript Generator.bat    <- double-click this to run
YouTube Transcript Generator/
    transcript_generator.py         <- the actual program
    transcripts/                    <- generated transcripts are saved here
```

The `.bat` launcher installs `yt-dlp` automatically if it's missing, then
runs the Python script.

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
