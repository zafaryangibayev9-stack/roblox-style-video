#!/usr/bin/env python3
"""Choose and persist a story episode/part for RBlox Tales."""
import json
import math
import re
from pathlib import Path

SPEC_PATH = Path("templates/custom_story_spec.json")
BANK_PATH = Path("stories/story_bank.json")
STATE_PATH = Path("stories/story_state.json")
MAX_PART_WORDS = 90

def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\\s+", str(text).strip())
    return [p.strip() for p in parts if p.strip()]

def split_story(text):
    sentences = split_sentences(text)
    chunks, current = [], []
    for sentence in sentences:
        candidate = " ".join(current + [sentence])
        if current and len(candidate.split()) > MAX_PART_WORDS:
            chunks.append(" ".join(current))
            current = [sentence]
        else:
            current.append(sentence)
    if current:
        chunks.append(" ".join(current))
    return chunks or [str(text).strip()]

bank = json.loads(BANK_PATH.read_text(encoding="utf-8"))
stories = bank.get("stories", [])
if not stories:
    raise SystemExit("stories/story_bank.json contains no stories")

if STATE_PATH.exists():
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
else:
    state = {"next_story_index": 0, "active_story_id": None, "next_part_index": 0, "total_parts": 0}

active_id = state.get("active_story_id")
if active_id:
    story_index = next((i for i, s in enumerate(stories) if s["id"] == active_id), None)
    if story_index is None:
        raise SystemExit(f"Saved active story not found in story bank: {active_id}")
    story = stories[story_index]
    chunks = split_story(story["narration"])
    part_index = int(state.get("next_part_index", 0))
else:
    story_index = int(state.get("next_story_index", 0)) % len(stories)
    story = stories[story_index]
    chunks = split_story(story["narration"])
    part_index = 0

if not 0 <= part_index < len(chunks):
    raise SystemExit(f"Invalid saved part {part_index + 1} for {story['id']} ({len(chunks)} parts)")

part_text = chunks[part_index]
part_sentences = split_sentences(part_text)
part_story = dict(story)
part_story["narration"] = part_text
part_story["beats"] = (part_sentences + story.get("beats", []))[:4]
while len(part_story["beats"]) < 4:
    part_story["beats"].append(part_text)
part_story["title"] = story["title"] if len(chunks) == 1 else f"{story['title']} (Part {part_index + 1})"
part_story["hook"] = story["hook"] if part_index == 0 else f"PART {part_index + 1}: {story['title'].upper()}"
part_story["captions"] = list(story.get("captions", ["THE STORY", "THE PROBLEM", "THE TWIST", "THE END"]))[:4]
part_story["chat"] = list(story.get("chat", ["WAIT!", "OH NO!", "WHAT?!", "WOW!"]))[:4]
part_story["poses"] = list(story.get("poses", ["idle", "run", "recoil", "cheer"]))[:4]
part_story["expressions"] = list(story.get("expressions", ["shocked", "angry", "shocked", "grin"]))[:4]
for key, defaults in [
    ("captions", ["THE STORY", "THE PROBLEM", "THE TWIST", "THE END"]),
    ("chat", ["WAIT!", "OH NO!", "WHAT?!", "WOW!"]),
    ("poses", ["idle", "run", "recoil", "cheer"]),
    ("expressions", ["shocked", "angry", "shocked", "grin"]),
]:
    while len(part_story[key]) < 4:
        part_story[key].append(defaults[len(part_story[key])])

with SPEC_PATH.open("r", encoding="utf-8") as f:
    spec = json.load(f)
shots = spec.get("shots", [])
if len(shots) < 4:
    raise SystemExit("The base scene must contain at least four shots.")

scene_route = list(story.get("sceneRoute", []))
if len(scene_route) < 4 or len(set(scene_route[:4])) != 4:
    raise SystemExit(f"Story {story['id']} must have four different scene backdrops.")
