"""Audio file inspection for invariant 4 (48 kHz WAV only, no MP3 timing).

Pure-stdlib RIFF/WAVE header parser: handles PCM, IEEE float and
WAVE_FORMAT_EXTENSIBLE, which `wave` from the standard library does not.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

REQUIRED_SAMPLE_RATE = 48_000
_FORMATS = {1: "PCM", 3: "IEEE_FLOAT", 0xFFFE: "EXTENSIBLE"}


def inspect_audio(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    info: dict[str, Any] = {"path": str(p), "ext": p.suffix.lower(), "container": "unknown", "ok_for_timing": False}
    if p.suffix.lower() in (".mp3", ".m4a", ".aac", ".ogg", ".opus"):
        info["container"] = "compressed"
        info["problem"] = (f"{p.suffix} is compressed: encoders prepend silent padding that shifts beat-sync. "
                           "Export an uncompressed 48 kHz WAV aligned to Bar 1, Frame 0.")
        return info
    if not p.exists():
        info["problem"] = "file not found"
        return info
    with open(p, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
            info["problem"] = "not a RIFF/WAVE file"
            return info
        info["container"] = "wav"
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            cid, size = hdr[:4], struct.unpack("<I", hdr[4:])[0]
            if cid == b"fmt ":
                fmt = f.read(size)
                tag, ch, sr, _br, _align, bits = struct.unpack("<HHIIHH", fmt[:16])
                info.update(format=_FORMATS.get(tag, str(tag)), channels=ch, sample_rate=sr, bit_depth=bits)
            elif cid == b"data":
                info["data_bytes"] = size
                f.seek(size + (size & 1), 1)
            else:
                f.seek(size + (size & 1), 1)
    sr = info.get("sample_rate")
    if sr and info.get("data_bytes") and info.get("channels") and info.get("bit_depth"):
        frame = info["channels"] * info["bit_depth"] // 8
        info["duration_s"] = round(info["data_bytes"] / frame / sr, 3) if frame else None
    if sr != REQUIRED_SAMPLE_RATE:
        info["problem"] = f"sample rate is {sr} Hz; the pipeline timeline requires {REQUIRED_SAMPLE_RATE} Hz WAV."
    else:
        info["ok_for_timing"] = True
    return info
