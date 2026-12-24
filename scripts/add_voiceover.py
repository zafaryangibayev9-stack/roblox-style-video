#!/usr/bin/env python3
"""Add spoken English narration and character dialogue to the rendered short."""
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

# Alternate voices are tried if the preferred voice temporarily fails.
VOICE_FALLBACKS = {
    "en-US-GuyNeural": ["en-US-ChristopherNeural", "en-US-EricNeural"],
    "en-US-JennyNeural": ["en-US-AriaNeural", "en-US-MichelleNeural"],
    "en-US-DavisNeural": ["en-US-TonyNeural", "en-US-RogerNeural"],
}

async def make_clip(index, preferred_voice, text):
    path = VOICE_DIR / f"line_{index:02d}.mp3"
    voices = [preferred_voice] + VOICE_FALLBACKS.get(preferred_voice, [])
    last_error = None

    # Generate one request at a time to avoid Edge TTS rate limiting.
    for voice in voices:
        for attempt in range(1, 4):
            try:
                if path.exists():
                    path.unlink()
                await asyncio.wait_for(
                    edge_tts.Communicate(text, voice).save(str(path)),
                    timeout=45
                )
                if path.exists() and path.stat().st_size > 1000:
                    print(f"Voice line {index + 1} generated with {voice}")
                    return path
                raise RuntimeError("TTS returned an empty or incomplete audio file")
            except Exception as exc:
                last_error = exc
                if path.exists():
                    path.unlink()
                wait = attempt * 3
                print(f"TTS retry {attempt}/3 for line {index + 1} ({voice}): {exc}")
                await asyncio.sleep(wait)

    raise RuntimeError(f"Could not generate voice line {index + 1}: {last_error}")

async def main():
    clips = []
    for i, (_, voice, _, text) in enumerate(LINES):
        clips.append(await make_clip(i, voice, text))

    output = ROOT / "rblox_tales_voiceover.mp4"
    cmd = ["ffmpeg", "-y", "-i", str(VIDEO)]
    for clip in clips:
        cmd += ["-i", str(clip)]

    filters = []
    labels = []
    for i, (start, _, _, _) in enumerate(LINES):
        label = f"v{i}"
        delay = int(start * 1000)
        filters.append(f"[{i+1}:a]adelay={delay}|{delay},volume=1.35[{label}]")
        labels.append(f"[{label}]")

    filters.append(
        "[0:a]" + "".join(labels) +
        f"amix=inputs={len(labels)+1}:duration=first:dropout_transition=0:normalize=0,"
        "alimiter=limit=0.95[aout]"
    )
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "0:v:0", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart", str(output)
    ]
    subprocess.run(cmd, check=True)
    print(f"Voice-over video created: {output}")

if __name__ == "__main__":
    asyncio.run(main())