scene_route = scene_route[:4]
if part_index:
    scene_route = scene_route[part_index % 4:] + scene_route[:part_index % 4]

spec["slug"] = f"{story['id']}_part_{part_index + 1}"
spec["titleEn"] = part_story["title"]
spec["titleZh"] = part_story["title"]
spec["backdrop"] = scene_route[0]
spec["hookText"] = part_story["hook"]
spec["narrationEn"] = part_text
spec["captions"] = "en"
spec.pop("stageTargets", None)
spec["environmentEn"] = "Roblox story journey: " + " -> ".join(n.replace("_", " ") for n in scene_route)

camera_presets = ["close_up", "medium", "wide_two_shot", "medium"]
roles = ["Hook", "Build-up", "Unexpected twist", "Payoff"]
for index, shot in enumerate(shots):
    beat = part_story["beats"][index]
    backdrop = scene_route[index]
    shot["role"] = roles[index]
    shot["backdrop"] = backdrop
    shot["environmentEn"] = f"Distinct Roblox-style {backdrop.replace('_', ' ')} location."
    shot["beatIntent"] = beat
    shot["audienceRead"] = beat
    shot["actionEn"] = beat
    shot["cameraEn"] = f"{camera_presets[index]} framing in a visibly different {backdrop.replace('_', ' ')} location"
    shot["faceEn"] = "Mo reacts with expressive Roblox face animation while Noob stays playfully deadpan."
    shot["chatEn"] = part_story["chat"][index]
    shot["caption"] = part_story["captions"][index]
    shot["camera"] = {"preset": camera_presets[index]}
    shot.pop("interaction", None)
    shot.pop("props", None)
    actors = shot.get("actors", [])
    for actor_index, actor in enumerate(actors):
        actor.pop("gaze", None)
        actor["pose"] = part_story["poses"][index] if actor_index == 0 else ("idle" if part_story["poses"][index] != "idle" else "walk")
        actor["expression"] = part_story["expressions"][index] if actor_index == 0 else "deadpan"
        actor["yaw"] = 0.0 if actor_index == 0 else 0.18
        actor["pos"] = ([-0.38 + 0.10 * index, 0, 0.12] if actor_index == 0 else [0.38 - 0.08 * index, 0, -0.12])
    if isinstance(shot.get("performance"), dict):
        shot["performance"]["reactionCause"] = beat
        shot["performance"]["primaryEmotion"] = part_story["expressions"][index]

words = len(part_text.split())
speech_seconds = words / 145 * 60
target_seconds = max(15, min(180, math.ceil(speech_seconds + 2.5)))
weights = [max(0.1, float(s.get("durationSec", 1))) for s in shots]
weight_sum = sum(weights)
durations = [round(target_seconds * w / weight_sum, 3) for w in weights]
durations[-1] = round(target_seconds - sum(durations[:-1]), 3)
for shot, duration in zip(shots, durations):
    shot["durationSec"] = duration
spec["durationSeconds"] = target_seconds

SPEC_PATH.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")

# Advance state in the working tree. The workflow commits this only after YouTube upload succeeds.
if part_index + 1 < len(chunks):
    next_state = {
        "version": 1,
        "next_story_index": story_index,
        "active_story_id": story["id"],
        "next_part_index": part_index + 1,
        "total_parts": len(chunks),
    }
else:
    next_state = {
        "version": 1,
        "next_story_index": (story_index + 1) % len(stories),
        "active_story_id": None,
        "next_part_index": 0,
        "total_parts": 0,
    }
STATE_PATH.write_text(json.dumps(next_state, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")

print(f"Story: {story['id']} — {part_story['title']}")
print(f"Part: {part_index + 1}/{len(chunks)}")
print(f"Story words in this Short: {words}")
print(f"Estimated narration: {speech_seconds:.1f}s")
print(f"Rendered target: {target_seconds}s")
print("Scene route: " + " -> ".join(scene_route))
