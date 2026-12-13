import json, re, numpy as np, soundfile as sf, librosa
from kokoro_onnx import Kokoro
P="/home/user/master-pm/projects/blue-hour-nocturne/"
SR=24000
voc,_=librosa.load(P+"stems/vocals_suno_v2.wav",sr=SR,mono=True)
dtw=json.load(open("guide_word_times.json"))
env=librosa.onset.onset_strength(y=voc,sr=SR,hop_length=256,aggregate=np.median,fmax=4000)
on_f=librosa.onset.onset_detect(onset_envelope=env,sr=SR,hop_length=256,delta=0.06,wait=3)
on_t=librosa.frames_to_time(on_f,sr=SR,hop_length=256); on_s=env[on_f]/env[on_f].max()
def syl(w):
    w=w.lower().replace("’","'"); n=len(re.findall(r"[aeiouy]+",w))
    if w.endswith("e") and not w.endswith(("le","ee")) and n>1: n-=1
    return max(1,n)
k=Kokoro("kokoro-v1.0.onnx","voices-v1.0.bin"); cache={}
def say(wd):
    if wd not in cache:
        a,sr=k.create(wd,voice="af_heart",speed=1.0,lang="en-us"); a=np.asarray(a,np.float32)
        if sr!=SR: a=librosa.resample(a,orig_sr=sr,target_sr=SR)
        cache[wd]=librosa.effects.trim(a,top_db=30)[0]
    return cache[wd]
cards=[w for w in json.load(open(P+"word_windows.json")) if w["kind"]=="word"]
guide=np.zeros(len(voc),np.float32); final=[]
for c in cards:
    ws=[d for d in dtw if d["card_start"]==c["start_s"]]
    S=[]  # syllables: (word_idx, expected_time)
    for i,d in enumerate(ws):
        n=syl(d["word"]); 
        for j in range(n): S.append((i,d["start_s"]+(d["end_s"]-d["start_s"])*j/n))
    m=(on_t>=c["start_s"]-0.05)&(on_t<c["end_s"]-0.05); O=on_t[m]; Os=on_s[m]
    n,mo=len(S),len(O); INF=1e9
    D=np.full((n+1,mo+1),INF); D[0,:]=np.arange(mo+1)*0.0; D[:,0]=np.arange(n+1)*1.5; B={}
    for i in range(1,n+1):
        for j in range(1,mo+1):
            opts=[(D[i-1,j-1]+min(abs(S[i-1][1]-O[j-1])/0.8,1.0),"m"),(D[i-1,j]+1.5,"s"),(D[i,j-1]+0.4*Os[j-1],"o")]
            D[i,j],B[i,j]=min(opts)
    i,j=n,int(np.argmin(D[n,:])) if mo else 0; match={}
    if mo==n: match={q:O[q] for q in range(n)}; i=0   # equal counts: map in order
    while i>0 and j>0:
        b=B[i,j]
        if b=="m": match[i-1]=O[j-1]; i-=1; j-=1
        elif b=="s": i-=1
        else: j-=1
    starts=[]
    for wi,d in enumerate(ws):
        first=next(si for si,(x,_) in enumerate(S) if x==wi)
        starts.append(match.get(first,d["start_s"]))
    starts=np.array(starts,float); snapped=np.array([match.get(next(si for si,(x,_) in enumerate(S) if x==wi)) is not None for wi in range(len(ws))])
    idx=np.where(snapped)[0]
    if len(idx)>=2:
        for wi in np.where(~snapped)[0]:
            lo=idx[idx<wi]; hi=idx[idx>wi]
            if len(lo) and len(hi):
                l,h=lo[-1],hi[0]; starts[wi]=starts[l]+(starts[h]-starts[l])*(wi-l)/(h-l)
    q=0.4876/4; g0=0.209
    starts=np.where(snapped,starts,g0+np.round((starts-g0)/q)*q)
    starts=np.maximum.accumulate(starts)
    starts=np.maximum(starts,c["start_s"])
    for wi,d in enumerate(ws):
        s=starts[wi]; e=(starts[wi+1]-0.03) if wi+1<len(ws) else c["end_s"]
        seg=say(d["word"]); L=int(max(0.1,e-s)*SR); natural=len(seg)
        # speak at natural pace (bounded stretch); hold silence if slot is longer
        # director: draw words out to fill their sung length (held notes stay held)
        rate=min(max(natural/L,0.2),2.5); st=librosa.effects.time_stretch(seg,rate=rate)[:L]
        if len(st)>=int(0.05*SR): st[-int(0.05*SR):]*=np.linspace(1,0,int(0.05*SR))
        a=int(s*SR); guide[a:a+len(st)]+=st
        final.append({"word":d["word"],"start_s":round(float(s),3),"end_s":round(float(s)+len(st)/SR,3),"held":bool(len(st)/SR>=0.95),"snapped":wi in [x for x,_ in S if False] or bool(match.get(next(si for si,(x,_) in enumerate(S) if x==wi)) is not None)})
    print(f'{c["start_s"]}: {len(S)} syllables, {mo} onsets, {sum(1 for f in final[-len(ws):] if f["snapped"])}/{len(ws)} words snapped')
guide/=np.abs(guide).max()/0.9
sf.write("guide_vocal_master_timeline.wav",guide,SR,subtype="PCM_16")
json.dump(final,open("guide_word_times_snapped.json","w"),indent=0)
for f in final:
    if 25<f["start_s"]<34: print(f["word"],f["start_s"],f["end_s"],"snapped" if f["snapped"] else "dtw")
