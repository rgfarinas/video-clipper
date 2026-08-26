# video-clipper

Cut vertical 9:16 clips from long-form video using Claude AI to identify the best moments.

## What it does

1. Reads your transcript (with or without timestamps)
2. Asks Claude to identify 5–8 clip-worthy moments with reasons
3. Shows you the candidates — you pick which ones to cut
4. Uses ffmpeg to export clean, compatible MP4 clips

No captions are burned in — add those in CapCut, Premiere, or your editor of choice after reviewing.

## Prerequisites

- Python 3.10+
- ffmpeg: `brew install ffmpeg`
- An [Anthropic API key](https://console.anthropic.com/)

## Setup

```bash
git clone <repo-url>
cd video-clipper
pip install -r requirements.txt
cp .env.example .env
# edit .env and add your ANTHROPIC_API_KEY
export $(cat .env)
```

## Usage

### Basic (center crop)

```bash
python clipper.py path/to/video.mp4 path/to/transcript.txt
```

Clips are saved to `video_clips/` next to the video file.

### Two-speaker mode (pan between left/right)

Use this when the video is a two-person interview and you want the crop to follow who's speaking.

```bash
python clipper.py video.mp4 transcript.txt --left 100 --right 2350
```

`--left` and `--right` are the X pixel positions of each speaker's crop window. You'll be asked for the switch time (seconds into the clip) for each selected clip.

### Custom output directory

```bash
python clipper.py video.mp4 --out ~/Desktop/my_clips
```

### Transcript auto-detection

If you don't pass a transcript path, the tool looks for:
1. `transcript.txt` in the same folder as the video
2. `<video_name>.txt` next to the video
3. `transcript.txt` in the current directory

## No transcript? Use Whisper

```bash
pip install openai-whisper
whisper video.mp4 --output_format txt --language es
```

This generates a timestamped `video.txt` that clipper.py will pick up automatically.

## Two-speaker crop: how segments work

In two-speaker mode the crop follows who is on screen at each moment in the clip:

- `left` — crop locked on the left speaker
- `right` — crop locked on the right speaker
- `center` — centered crop, used for b-roll or when no speaker is visible

Claude reads the transcript and suggests segments automatically. You confirm or override them before the clip is cut. The crop cuts hard between positions (no pan).

Example segment string if you need to override:
```
0 left, 6 right, 28 center, 33 right
```
Meaning: starts on left speaker, cuts to right at 6s, cuts to center at 28s, cuts back to right at 33s.

## Two-speaker crop: finding X values

Run this to get the video resolution:

```bash
ffprobe -v quiet -show_streams video.mp4 | grep width
```

For a 4K (3840px wide) video with two speakers side by side, typical values are:
- Left speaker: `--left 100`
- Right speaker: `--right 2350` (for a 1215px wide crop window at 9:16)

You can fine-tune by doing a test cut and adjusting.

## Output format

All clips are encoded as:
- H.264 video, CRF 20 (high quality), fast preset
- AAC audio, 192kbps
- `yuv420p` pixel format (maximum compatibility — this is what fixes clips that won't open)
- `+faststart` flag for instant playback before full download
