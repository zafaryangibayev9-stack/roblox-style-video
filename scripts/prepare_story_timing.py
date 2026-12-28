#!/usr/bin/env python3
"""Choose a unique RBlox Tales story, build four distinct scene shots, and persist story progress."""
import html, json, math, re, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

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

def translate_with_edge(source):
    # Primary provider: Microsoft Edge's translation endpoint (no API key).
    # It is independent of the Google/MyMemory endpoints that rate-limited Actions.
    pieces=[]
    remaining=source
    while remaining:
        piece=remaining[:900]
        if len(remaining)>900:
            cut=max(piece.rfind(". "),piece.rfind("? "),piece.rfind("! "),piece.rfind(" "))
            if cut>=200: piece=piece[:cut].strip()
        remaining=remaining[len(piece):].strip()
        params=urlencode({"to":"uz","from":"en","isEnterpriseClient":"false"})
        request=Request(
            "https://edge.microsoft.com/translate/translatetext?"+params,
            data=json.dumps([piece],ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type":"application/json",
                "Accept":"application/json",
                "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
            },
            method="POST"
        )
        last_error=None
        for attempt in range(1,4):
            try:
                with urlopen(request,timeout=30) as response:
                    payload=json.loads(response.read().decode("utf-8"))
                translated=str(payload[0]["translations"][0]["text"]).strip()
                if not translated: raise RuntimeError("Microsoft Edge returned empty translation")
                pieces.append(translated)
                last_error=None
                break
            except Exception as exc:
                last_error=exc
                if attempt<3: time.sleep(2**(attempt-1))
        if last_error: raise last_error
        if remaining: time.sleep(0.6)
    return " ".join(pieces)

def translate_with_mymemory(source):
    # Primary provider: MyMemory, avoiding the Google-only shared-runner 429.
    # Keep each request below the service's short-text limit.
    pieces=[]
    remaining=source
    while remaining:
        if len(remaining)<=450:
            piece=remaining
            remaining=""
        else:
            cut=max(remaining.rfind(". ",0,450),remaining.rfind("? ",0,450),remaining.rfind("! ",0,450),remaining.rfind(" ",0,450))
            if cut<120: cut=450
            piece=remaining[:cut].strip()
            remaining=remaining[cut:].strip()
        params=urlencode({"q":piece,"langpair":"en|uz"})
        request=Request(
            "https://api.mymemory.translated.net/get?"+params,
            headers={"User-Agent":"RBlox-Tales-Uzbek-Translator/1.0"}
        )
        with urlopen(request,timeout=25) as response:
            payload=json.loads(response.read().decode("utf-8"))
        if int(payload.get("responseStatus",0))!=200:
            raise RuntimeError("MyMemory returned status "+str(payload.get("responseStatus")))
        translated=html.unescape(str((payload.get("responseData") or {}).get("translatedText",""))).strip()
        if not translated:
            raise RuntimeError("MyMemory returned empty translation")
        pieces.append(translated)
        if remaining: time.sleep(0.8)
    return " ".join(pieces)

