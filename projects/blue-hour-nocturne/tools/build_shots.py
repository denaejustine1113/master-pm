import json
D0, BAR = 0.209, 1.9505
END = 176.249
def t(b): return 0.0 if b == 0 else (END if b == "end" else round(D0 + BAR*b, 3))
W = [w for w in json.load(open("word_windows.json")) if w["kind"] == "word"]
def rain(s):
    return ("drizzle" if s<17.25 else "light" if s<49 else "steady" if s<80 else "heavy" if s<111.1 else "downpour" if s<150.4 else "none")
def hood(s,e):
    if e<=78.3: return "up"
    if s>=78.2 and e<=80.2: return "pulling down"
    if s<111.3: return "down"
    if s<150.3: return "up"
    if s>=166: return "pushed back"
    return "up"
# (bar_start, bar_end, coverage, location, lane, description)
S = [
 (0,2,"broll","street","C","Rain hitting black asphalt, ripples pulsing on the kick. Drizzle."),
 (2,4,"broll","street","C","Empty wet street at blue hour, slow push-in, out-of-focus neon."),
 (4,6,"broll","diner strip","C","Neon sign flickering on the beat, unreadable."),
 (6,8,"broll","bus stop","C","Empty bus stop shelter in the drizzle, puddle in the foreground."),
 (8,12,"lipsync","diner strip","B","Opens on her boots stepping through a puddle, tilts up to her face as the singing starts. Hood up, walking."),
 (12,14,"lipsync","diner strip","A","Walking medium shot past the storefronts, neon sliding across her."),
 (14,17,"lipsync","diner strip","B","Medium shot, waist up, on the wet sidewalk in front of the neon storefronts (keyframe approved look). Covers \"gone in the blue glow\"; \"glow\" is held."),
 (17,21,"lipsync","street","A","Wide street crossing. The echo trail appears behind her for the first time."),
 (21,23,"lipsync","street","A","Medium walking shot, the echo trail now doubled."),
 (23,25,"lipsync","street","B","Close-up for the last \"till the crew go\" of card 4, echoes behind her."),
 (25,27,"broll","bus stop","C","Same bus stop as the intro, now with echo-trailed rain (the city replaying)."),
 (27,29,"broll","diner strip","C","The neon sign repeats its exact flicker pattern from the intro."),
 (29,31,"her_still","street","A","Her walking toward camera, hood up, face visible, lips still, the echo trail behind her."),
 (31,32,"broll","street","C","Puddle insert, ripple on the kick."),
 (32,33,"lipsync","street","B","The single sharp close-up: \"till the crew go\" (card 5). Only face in this stretch."),
 (33,35,"broll","street","C","Neon reflections shivering in a puddle, energy lifts."),
 (35,37,"her_still","bus stop","B","Close-up of her under the bus stop light, rain on her face, neon flickering across it on the beat, lips still."),
 (37,39,"broll","bus stop","C","Bus stop sign flickering on the beat."),
 (39,40,"her_still","diner strip","A","Her face reflected in the storefront glass, rain running down it, lips still."),
 (40,41,"faceless","street","A","Her hands pulling the hood down (face out of frame)."),
 (41,45,"lipsync","car backseat","B","Backseat of a moving car, hood down, rain streaming down the window, neon sliding past."),
 (45,47,"lipsync","rooftop","B","Rooftop under the moon (\"moon in the sky view\" is in this card)."),
 (47,49,"lipsync","car backseat","B","Back in the car, medium shot. The street outside the window bends: the first visible stretch on \"elastic\"."),
 (49,51,"broll","rooftop","C","Datamosh melt into the rooftop (the only datamosh in the video). Vents, neon through rain, street below starting to stretch."),
 (51,53,"lipsync","rooftop","B","Starts on the stretched skyline, pans onto her in a medium shot as \"elastic\" begins (mouth closed until the words)."),
 (53,55,"her_still","rooftop","A","Her at the rooftop edge in profile, hood down, lips still, the street below stretching."),
 (55,57,"lipsync","rooftop","B","Same medium framing and pan as shot 25 so it rhymes, stronger stretch behind her."),
 (57,59,"broll","alley","NF","Downpour begins. Street folding in on itself, stem-reactive."),
 (59,61,"faceless","alley","A","Boots splashing through puddles with heavy echo trails."),
 (61,63,"broll","alley","C","Reflections stretching across wet brick."),
 (63,65,"her_still","alley","B","Close-up of her in the downpour, hood up, water streaming off the fur trim, offset echo copies of her face, lips still."),
 (65,67,"broll","street","NF","Neon smearing and elastic, cyan/magenta oscillating, stem-reactive."),
 (67,69,"faceless","alley","A","Her hands at her sides, rain pouring off the jacket sleeves."),
 (69,71,"broll","alley","C","Gutter overflowing, water rushing in time-stretched slow motion."),
 (71,73,"her_still","street","A","Medium shot of her walking face-on through the downpour while the whole street bends around her, lips still."),
 (73,74,"broll","street","NF","1-bar cut: neon flash on the beat."),
 (74,75,"her_still","alley","B","1-bar cut: close-up of her face with echo copies fanning out from it, lips still."),
 (75,76,"broll","street","NF","1-bar cut: the street folding at its peak."),
 (76,77,"faceless","alley","A","1-bar cut: boots landing in a puddle, ripples freeze."),
 (77,81,"faceless","street","A","Rain stops. She walks away down the wet street from behind, ghost copies still trailing. Drips in the first bar only."),
 (81,85,"faceless","street","A","On the beat, one at a time, the echoes stop following and fade as neon signs switch off."),
 (85,"end","faceless","street","A","Only she remains. She pushes the hood back and keeps walking. Final frame: the still puddle in the foreground with her reflection walking away as the last neon clicks off."),
]
shots=[]
for i,(b0,b1,cov,loc,lane,desc) in enumerate(S,1):
    s,e=t(b0),t(b1)
    sh={"id":f"S{i:02d}","bars":[b0,b1],"start_s":s,"end_s":e,"dur_s":round(e-s,3),"coverage":cov,
        "location":loc,"lane":lane,"engine":{"A":"seedance","B":"seedance","C":"kling","NF":"neural_frames"}[lane],
        "rain":rain(s),"hood":hood(s,e) if cov!="broll" else None,"description":desc}
    d=desc.lower()
    sh["framing"]=("close-up" if "close-up" in d and "medium" not in d else "wide" if d.startswith("wide") or " wide " in d else "medium") if cov!="broll" else None
    if cov=="lipsync":
        ov=[w for w in W if w["start_s"]<e and w["end_s"]>s]
        sh["mouth_active"]=[[round(max(s,w["start_s"]),3),round(min(e,w["end_s"]),3)] for w in ov]
        sh["mouth_closed_lead_s"]=round(max(0,sh["mouth_active"][0][0]-s),3)
    shots.append(sh)
