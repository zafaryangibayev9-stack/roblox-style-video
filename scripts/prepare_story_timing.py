#!/usr/bin/env python3
import json, math, re
from pathlib import Path
SPEC_PATH=Path("templates/custom_story_spec.json")
BANK_PATH=Path("stories/story_bank.json")
STATE_PATH=Path("stories/story_state.json")
MAX_PART_WORDS=90
def sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", str(text).strip()) if x.strip()]
def split_parts(text):
    out=[]; current=[]
    for sentence in sentences(text):
        if current and len(" ".join(current+[sentence]).split())>MAX_PART_WORDS:
            out.append(" ".join(current)); current=[sentence]
        else: current.append(sentence)
    if current: out.append(" ".join(current))
    return out or [str(text).strip()]
bank=json.loads(BANK_PATH.read_text(encoding="utf-8"))
stories=bank.get("stories",[])
if not stories: raise SystemExit("No stories found in story_bank.json")
state=json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {"next_story_index":0,"active_story_id":None,"next_part_index":0}
active=state.get("active_story_id")
if active:
    idx=next((i for i,s in enumerate(stories) if s["id"]==active),None)
    if idx is None: raise SystemExit("Saved active story is missing from story bank: "+str(active))
    story=stories[idx]; parts=split_parts(story["narration"]); part=int(state.get("next_part_index",0))
else:
    idx=int(state.get("next_story_index",0))%len(stories)
    story=stories[idx]; parts=split_parts(story["narration"]); part=0
if not 0<=part<len(parts): raise SystemExit("Saved story part index is invalid")
narration=parts[part]
beat_lines=sentences(narration)
beats=(beat_lines+story.get("beats",[]))[:4]
while len(beats)<4: beats.append(narration)
defaults={"captions":["THE STORY","THE PROBLEM","THE TWIST","THE END"],"chat":["WAIT!","OH NO!","WHAT?!","WOW!"],"poses":["idle","run","recoil","cheer"],"expressions":["shocked","angry","shocked","grin"]}
values={}
for key,fallback in defaults.items():
    values[key]=list(story.get(key,fallback))[:4]
    while len(values[key])<4: values[key].append(fallback[len(values[key])])
title=story["title"] if len(parts)==1 else f"{story['title']} (Part {part+1})"
hook=story["hook"] if part==0 else f"PART {part+1}: {story['title'].upper()}"
with SPEC_PATH.open(encoding="utf-8") as f: spec=json.load(f)
shots=spec.get("shots",[])
if len(shots)<4: raise SystemExit("Base scene needs at least four shots")
route=list(story.get("sceneRoute",[]))
if len(route)<4 or len(set(route[:4]))!=4: raise SystemExit("Story needs four different scene backdrops: "+story["id"])
route=route[:4]
if part:
    shift=part%4; route=route[shift:]+route[:shift]
spec["slug"]=f"{story['id']}_part_{part+1}"
spec["titleEn"]=title; spec["titleZh"]=title; spec["backdrop"]=route[0]
spec["hookText"]=hook; spec["narrationEn"]=narration; spec["captions"]="en"
spec.pop("stageTargets",None)
spec["environmentEn"]="Roblox story journey: "+" -> ".join(x.replace("_"," ") for x in route)
cameras=["close_up","medium","wide_two_shot","medium"]
roles=["Hook","Build-up","Unexpected twist","Payoff"]
for i,shot in enumerate(shots[:4]):
    beat=beats[i]; backdrop=route[i]
    shot["role"]=roles[i]; shot["backdrop"]=backdrop
    shot["environmentEn"]=f"Distinct Roblox-style {backdrop.replace('_',' ')} location."
    shot["beatIntent"]=beat; shot["audienceRead"]=beat; shot["actionEn"]=beat
    shot["cameraEn"]=f"{cameras[i]} framing in a visibly different {backdrop.replace('_',' ')} location"
    shot["faceEn"]="Mo reacts with expressive Roblox face animation while Noob stays playfully deadpan."
    shot["chatEn"]=values["chat"][i]; shot["caption"]=values["captions"][i]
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
weights=[max(0.1,float(x.get("durationSec",1))) for x in shots]
total=sum(weights); durations=[round(target*x/total,3) for x in weights]
durations[-1]=round(target-sum(durations[:-1]),3)
for shot,duration in zip(shots,durations): shot["durationSec"]=duration
spec["durationSeconds"]=target
SPEC_PATH.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
if part+1<len(parts):
    newstate={"version":1,"next_story_index":idx,"active_story_id":story["id"],"next_part_index":part+1,"total_parts":len(parts)}
else:
    newstate={"version":1,"next_story_index":(idx+1)%len(stories),"active_story_id":None,"next_part_index":0,"total_parts":0}
STATE_PATH.write_text(json.dumps(newstate,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print(f"Story: {story['id']} — {title}")
print(f"Part: {part+1}/{len(parts)}; words: {words}; estimated narration: {speech:.1f}s; target: {target}s")
print("Scene route: "+" -> ".join(route))
