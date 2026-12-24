#!/usr/bin/env python3
"""Create clear, non-overlapping dialogue and narration for the RBlox Tales short."""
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

# Short lines are intentionally used so each speaker has a clear turn.
LINES = [
    ("en-US-GuyNeural", "Narrator", "Rush hour. One empty seat. Two rivals."),
    ("en-US-JennyNeural", "Mo", "That seat is mine!"),
    ("en-US-DavisNeural", "Noob", "Not so fast!"),
    ("en-US-GuyNeural", "Narrator", "Noob gets there first."),
    ("en-US-DavisNeural", "Noob", "Morning!"),
    ("en-US-JennyNeural", "Mo", "You have got to be kidding me!"),
    ("en-US-GuyNeural", "Narrator", "Mo gets the worst seat on the train."),
    ("en-US-JennyNeural", "Mo", "Never taking the subway again!")
]

VOICE_FALLBACKS = {
    "en-US-GuyNeural": ["en-US-ChristopherNeural", "en-US-EricNeural"],
    "en-US-JennyNeural": ["en-US-AriaNeural", "en-US-MichelleNeural"],
    "en-US-DavisNeural": ["en-US-TonyNeural", "en-US-RogerNeural"],
}

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True
    )
    return float(result.stdout.strip())

async def make_clip(index, preferred_voice, text):
    path = VOICE_DIR / f"line_{index:02d}.mp3"
    for voice in [preferred_voice] + VOICE_FALLBACKS.get(preferred_voice, []):
        for attempt in range(1, 4):
            try:
                if path.exists():
                    path.unlink()
                await asyncio.wait_for(
                    edge_tts.Communicate(text, voice).save(str(path)), timeout=45
                )
                if path.exists() and path.stat().st_size > 1000:
                    print(f"Generated line {index + 1}: {voice}")
                    return path
                raise RuntimeError("Empty or incomplete TTS audio")
            except Exception as exc:
                if path.exists():
                    path.unlink()
                print(f"Retry {attempt}/3 for line {index + 1} ({voice}): {exc}")
                await asyncio.sleep(attempt * 3)
    raise RuntimeError(f"Could not generate line {index + 1}")

async def main():
    clips = []
    for i, (voice, _, text) in enumerate(LINES):
        clips.append(await make_clip(i, voice, text))

    video_duration = probe_duration(VIDEO)
    durations = [probe_duration(p) for p in clips]
    total_speech = sum(durations) + 0.18 * (len(clips) - 1)

    # Fit the complete dialogue into the video without overlapping speakers.
    speed = max(1.0, total_speech / max(video_duration - 0.25, 1))
    if speed > 1.35:
        raise RuntimeError(
            f"Dialogue is too long for this video ({total_speech:.1f}s / "
            f"{video_duration:.1f}s). Shorten the lines or make the video longer."
        )

    output = ROOT / "rblox_tales_voiceover.mp4"
    cmd = ["ffmpeg", "-y", "-i", str(VIDEO)]
    for clip in clips:
        cmd += ["-i", str(clip)]

    filters = ["[0:a]volume=0.10[bg]"]
    voice_labels = []
    cursor = 0.10
    for i, duration in enumerate(durations):
        label = f"voice{i}"
        delay = int(cursor * 1000)
        filters.append(
            f"[{i+1}:a]atempo={speed:.4f},adelay={delay}|{delay},"
            f"volume=1.8,highpass=f=100,lowpass=f=10000[{label}]"
        )
        voice_labels.append(f"[{label}]")
        cursor += duration / speed + 0.18

    filters.append(
        "[bg]" + "".join(voice_labels) +
        f"amix=inputs={len(voice_labels)+1}:duration=first:"
        "dropout_transition=0:normalize=0,"
        "alimiter=limit=0.95[aout]"
    )
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "0:v:0", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart", str(output)
    ]
    subprocess.run(cmd, check=True)
    print(f"Created clear voice-over: {output}")
    print(f"Voice speed: {speed:.2f}x; background audio: 10%")

if __name__ == "__main__":
    asyncio.run(main())