# checks
prev=0.0
for sh in shots: assert abs(sh["start_s"]-prev)<1e-6,(sh["id"]); prev=sh["end_s"]
for w in W:
    cov=sum(max(0,min(sh["end_s"],w["end_s"])-max(sh["start_s"],w["start_s"])) for sh in shots if sh["coverage"]=="lipsync")
    print(f'word {w["start_s"]:7.2f}-{w["end_s"]:7.2f} covered by lipsync {cov/(w["end_s"]-w["start_s"])*100:5.1f}%')
for sh in shots:
    if sh["coverage"]=="lipsync": print(sh["id"],sh["start_s"],sh["end_s"],"lead",sh["mouth_closed_lead_s"])
import sys; sys.path.insert(0,"/home/user/master-pm")
from master_pm.lipsync import closeup_conflicts
words=json.load(open("guide_word_times.json"))
print("held-word close-up conflicts:",closeup_conflicts(shots,words))
json.dump({"song":"Blue Hour Nocturne","version":"0.1-draft","grid":{"first_downbeat_s":D0,"bar_s":BAR},
           "identity_sheet":"refs/scerena_identity_lock_silver.png","shots":shots},open("shot_list.draft.json","w"),indent=1)
from collections import Counter
print(len(shots),Counter(s["coverage"] for s in shots),Counter(s["engine"] for s in shots))
