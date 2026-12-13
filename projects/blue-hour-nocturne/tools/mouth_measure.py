import sys, json, numpy as np, cv2, mediapipe as mp, soundfile as sf
from mediapipe.tasks import python as mpt
from mediapipe.tasks.python import vision
video, model = sys.argv[1], sys.argv[2]
lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
    base_options=mpt.BaseOptions(model_asset_path=model), running_mode=vision.RunningMode.VIDEO, num_faces=1))
cap = cv2.VideoCapture(video); fps = cap.get(cv2.CAP_PROP_FPS); out = []; i = 0
while True:
    ok, f = cap.read()
    if not ok: break
    r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(f, cv2.COLOR_BGR2RGB)), int(i*1000/fps))
    if r.face_landmarks:
        p = r.face_landmarks[0]
        gap = abs(p[14].y - p[13].y); h = abs(p[152].y - p[10].y)
        out.append(gap / h)
    else: out.append(None)
    i += 1
json.dump({"fps": fps, "mouth_open": out}, open(video + ".mouth.json", "w"))
print("frames", len(out), "faces", sum(v is not None for v in out))
