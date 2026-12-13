import json, re, numpy as np, soundfile as sf, librosa
from kokoro_onnx import Kokoro
P="/home/user/master-pm/projects/blue-hour-nocturne/"
SR=24000; HOP=240
voc,_=librosa.load(P+"stems/vocals_suno_v2.wav",sr=SR,mono=True)
k=Kokoro("kokoro-v1.0.onnx","voices-v1.0.bin")
cache={}
def say(wd):
    if wd not in cache:
        a,sr=k.create(wd,voice="af_heart",speed=1.0,lang="en-us"); a=np.asarray(a,np.float32)
        if sr!=SR: a=librosa.resample(a,orig_sr=sr,target_sr=SR)
        cache[wd]=librosa.effects.trim(a,top_db=30)[0]
    return cache[wd]
def feat(x):
    m=librosa.feature.mfcc(y=x,sr=SR,n_mfcc=20,hop_length=HOP,n_fft=1024)[1:]
    m=(m-m.mean(1,keepdims=True))/(m.std(1,keepdims=True)+1e-6)
    r=np.log(librosa.feature.rms(y=x,hop_length=HOP)[0]+1e-4); r=(r-r.mean())/(r.std()+1e-6)
    n=min(m.shape[1],len(r)); return np.vstack([m[:,:n],3*r[None,:n]])
cards=[w for w in json.load(open(P+"word_windows.json")) if w["kind"]=="word"]
guide=np.zeros(len(voc),np.float32); words_out=[]
GAP=int(0.06*SR)
for w in cards:
    text=re.sub(r"\b(ooh|uh)\b","",w["text"].replace("/"," "),flags=re.I)
    words=[x for x in re.findall(r"[A-Za-z’']+",text)]
    segs=[say(x) for x in words]
    cat=[];bounds=[];pos=0
    for s in segs:
        bounds.append((pos,pos+len(s))); cat.append(s); cat.append(np.zeros(GAP,np.float32)); pos+=len(s)+GAP
    cat=np.concatenate(cat)
    a,b=int(w["start_s"]*SR),int(w["end_s"]*SR)
    _,wp=librosa.sequence.dtw(X=feat(voc[a:b]),Y=feat(cat),metric="cosine")
    wp=wp[::-1]
    def tts2voc(sample):  # first vocal frame aligned to this tts frame
        f=sample//HOP; idx=np.searchsorted(wp[:,1],f); idx=min(idx,len(wp)-1); return a+wp[idx,0]*HOP
    for wd,(s0,e0),seg in zip(words,bounds,segs):
        vs,ve=tts2voc(s0),tts2voc(e0)
        L=max(int(0.08*SR),ve-vs)
        rate=len(seg)/L; rate=min(max(rate,0.5),2.5)
        st=librosa.effects.time_stretch(seg,rate=rate)[:L]
        guide[vs:vs+len(st)]+=st
        words_out.append({"word":wd,"start_s":round(vs/SR,3),"end_s":round((vs+len(st))/SR,3),"card_start":w["start_s"]})
guide/=np.abs(guide).max()/0.9
sf.write("guide_vocal_master_timeline.wav",guide,SR,subtype="PCM_16")
json.dump(words_out,open("guide_word_times.json","w"),indent=0)
for x in words_out:
    if 25<x["start_s"]<34: print(x["word"],x["start_s"],x["end_s"])
