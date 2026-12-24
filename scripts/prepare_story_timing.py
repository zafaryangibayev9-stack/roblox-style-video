#!/usr/bin/env python3
"""Set episode duration from narration length and distribute time across shots."""
import json
import math
from pathlib import Path

SPEC_PATH = Path("templates/custom_story_spec.json")
with SPEC_PATH.open("r", encoding="utf-8") as f:
    spec = json.load(f)

story = str(spec.get("narrationEn", "")).strip()
words = len(story.split())
if words < 8:
    raise SystemExit("Story is too short: add at least 8 narration words.")

# About 145 spoken words per minute, plus a short visual opening/ending.
speech_seconds = words / 145 * 60
target_seconds = max(15, min(180, math.ceil(speech_seconds + 2.5)))

shots = spec.get("shots", [])
if not shots:
    raise SystemExit("Story spec must contain at least one shot.")
weights = [max(0.1, float(s.get("durationSec", 1))) for s in shots]
weight_sum = sum(weights)
durations = [round(target_seconds * w / weight_sum, 3) for w in weights]
durations[-1] = round(target_seconds - sum(durations[:-1]), 3)

for shot, duration in zip(shots, durations):
    shot["durationSec"] = duration
spec["durationSeconds"] = target_seconds

with SPEC_PATH.open("w", encoding="utf-8") as f:
    json.dump(spec, f, ensure_ascii=False, indent=2)
    f.write("\\n")

print(f"Story words: {words}")
print(f"Estimated narration: {speech_seconds:.1f}s")
print(f"Rendered episode target: {target_seconds}s")
print("Shot durations: " + ", ".join(f"{d:.1f}s" for d in durations))
