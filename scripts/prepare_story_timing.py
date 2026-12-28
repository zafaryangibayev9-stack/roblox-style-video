#!/usr/bin/env python3
"""Choose a unique RBlox Tales story, build four distinct scene shots, and persist story progress."""
import json, math, re, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

SPEC_PATH=Path("templates/custom_story_spec.json")
BANK_PATH=Path("stories/story_bank.json")
STATE_PATH=Path("stories/story_state.json")
MAX_PART_WORDS=90
ENGINE_HISTORY_URL="https://raw.githubusercontent.com/zafaryangibayev9-stack/Roblox-Shorts-Engine/main/roblox-shorts/history.json"

def translate_uz(value, cache):
    source=str(value or "").strip()
    if not source: return source
    if source not in cache:
        raise RuntimeError("Translation cache was not primed for: "+source[:80])
    return cache[source]

def prime_translation_cache(values, cache):
    # Translate the whole selected story in ONE request. Calling Google once
    # per title/beat/caption triggers 429s on shared GitHub-hosted runner IPs.
    sources=list(dict.fromkeys(str(x or "").strip() for x in values if str(x or "").strip()))
    missing=[x for x in sources if x not in cache]
    if not missing: return
    from deep_translator import GoogleTranslator
    translator=GoogleTranslator(source="auto", target="uz")
    marker="\n\nRBLOX_ITEM_BOUNDARY_7F3A9C\n\n"
    payload=marker.join(missing)
    last_error=None
    for attempt in range(1, 4):
        try:
            translated=translator.translate(payload)
            if not translated or not translated.strip():
                raise RuntimeError("Translator returned empty Uzbek text")
            parts=translated.split(marker)
            if len(parts)!=len(missing):
                raise RuntimeError(f"Batch translation boundaries changed ({len(parts)} for {len(missing)} items)")
            for original, result in zip(missing, parts):
                result=result.strip()
                if not result: raise RuntimeError("Translator returned an empty story field")
                cache[original]=result
            print(f"Uzbek translation: {len(missing)} text fields translated in one request.")
            return
        except Exception as exc:
            last_error=exc
            print(f"Uzbek batch translation retry {attempt}/3: {exc}")
            if attempt < 3: time.sleep(30 * attempt)
    raise SystemExit(f"Uzbek batch translation failed; refusing to publish English content: {last_error}")

