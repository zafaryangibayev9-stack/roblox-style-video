#!/usr/bin/env python3
"""Add spoken English narration and character dialogue to the rendered short."""
import asyncio, json, os, subprocess, sys
from pathlib import Path
import edge_tts

ROOT = Path("out/rblox-tales-youtube-short")
VIDEO = next(ROOT.glob("*.mp4"), None)
if not VIDEO:
    raise SystemExit("No rendered MP4 found")
VOICE_DIR = ROOT / "voice"
VOICE_DIR.mkdir(parents=True, exist_ok=True)

# Start times are seconds from the beginning of the 15-second story.
LINES = [
    (0.15, "en-US-GuyNeural", "Narrator", "Rush hour. One empty seat. Two commuters. This can only end badly."),
    (1.65, "en-US-JennyNeural", "Mo", "That seat is mine!"),
    (3.65, "en-US-DavisNeural", "Noob", "Not so fast."),
    (4.25, "en-US-GuyNeural", "Narrator", "Mo makes a run for it, but Noob has a much shorter route."),
    (7.55, "en-US-DavisNeural", "Noob", "Morning."),
    (8.35, "en-US-JennyNeural", "Mo", "You have got to be kidding me!"),
    (11.15, "en-US-GuyNeural", "Narrator", "And just like that, Mo gets the worst seat in the entire train."),
    (13.0, "en-US-JennyNeural", "Mo", "I am never taking the subway again.")
]

async def make_clip(index, voice, text):
    path = VOICE_DIR / f"line_{index:02d}.mp3"
    await edge_tts.Communicate(text, voice).save(str(path))
    return path

async def main():
    clips = await asyncio.gather(*(make_clip(i, voice, text) for i, (_, voice, _, text) in enumerate(LINES)))
    cmd = ["ffmpeg", "-y", "-i", str(VIDEO)]
    for clip in clips:
        cmd += ["-i", str(clip)]
    filters = []
    labels = []
    for i, (start, _, _, _) in enumerate(LINES):
        label = f"v{i}"
        filters.append(f"[{i+1}:a]adelay={int(start*1000)}|{int(start*1000)},volume=1.35[{label}]")
        labels.append(f"[{label}]")
    filters.append("[0:a]" + "".join(labels) + "amix=inputs=" + str(len(labels)+1) + ":duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[aout]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(ROOT / "rblox_tales_voiceover.mp4")]
    subprocess.run(cmd, check=True)

if __name__ == "__main__":
    asyncio.run(main())