def prime_translation_cache(values, cache):
    sources=list(dict.fromkeys(str(x or "").strip() for x in values if str(x or "").strip()))
    missing=[x for x in sources if x not in cache]
    if not missing: return

    failed=[]
    for index, original in enumerate(missing, start=1):
        try:
            cache[original]=translate_with_edge(original)
            print(f"Microsoft Edge Uzbek translation: {index}/{len(missing)}")
            time.sleep(0.6)
        except Exception as edge_error:
            print(f"Microsoft Edge failed for field {index}/{len(missing)}: {edge_error}")
            try:
                cache[original]=translate_with_mymemory(original)
                print(f"MyMemory fallback Uzbek translation: {index}/{len(missing)}")
                time.sleep(0.8)
            except Exception as exc:
                failed.append(original)
                print(f"MyMemory fallback failed for field {index}/{len(missing)}: {exc}")

    if not failed:
        print(f"Uzbek translation completed with Microsoft Edge/MyMemory: {len(missing)} fields.")
        return

    # Last fallback: Google batch translation. English publishing remains blocked
    # if both providers fail; never silently publish untranslated text.
    from deep_translator import GoogleTranslator
    translator=GoogleTranslator(source="auto", target="uz")
    marker="\n\nRBLOX_ITEM_BOUNDARY_7F3A9C\n\n"
    payload=marker.join(failed)
    last_error=None
    for attempt in range(1, 3):
        try:
            translated=translator.translate(payload)
            parts=translated.split(marker) if translated else []
            if len(parts)!=len(failed):
                raise RuntimeError(f"Google fallback boundaries changed ({len(parts)} for {len(failed)} items)")
            for original,result in zip(failed,parts):
                result=result.strip()
                if not result: raise RuntimeError("Google fallback returned an empty field")
                cache[original]=result
            print(f"Google fallback translated {len(failed)} remaining fields.")
            return
        except Exception as exc:
            last_error=exc
            print(f"Google fallback retry {attempt}/2: {exc}")
            if attempt<2: time.sleep(20*attempt)
    raise SystemExit(f"Uzbek translation failed with all providers; refusing to publish English content: {last_error}")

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
# The previous bank reused the exact same four poses, expressions and dialogue for
# every story. Select a deterministic, story-specific performance and camera grammar.
visual_profiles=[
    {"poses":["idle","run","recoil","cheer"],"other":["deadpan","walk","sit","idle"],"faces":["shocked","angry","dizzy","grin"],"other_faces":["deadpan","smile","chill","smile"],"cameras":["close_up","side_track","fall_follow","wide_two_shot"]},
    {"poses":["walk","jump","head_turn","wave"],"other":["idle","run","walk","cheer"],"faces":["smile","scared","shocked","happy"],"other_faces":["chill","shocked","deadpan","grin"],"cameras":["push_in","high_iso","side_track","pull_out"]},
    {"poses":["sit","run","slam","wave"],"other":["walk","idle","recoil","cheer"],"faces":["deadpan","shocked","angry","smile"],"other_faces":["smirk","chill","dizzy","grin"],"cameras":["hero_low","close_up","fall_follow","wide_aisle"]},
    {"poses":["walk","push_cart","recoil","cheer"],"other":["idle","walk","sit","wave"],"faces":["chill","smirk","shocked","happy"],"other_faces":["smile","deadpan","scared","grin"],"cameras":["side_track","wide_two_shot","high_iso","push_in"]},
    {"poses":["idle","zombie_walk","faceplant","wave"],"other":["walk","run","recoil","cheer"],"faces":["sleepy","scared","tears","grin"],"other_faces":["deadpan","angry","shocked","smile"],"cameras":["high_iso","side_track","close_up","pull_out"]},
    {"poses":["run","ride_cart","recoil","cheer"],"other":["idle","walk","sit","wave"],"faces":["happy","angry","dizzy","smile"],"other_faces":["chill","smirk","shocked","grin"],"cameras":["push_in","wide_aisle","fall_follow","hero_low"]},
    {"poses":["walk","hang_strap","one_leg_freeze","wave"],"other":["idle","sit","run","cheer"],"faces":["smirk","shocked","deadpan","grin"],"other_faces":["smile","chill","scared","happy"],"cameras":["close_up","fall_follow","high_iso","wide_two_shot"]},
    {"poses":["idle","sword_slash","plank_fall","cheer"],"other":["walk","run","recoil","wave"],"faces":["chill","angry","shocked","happy"],"other_faces":["deadpan","smile","dizzy","grin"],"cameras":["hero_low","side_track","fall_follow","pull_out"]}
]
profile=visual_profiles[idx%len(visual_profiles)]
values["poses"]=profile["poses"]
values["expressions"]=profile["faces"]
values["chat"]=[" ".join(x.split()[:6]) for x in beats]
caps=list(story.get("captions",[]))
prime_translation_cache([story["title"],hook_source,narration,*beats,*values["chat"],*caps], translation_cache)
title_uz=translate_uz(story["title"], translation_cache)
hook_uz=translate_uz(hook_source, translation_cache)
narration_uz=translate_uz(narration, translation_cache)
beats_uz=[translate_uz(x, translation_cache) for x in beats]
values_uz={"chat":[translate_uz(x, translation_cache) for x in values["chat"]]}
# Keep the story's intended opening location, but vary the next three sets.
# The old bank repeated only 16 complete routes across 100 stories.
scene_names=list(scene_sets)
if len(scene_names)<4: raise SystemExit("At least four unique scene sets are required")
original_route=list(story.get("sceneRoute",[]))
anchor=original_route[0] if original_route and original_route[0] in scene_sets else scene_names[idx%len(scene_names)]
other_names=[name for name in scene_names if name!=anchor]
route_rank=sum(1 for previous in stories[:idx] if previous.get("sceneRoute") and previous["sceneRoute"][0]==anchor)
# Factorial unranking gives each story with the same opening set a distinct three-set route.
first_index=route_rank%len(other_names)
first=other_names.pop(first_index)
second_index=(route_rank//(len(scene_names)-1))%len(other_names)
second=other_names.pop(second_index)
third_index=(route_rank//((len(scene_names)-1)*(len(scene_names)-2)))%len(other_names)
third=other_names.pop(third_index)
route=[anchor,first,second,third]
if len(set(route))!=4: raise SystemExit("Generated scene route is not unique: "+story["id"])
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
cameras=profile["cameras"]
roles=["Hook","Build-up","Unexpected twist","Payoff"]
formations=[
    [[-0.58,0,0.16],[0.58,0,-0.24]],
    [[-0.72,0,-0.12],[0.48,0,0.18]],
    [[0.48,0,0.16],[-0.62,0,-0.24]],
    [[-0.22,0,0.26],[0.72,0,-0.34]]
]
formation=formations[(idx//len(visual_profiles))%len(formations)]
for i,shot in enumerate(shots[:4]):
    beat=beats[i]; backdrop=route[i]
    shot["role"]=roles[i]; shot["backdrop"]=backdrop
    set_description=scene_sets[backdrop].get("description",backdrop.replace("_"," "))
    shot["environmentEn"]=f"{set_description} Distinct landmark layout and props must remain visible behind the Roblox characters."
    shot["beatIntent"]=beat; shot["audienceRead"]=beat; shot["actionEn"]=beat
    shot["cameraEn"]=f"{cameras[i]} framing in a clearly recognizable {backdrop.replace('_',' ')} set"
    shot["faceEn"]="Mo and Noob react naturally to the story with expressive classic Roblox faces."
    shot["chatEn"]=values_uz["chat"][i]
    shot["caption"]=translate_uz(caps[i], translation_cache) if i<len(caps) else " ".join(beats_uz[i].split()[:6]).upper()
    shot["camera"]={"preset":cameras[i],"shake":[0.0,0.012,0.028,0.008][i]}
    shot.pop("interaction",None); shot.pop("props",None)
    for j,actor in enumerate(shot.get("actors",[])):
        actor.pop("gaze",None)
        actor["pose"]=values["poses"][i] if j==0 else profile["other"][i]
        actor["expression"]=values["expressions"][i] if j==0 else profile["other_faces"][i]
        actor["yaw"]=([-0.18,0.12,-0.24,0.08][i] if j==0 else [0.16,-0.12,0.20,-0.18][i])
        mark=formation[j]
        actor["pos"]=[round(mark[0]+(i-1.5)*0.035*(1 if j==0 else -1),3),mark[1],round(mark[2]+(i%2)*0.06,3)]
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
