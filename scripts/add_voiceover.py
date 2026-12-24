#!/usr/bin/env python3
"""Create one continuous narrator voice-over for a 45-second RBlox Tales Short."""
import asyncio
import subprocess
from pathlib import Path
import edge_tts

ROOT = Path("out/rblox-tales-youtube-short")
VIDEO = next((p for p in ROOT.glob("*.mp4") if p.name != "rblox_tales_voiceover.mp4"), None)
if not VIDEO:
    raise SystemExit("No rendered MP4 found")

VOICE_DIR = ROOT / "voice"
VOICE_DIR.mkdir(parents=True, exist_ok=True)
VOICE_FILE = VOICE_DIR / "full_story.mp3"
OUTPUT = ROOT / "rblox_tales_voiceover.mp4"

# Continuous narration designed for the 45-second Short.
STORY = (
    "Rush hour is chaos, and Mo has just spotted the last empty seat on the subway. "
    "He looks at Noob, then back at the seat. It is a race! Mo charges down the aisle, "
    "sure that victory is his. But Noob calmly takes a shortcut and sits down first. "
    "Mo skids to a stop. He cannot believe it. The train suddenly jolts, and Mo grabs "
    "the overhead strap to keep from falling. Now he is dangling beside Noob like a "
    "human keychain. Noob barely even looks up. Mo sighs and says, what a terrible commute!"
)

PREFERRED_VOICE = "en-US-GuyNeural"
FALLBACK_VOICES = ["en-US-ChristopherNeural", "en-US-EricNeural"]

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True
    )
    return float(result.stdout.strip())

async def make_narration():
    for voice in [PREFERRED_VOICE] + FALLBACK_VOICES:
        for attempt in range(1, 4):
            try:
                if VOICE_FILE.exists():
                    VOICE_FILE.unlink()
                await asyncio.wait_for(
                    edge_tts.Communicate(STORY, voice).save(str(VOICE_FILE)),
                    timeout=60
                )
                if VOICE_FILE.exists() and VOICE_FILE.stat().st_size > 1000:
                    print(f"Generated one continuous narration with {voice}")
                    return voice
                raise RuntimeError("Empty or incomplete TTS audio")
            except Exception as exc:
                if VOICE_FILE.exists():
                    VOICE_FILE.unlink()
                print(f"Retry {attempt}/3 for {voice}: {exc}")
                await asyncio.sleep(attempt * 3)
    raise RuntimeError("Could not generate the single narrator voice-over")

async def main():
    voice = await make_narration()
    video_duration = probe_duration(VIDEO)
    narration_duration = probe_duration(VOICE_FILE)
    speed = max(1.0, narration_duration / max(video_duration - 0.25, 1))
    if speed > 1.35:
        raise RuntimeError(
            f"Narration is too long ({narration_duration:.1f}s) for "
            f"the {video_duration:.1f}s video. Shorten STORY."
        )

    cmd = [
        "ffmpeg", "-y", "-i", str(VIDEO), "-i", str(VOICE_FILE),
        "-filter_complex",
        f"[0:a]volume=0.10[bg];"
        f"[1:a]atempo={speed:.4f},volume=1.8,highpass=f=100,"
        "lowpass=f=10000,adelay=100|100[voice];"
        "[bg][voice]amix=inputs=2:duration=first:dropout_transition=0:"
        "normalize=0,alimiter=limit=0.95[aout]",
        "-map", "0:v:0", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart", str(OUTPUT)
    ]
    subprocess.run(cmd, check=True)
    print(f"Created single-narrator voice-over: {OUTPUT}")
    print(f"Voice: {voice}; speed: {speed:.2f}x; background audio: 10%")

if __name__ == "__main__":
    asyncio.run(main())
