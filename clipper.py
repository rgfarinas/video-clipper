#!/usr/bin/env python3
"""
video-clipper — interactively identify and cut vertical (9:16) clips from long-form video.

Usage:
    python clipper.py <video> [transcript]
    python clipper.py <video> --left 100 --right 2350   # two-speaker pan mode
    python clipper.py <video> --out ~/Desktop/my_clips
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

try:
    import anthropic
except ImportError:
    print("Missing dependency. Run: pip install anthropic")
    sys.exit(1)

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

CLIP_ANALYSIS_PROMPT = """\
You are a social media video editor. Given a transcript, identify 5–8 self-contained clips \
that work well as vertical short-form content (TikTok, Reels, YouTube Shorts).

Look for: strong hooks, surprising claims, punchy arguments, emotional beats, topic turns, quotable one-liners.

Return a JSON array — no prose, no markdown fences:
[
  {
    "name": "slug_title_no_spaces",
    "title": "Hook line or display title",
    "reason": "One sentence: why this works as a clip",
    "start_seconds": 123,
    "end_seconds": 156
  }
]

Rules:
- Clips should be 20–90 seconds
- If timestamps are absent, estimate from context and pacing
- slug_title: lowercase letters and underscores only
- Return ONLY the JSON array"""


def probe_video(path: Path) -> dict:
    cmd = [
        FFPROBE, "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"ffprobe error:\n{r.stderr}")
        sys.exit(1)
    data = json.loads(r.stdout)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    fps_n, fps_d = video["r_frame_rate"].split("/")
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": round(float(fps_n) / float(fps_d), 3),
        "duration": float(data["format"].get("duration", 0)),
    }


def center_crop_filter(w: int, h: int) -> str:
    crop_w = int(h * 9 / 16)
    crop_x = (w - crop_w) // 2
    return f"crop={crop_w}:{h}:{crop_x}:0"


def two_speaker_filter(h: int, left_x: int, right_x: int, switch_t: float, transition: float = 0.5) -> str:
    """Smooth pan between two speaker positions at switch_t seconds into the clip."""
    crop_w = int(h * 9 / 16)
    if switch_t <= 0:
        return f"crop={crop_w}:{h}:{right_x}:0"
    if switch_t < 0:
        return f"crop={crop_w}:{h}:{left_x}:0"
    t1 = switch_t - transition / 2
    t2 = switch_t + transition / 2
    C = "\\,"  # escaped comma for ffmpeg filtergraph
    interp = f"{left_x}+({right_x}-{left_x})*(t-{t1})/{transition}"
    xe = f"if(lt(t{C}{t1}){C}{left_x}{C}if(gt(t{C}{t2}){C}{right_x}{C}{interp}))"
    return f"crop={crop_w}:{h}:{xe}:0"


def analyze_transcript(transcript: str, api_key: str) -> list[dict]:
    client = anthropic.Anthropic(api_key=api_key)
    msg = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=2048,
        system=CLIP_ANALYSIS_PROMPT,
        messages=[{"role": "user", "content": transcript}],
    )
    raw = msg.content[0].text.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        raw = parts[1]
        if raw.startswith("json"):
            raw = raw[4:]
    return json.loads(raw.strip())


def cut_clip(input_path: Path, start: float, duration: float, vf: str, output_path: Path) -> bool:
    cmd = [
        FFMPEG, "-y",
        "-ss", str(start),
        "-i", str(input_path),
        "-t", str(duration),
        "-vf", vf,
        "-c:v", "libx264", "-crf", "20", "-preset", "fast",
        "-c:a", "aac", "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(output_path),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"  ffmpeg error:\n{r.stderr[-1500:]}")
        return False
    return True


def find_transcript(video_path: Path) -> Path | None:
    candidates = [
        video_path.parent / "transcript.txt",
        video_path.with_suffix(".txt"),
        Path("transcript.txt"),
    ]
    return next((p for p in candidates if p.exists()), None)


def main():
    parser = argparse.ArgumentParser(
        description="Cut vertical 9:16 clips from a long-form video using Claude for transcript analysis."
    )
    parser.add_argument("video", help="Path to input video file")
    parser.add_argument("transcript", nargs="?", help="Transcript .txt path (auto-detected if omitted)")
    parser.add_argument("--left", type=int, help="Left speaker crop X pixel (two-speaker mode)")
    parser.add_argument("--right", type=int, help="Right speaker crop X pixel (two-speaker mode)")
    parser.add_argument("--out", help="Output directory (default: <video_name>_clips/ next to video)")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("Error: ANTHROPIC_API_KEY environment variable not set.")
        print("  export ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    for tool in [FFMPEG, FFPROBE]:
        if subprocess.run(["which", tool], capture_output=True).returncode != 0:
            print(f"Error: '{tool}' not found. Install with: brew install ffmpeg")
            sys.exit(1)

    video_path = Path(args.video).expanduser().resolve()
    if not video_path.exists():
        print(f"Video not found: {video_path}")
        sys.exit(1)

    out_dir = Path(args.out).expanduser() if args.out else video_path.parent / f"{video_path.stem}_clips"
    out_dir.mkdir(parents=True, exist_ok=True)

    two_speaker = args.left is not None and args.right is not None
    if (args.left is None) != (args.right is None):
        print("Error: --left and --right must both be specified for two-speaker mode.")
        sys.exit(1)

    print(f"\n{'='*60}")
    print(f"Video:  {video_path.name}")
    info = probe_video(video_path)
    print(f"        {info['width']}x{info['height']} @ {info['fps']}fps, "
          f"{info['duration']:.0f}s ({info['duration']/60:.1f} min)")
    if two_speaker:
        print(f"Crop:   two-speaker pan  (left={args.left}px, right={args.right}px)")
    else:
        crop_w = int(info["height"] * 9 / 16)
        crop_x = (info["width"] - crop_w) // 2
        print(f"Crop:   center  ({crop_w}x{info['height']} @ x={crop_x})")
    print(f"Output: {out_dir}")

    # Find transcript
    transcript_path = Path(args.transcript).expanduser() if args.transcript else find_transcript(video_path)
    if not transcript_path or not transcript_path.exists():
        print("\nNo transcript found. Options:")
        print("  1. Place transcript.txt next to the video file")
        print("  2. Pass the path as a second argument: python clipper.py video.mp4 transcript.txt")
        print("  3. Generate with Whisper: whisper video.mp4 --output_format txt --language es")
        sys.exit(1)

    transcript_text = transcript_path.read_text(encoding="utf-8")
    has_ts = any(":" in line and any(c.isdigit() for c in line[:20]) for line in transcript_text.splitlines()[:10])
    print(f"\nTranscript: {transcript_path.name}  ({len(transcript_text):,} chars, "
          f"timestamps={'detected' if has_ts else 'not detected — Claude will estimate'})")
    if not has_ts:
        print("  Tip: for precise cuts, run Whisper first to get a timestamped transcript.")

    print("\nAsking Claude to identify the best clips...")
    try:
        clips = analyze_transcript(transcript_text, api_key)
    except json.JSONDecodeError as e:
        print(f"Claude returned invalid JSON: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"Claude API error: {e}")
        sys.exit(1)

    print(f"\nFound {len(clips)} potential clips:\n")
    for i, clip in enumerate(clips, 1):
        dur = clip["end_seconds"] - clip["start_seconds"]
        print(f"  [{i}] {clip['title']}")
        print(f"      {clip['start_seconds']}s – {clip['end_seconds']}s  ({dur}s)")
        print(f"      {clip['reason']}")
        print()

    selection = input("Which clips to cut? (e.g. 1,3,5  or  all  or  none): ").strip().lower()
    if selection == "none" or not selection:
        print("Nothing cut.")
        sys.exit(0)
    if selection == "all":
        chosen = list(enumerate(clips, 1))
    else:
        try:
            indices = [int(x.strip()) for x in selection.split(",")]
            chosen = [(i, clips[i - 1]) for i in indices]
        except (ValueError, IndexError):
            print("Invalid selection.")
            sys.exit(1)

    # Two-speaker mode: ask for switch_t per clip if not in clip data
    if two_speaker:
        print("\nTwo-speaker mode: when (seconds into each clip) does the camera switch speakers?")
        print("  Enter 0 to stay on right speaker, negative to stay on left, or a time like 5.5")
        enriched = []
        for i, clip in chosen:
            raw = input(f"  [{i}] {clip['title']} — switch at: ").strip()
            try:
                clip["switch_t"] = float(raw)
            except ValueError:
                clip["switch_t"] = 0
            enriched.append((i, clip))
        chosen = enriched

    print(f"\nCutting {len(chosen)} clip(s)...\n")
    success = 0
    for seq, (i, clip) in enumerate(chosen, 1):
        start = float(clip["start_seconds"])
        end = float(clip["end_seconds"])
        duration = end - start
        slug = f"{seq:02d}_{clip['name']}"
        out_path = out_dir / f"{slug}.mp4"

        print(f"{'='*60}")
        print(f"[{seq}/{len(chosen)}]  {clip['title']}")
        print(f"  {start:.1f}s → {end:.1f}s  ({duration:.1f}s)")

        if two_speaker:
            vf = two_speaker_filter(info["height"], args.left, args.right, clip.get("switch_t", 0))
        else:
            vf = center_crop_filter(info["width"], info["height"])

        ok = cut_clip(video_path, start, duration, vf, out_path)
        if ok:
            size = out_path.stat().st_size / (1_024 * 1_024)
            print(f"  Done — {size:.1f} MB → {out_path.name}")
            success += 1
        else:
            print(f"  FAILED — {out_path.name}")

    print(f"\n{'='*60}")
    print(f"{success}/{len(chosen)} clips saved to: {out_dir}")


if __name__ == "__main__":
    main()