def normalize_text(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()

def load_engine_history():
    request=Request(ENGINE_HISTORY_URL, headers={"User-Agent":"RBlox-Tales-story-dedup/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise SystemExit(f"Cannot verify Roblox-Shorts-Engine history (HTTP {exc.code}); refusing to risk duplicate content.")
    except Exception as exc:
        raise SystemExit(f"Cannot verify cross-project story history ({exc}); refusing to risk duplicate content.")

def sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", str(text).strip()) if x.strip()]

def split_parts(text):
    out=[]; current=[]
    for sentence in sentences(text):
        if current and len(" ".join(current+[sentence]).split())>MAX_PART_WORDS:
            out.append(" ".join(current)); current=[sentence]
        else:
            current.append(sentence)
    if current: out.append(" ".join(current))
    return out or [str(text).strip()]

bank=json.loads(BANK_PATH.read_text(encoding="utf-8"))
stories=bank.get("stories",[])
if len(stories)<20: raise SystemExit("Story bank must contain at least 20 stories")
ids=[s.get("id") for s in stories]
titles=[s.get("title","").strip().casefold() for s in stories]
narrations=[" ".join(s.get("narration","").split()).casefold() for s in stories]
if len(set(ids))!=len(ids): raise SystemExit("Duplicate story IDs detected")
if len(set(titles))!=len(titles): raise SystemExit("Duplicate story titles detected")
if len(set(narrations))!=len(narrations): raise SystemExit("Duplicate story narrations detected")
scene_sets=bank.get("sceneSets",{})
if len(scene_sets)<8: raise SystemExit("At least 8 custom scene sets are required")

default_state={"version":2,"next_story_index":0,"active_story_id":None,"next_part_index":0,"total_parts":0}
state=json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else default_state
active=state.get("active_story_id")
if active:
    idx=next((i for i,s in enumerate(stories) if s["id"]==active),None)
    if idx is None: raise SystemExit("Saved active story is missing: "+str(active))
    story=stories[idx]; parts=split_parts(story["narration"]); part=int(state.get("next_part_index",0))
else:
    idx=int(state.get("next_story_index",0))
    if idx < 0 or idx >= len(stories):
        raise SystemExit(f"Unique story bank exhausted ({len(stories)} stories). Add new original stories; refusing to recycle old content.")
    story=stories[idx]; parts=split_parts(story["narration"]); part=0
engine_history=load_engine_history()
candidate_title=normalize_text(story.get("title"))
candidate_text=normalize_text(" ".join(sentences(story.get("narration",""))))
for previous in engine_history:
    if candidate_title and candidate_title == normalize_text(previous.get("title")):
        raise SystemExit("Duplicate story title already used in Roblox-Shorts-Engine: "+story["title"])
    previous_key=str(previous.get("storyKey",""))
    if candidate_text and previous_key:
        previous_text=" ".join(previous_key.split("|")[1:])
        if candidate_text == normalize_text(previous_text):
            raise SystemExit("Duplicate story narration already used in Roblox-Shorts-Engine: "+story["title"])
if not 0<=part<len(parts): raise SystemExit("Saved story part index is invalid")
narration=parts[part]
translation_cache={}
hook_source=story.get("hook",story["title"].upper()) if part==0 else f"PART {part+1}: {story['title'].upper()}"
beat_lines=sentences(narration)
beats=(beat_lines+story.get("beats",[]))[:4]
while len(beats)<4: beats.append(narration)
defaults={"chat":["WAIT!","LOOK!","NO WAY!","LET'S GO!"],"poses":["idle","run","recoil","cheer"],"expressions":["shocked","angry","shocked","grin"]}
values={}
for key,fallback in defaults.items():
    values[key]=list(story.get(key,fallback))[:4]
    while len(values[key])<4: values[key].append(fallback[len(values[key])])
caps=list(story.get("captions",[]))
prime_translation_cache([story["title"],hook_source,narration,*beats,*values["chat"],*caps], translation_cache)
title_uz=translate_uz(story["title"], translation_cache)
hook_uz=translate_uz(hook_source, translation_cache)
narration_uz=translate_uz(narration, translation_cache)
beats_uz=[translate_uz(x, translation_cache) for x in beats]
values_uz={key:[translate_uz(x, translation_cache) for x in items] for key,items in values.items()}
route=list(story.get("sceneRoute",[]))
if len(route)<4 or len(set(route[:4]))!=4: raise SystemExit("Story must use four different locations: "+story["id"])
route=route[:4]
missing=[x for x in route if x not in scene_sets]
if missing: raise SystemExit("Story uses unknown scene sets: "+", ".join(missing))
title=title_uz if len(parts)==1 else f"{title_uz} ({part+1}-qism)"
hook=hook_uz
with SPEC_PATH.open(encoding="utf-8") as f: spec=json.load(f)
shots=spec.get("shots",[])
if len(shots)<4: raise SystemExit("Base scene needs at least four shots")
spec["backdrops"]=scene_sets
spec["slug"]=f"{story['id']}_part_{part+1}"
spec["titleEn"]=title; spec["titleZh"]=title; spec["backdrop"]=route[0]
spec["hookText"]=hook; spec["narrationEn"]=narration_uz; spec["captions"]="en"
spec["publish"]={
    **(spec.get("publish") or {}),
    "lang":"en",
    "title":title,
    "titles":[title, f"{title} | Roblox hikoyasi"],
    "description":narration_uz[:450]+"\n\nRBlox Tales — yangi o‘zbekcha Roblox hikoyalari!",
    "hashtags":["RobloxUzbek","RobloxHikoya","UzbekShorts","RBloxTales","Shorts"],
    "commentPrompt":"Sizningcha, keyin nima bo‘ladi? Izohlarda yozing!",
    "pinnedComment":"Yana qanday Roblox hikoyasini ko‘rishni xohlaysiz?"
}
spec["environmentEn"]="Four-scene Roblox story: "+" -> ".join(x.replace("_"," ") for x in route)
spec.pop("stageTargets",None)
cameras=["close_up","medium","wide_two_shot","medium"]
roles=["Hook","Build-up","Unexpected twist","Payoff"]
for i,shot in enumerate(shots[:4]):
    beat=beats[i]; backdrop=route[i]
    shot["role"]=roles[i]; shot["backdrop"]=backdrop
    shot["environmentEn"]=f"Custom 3D Roblox location: {backdrop.replace('_',' ')}. Show its scene-specific landmark, colors and props."
    shot["beatIntent"]=beat; shot["audienceRead"]=beat; shot["actionEn"]=beat
    shot["cameraEn"]=f"{cameras[i]} framing in a clearly recognizable {backdrop.replace('_',' ')} set"
    shot["faceEn"]="Mo and Noob react naturally to the story with expressive classic Roblox faces."
    shot["chatEn"]=values_uz["chat"][i]
    shot["caption"]=translate_uz(caps[i], translation_cache) if i<len(caps) else " ".join(beats_uz[i].split()[:6]).upper()
    shot["camera"]={"preset":cameras[i]}
    shot.pop("interaction",None); shot.pop("props",None)
    for j,actor in enumerate(shot.get("actors",[])):
        actor.pop("gaze",None)
        actor["pose"]=values["poses"][i] if j==0 else ("idle" if values["poses"][i]!="idle" else "walk")
        actor["expression"]=values["expressions"][i] if j==0 else "deadpan"
        actor["yaw"]=0.0 if j==0 else 0.18
        actor["pos"]=[-0.38+0.10*i,0,0.12] if j==0 else [0.38-0.08*i,0,-0.12]
    if isinstance(shot.get("performance"),dict):
        shot["performance"]["reactionCause"]=beat
        shot["performance"]["primaryEmotion"]=values["expressions"][i]
words=len(narration.split()); speech=words/145*60
target=max(15,min(180,math.ceil(speech+2.5)))
weights=[max(0.1,float(x.get("durationSec",1))) for x in shots[:4]]
total=sum(weights); durations=[round(target*x/total,3) for x in weights]
durations[-1]=round(target-sum(durations[:-1]),3)
for shot,duration in zip(shots[:4],durations): shot["durationSec"]=duration
spec["durationSeconds"]=target
SPEC_PATH.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
if part+1<len(parts):
    newstate={"version":2,"next_story_index":idx,"active_story_id":story["id"],"next_part_index":part+1,"total_parts":len(parts)}
else:
    newstate={"version":2,"next_story_index":idx+1,"active_story_id":None,"next_part_index":0,"total_parts":0}
STATE_PATH.write_text(json.dumps(newstate,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(f"Story: {story['id']} — {title}")
print("Language: Uzbek (uz-UZ); translated narration, hook, dialogue, captions and publish copy.")
print(f"Part: {part+1}/{len(parts)}; words: {words}; estimated narration: {speech:.1f}s; target: {target}s")
print("Scene route: "+" -> ".join(route))
