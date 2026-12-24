#!/usr/bin/env python3
"""Select one of 100 unique stories, build four distinct scene cuts, and time the episode."""
import json
import math
import os
from pathlib import Path

SPEC_PATH = Path("templates/custom_story_spec.json")
BANK_PATH = Path("stories/story_bank.json")

with BANK_PATH.open("r", encoding="utf-8") as f:
    bank = json.load(f)
stories = bank.get("stories", [])
if len(stories) != 100:
    raise SystemExit(f"Expected exactly 100 stories, found {len(stories)}")

run_number = max(1, int(os.environ.get("GITHUB_RUN_NUMBER", "1")))
episode_index = (run_number - 1) % len(stories)
story = stories[episode_index]

with SPEC_PATH.open("r", encoding="utf-8") as f:
    spec = json.load(f)

shots = spec.get("shots", [])
if len(shots) < 4:
    raise SystemExit("The base scene must contain at least four shots.")

scene_route = story.get("sceneRoute", [])
if len(scene_route) < 4 or len(set(scene_route[:4])) != 4:
    raise SystemExit(f"Story {story['id']} must have four different scene backdrops.")
scene_route = scene_route[:4]

spec["slug"] = story["id"]
spec["titleEn"] = story["title"]
spec["titleZh"] = story["title"]
spec["backdrop"] = scene_route[0]
spec["hookText"] = story["hook"]
spec["narrationEn"] = story["narration"]
spec["captions"] = "en"
spec.pop("stageTargets", None)
spec["environmentEn"] = "Four-cut Roblox story journey: " + " -> ".join(
    name.replace("_", " ") for name in scene_route
)

camera_presets = ["close_up", "medium", "wide_two_shot", "medium"]
for index, shot in enumerate(shots):
    beat = story["beats"][index % len(story["beats"])]
    backdrop = scene_route[index]
    shot["role"] = ["Hook", "Build-up", "Unexpected twist", "Funny payoff"][index]
    shot["backdrop"] = backdrop
    shot["environmentEn"] = f"Distinct Roblox-style {backdrop.replace('_', ' ')} location."
    shot["beatIntent"] = beat
    shot["audienceRead"] = beat
    shot["actionEn"] = beat
    shot["cameraEn"] = f"{camera_presets[index]} framing in a visibly different {backdrop.replace('_', ' ')} location"
    shot["faceEn"] = "Mo reacts with expressive Roblox face animation while Noob stays playfully deadpan."
    shot["chatEn"] = story["chat"][index]
    shot["caption"] = story["captions"][index]
    shot["camera"] = {"preset": camera_presets[index]}
    shot.pop("interaction", None)
    shot.pop("props", None)
    actors = shot.get("actors", [])
    for actor_index, actor in enumerate(actors):
        actor.pop("gaze", None)
        actor["pose"] = story["poses"][index] if actor_index == 0 else (
            "idle" if story["poses"][index] != "idle" else "walk"
        )
        actor["expression"] = story["expressions"][index] if actor_index == 0 else "deadpan"
        actor["yaw"] = 0.0 if actor_index == 0 else 0.18
        actor["pos"] = ([-0.38 + 0.10 * index, 0, 0.12] if actor_index == 0
                        else [0.38 - 0.08 * index, 0, -0.12])
    if isinstance(shot.get("performance"), dict):
        shot["performance"]["reactionCause"] = beat
        shot["performance"]["primaryEmotion"] = story["expressions"][index]

words = len(story["narration"].split())
speech_seconds = words / 145 * 60
target_seconds = max(15, min(180, math.ceil(speech_seconds + 2.5)))
weights = [max(0.1, float(s.get("durationSec", 1))) for s in shots]
weight_sum = sum(weights)
durations = [round(target_seconds * w / weight_sum, 3) for w in weights]
durations[-1] = round(target_seconds - sum(durations[:-1]), 3)
for shot, duration in zip(shots, durations):
    shot["durationSec"] = duration
spec["durationSeconds"] = target_seconds

with SPEC_PATH.open("w", encoding="utf-8") as f:
    json.dump(spec, f, ensure_ascii=False, indent=2)
    f.write("\n")

print(f"Selected episode {episode_index + 1}/100: {story['id']}")
print(f"Title: {story['title']}")
print("Scene route: " + " -> ".join(scene_route))
print(f"Story words: {words}")
print(f"Estimated narration: {speech_seconds:.1f}s")
print(f"Rendered episode target: {target_seconds}s")
print("Shot durations: " + ", ".join(f"{d:.1f}s" for d in durations))
