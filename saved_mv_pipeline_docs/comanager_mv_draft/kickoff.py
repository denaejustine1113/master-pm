"""Multi-document ingestion & kickoff protocol (System Prompt §3).

Step 1 Inventory & Map  -> `classify()` every document into a role.
Step 2 Synthesize & Reconcile -> `synthesize()` goals, tools, hard constraints,
       contradictions, deprecated APIs, missing inputs, and Mode A vs Mode B.
Steps 3-4 (draft the Master Execution Plan, pause for co-authoring) live in plan.py.

The offline implementation is deterministic heuristics; an LLM brain can refine
the synthesis (brain.py) but never replaces the deterministic checks.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import zipfile
from pathlib import Path

from .audio import inspect_audio
from .models import Contradiction, DocRole, DocumentRecord, Finding, Mode, ProjectBible, Synthesis
from .routing import DEPRECATED_PATTERNS

AUDIO_EXT = {".wav", ".mp3", ".flac", ".aiff", ".aif", ".m4a", ".aac", ".ogg"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
TEXT_EXT = {".md", ".txt", ".json", ".csv", ".yaml", ".yml"}
LONG_DOC_WORDS = 1500

ROLE_KEYWORDS: dict[DocRole, list[str]] = {
    DocRole.TECHNICAL_SPECIFICATION: ["specification", "schema", "architecture", "endpoint", "json", "pipeline",
                                      "invariant", "module", "layer", "api"],
    DocRole.RESEARCH_REPORT: ["research", "benchmark", "study", "arxiv", "findings", "evaluation", "metrics",
                              "framework", "et al", "dataset"],
    DocRole.CREATIVE_BRIEF: ["treatment", "brief", "concept", "mood", "story", "motif", "visual world", "narrative",
                             "scene", "look and feel"],
    DocRole.TOOL_STACK: ["stack", "pricing", "subscription", "g2", "trustpilot", "mcp", "plan tier", "/mo",
                         "integration", "connector"],
    DocRole.BUDGET_CONSTRAINT: ["budget", "ceiling", "spend", "credits", "invoice", "cost cap", "per song",
                                "max spend", "$"],
    DocRole.ARTIST_PROFILE: ["artist profile", "persona", "bio", "signature look", "fan base", "genres",
                             "influences", "vocal timbre"],
    DocRole.AUDIO_LYRIC_ASSET: ["[verse", "[chorus", "verse 1", "chorus", "hook", "bridge", "outro", "lyrics"],
}

KNOWN_TOOLS = ["Seedance", "Kling", "Runway", "Gemini Omni", "Luma", "Neural Frames", "Higgsfield", "ComfyUI",
               "DaVinci Resolve", "Premiere", "htdemucs", "SongFormer", "allin1", "librosa", "madmom", "Whisper",
               "Storyboarder.ai", "LTX Studio", "Boords", "Shotstack", "n8n", "fal.ai", "Wireflow", "Notion",
               "Linear", "GitHub", "MiniMax", "OmniHuman", "Hedra", "HeyGen", "Soundverse", "Vidova", "CapCut",
               "LangGraph", "Mastra", "Qwen", "Claude", "GPT-6", "Gemini 4"]

CONTRADICTION_PATTERNS = {
    "Retry / attempt cap per shot": re.compile(
        r"(?:cap(?:ping)?|limit|stopping cap|max(?:imum)?)[^.]{0,40}?\b(\d+)(?:\s*[–-]\s*(\d+))?\s*(?:automatic\s+)?(?:retries|attempts)",
        re.I),
    "Identity score re-render threshold": re.compile(r"(?:CIDS|identity score|FaceSim)[^.]{0,60}?<\s*\$?\s*(0\.\d+)", re.I),
    "Project aspect ratio": re.compile(r"aspect ratio[^.]{0,30}?\b(16:9|21:9|9:16|4:5|1:1)\b", re.I),
    "Song tempo (BPM)": re.compile(r"\b(?:song|track|tempo)\b[^.]{0,30}?\b(\d{2,3}(?:\.\d+)?)\s*BPM", re.I),
}


def doc_id_for(path: Path) -> str:
    return "D" + hashlib.sha1(str(path).encode()).hexdigest()[:8]


def extract_text(path: Path, max_chars: int = 2_000_000) -> str:
    ext = path.suffix.lower()
    try:
        if ext in TEXT_EXT:
            return path.read_text(encoding="utf-8", errors="replace")[:max_chars]
        if ext == ".pdf":
            try:
                from pypdf import PdfReader  # optional dependency
                return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)[:max_chars]
            except ImportError:
                r = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=120)
                return r.stdout[:max_chars]
        if ext == ".docx":
            with zipfile.ZipFile(path) as z:
                xml = z.read("word/document.xml").decode("utf-8", errors="replace")
            return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))[:max_chars]
    except Exception as exc:  # unreadable documents are reported, never fatal
        return f"[unreadable: {exc}]"
    return ""


def classify(path: Path, text: str) -> tuple[DocRole, float, str]:
    ext = path.suffix.lower()
    name = path.name.lower()
    if ext in AUDIO_EXT:
        return DocRole.AUDIO_LYRIC_ASSET, 1.0, "audio file"
    if ext in IMAGE_EXT:
        return DocRole.VISUAL_REFERENCE, 0.9, "image file (turnaround, mood board or reference still)"
    if ext in VIDEO_EXT:
        return DocRole.VISUAL_REFERENCE, 0.8, "video file (reference music video or draft)"
    if ext == ".json" and re.search(r'"(cards|beats_s|downbeats_s|word_windows|timecode_start_s)"', text):
        return DocRole.TIMING_DATA, 0.9, "timing / shot-card JSON"
    low = (name + " " + text[:200_000]).lower()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    short_lines = sum(1 for ln in lines if len(ln.split()) <= 9)
    scores: dict[DocRole, float] = {}
    for role, kws in ROLE_KEYWORDS.items():
        scores[role] = sum(low.count(k) for k in kws) / max(1, len(kws))
    if lines and short_lines / len(lines) > 0.7 and len(lines) < 400:
        scores[DocRole.AUDIO_LYRIC_ASSET] += 5.0
    for role, kws in ROLE_KEYWORDS.items():         # filename hints weigh heavily
        if any(k.strip("[$/") in name for k in kws if len(k) > 3):
            scores[role] += 3.0
    best = max(scores, key=scores.get)
    total = sum(scores.values())
    if total == 0:
        return DocRole.OTHER, 0.0, "no role keywords found"
    top_kw = [k for k in ROLE_KEYWORDS[best] if k in low][:4]
    return best, round(scores[best] / total, 2), f"keywords: {', '.join(top_kw) or 'structure'}"


def inventory(paths: list[Path], existing: list[DocumentRecord] | None = None) -> list[DocumentRecord]:
    known = {d.path: d for d in (existing or [])}
    out = []
    for p in paths:
        p = Path(p)
        if str(p) in known:
            out.append(known[str(p)])
            continue
        text = extract_text(p)
        role, conf, why = classify(p, text)
        rec = DocumentRecord(doc_id=doc_id_for(p), name=p.name, path=str(p),
                             size_bytes=p.stat().st_size if p.exists() else 0, media_type=p.suffix.lower().lstrip("."),
                             role=role, role_confidence=conf, role_reason=why, word_count=len(text.split()))
        if p.suffix.lower() in AUDIO_EXT:
            rec.audio = inspect_audio(p)
        out.append(rec)
    return out


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", flat) if 20 <= len(s.strip()) <= 400]


def _add(bucket: dict[str, set[str]], text: str, doc_id: str) -> None:
    key = text[:300]
    bucket.setdefault(key, set()).add(doc_id)


def synthesize(docs: list[DocumentRecord], bible: ProjectBible | None = None) -> Synthesis:
    bible = bible or ProjectBible()
    goals: dict[str, set[str]] = {}
    constraints: dict[str, set[str]] = {}
    tools: dict[str, set[str]] = {}
    deprecated: dict[str, set[str]] = {}
    facts: dict[str, dict[str, set[str]]] = {t: {} for t in CONTRADICTION_PATTERNS}

    for d in docs:
        text = extract_text(Path(d.path)) if d.media_type not in {e.lstrip(".") for e in AUDIO_EXT | IMAGE_EXT | VIDEO_EXT} else ""
        for s in _sentences(text):
            low = s.lower()
            if re.search(r"\b(goal|objective|deliverable|we want|aim is|mission)\b", low):
                _add(goals, s, d.doc_id)
            if re.search(r"\b(never|must|always|do not|non-negotiable|required|mandatory)\b", low):
                _add(constraints, s, d.doc_id)
            for pat, eng in DEPRECATED_PATTERNS:
                if pat.search(s):
                    _add(deprecated, f"{eng}: {s}", d.doc_id)
        for t in KNOWN_TOOLS:
            if re.search(rf"\b{re.escape(t)}\b", text, re.I):
                tools.setdefault(t, set()).add(d.doc_id)
        for topic, pat in CONTRADICTION_PATTERNS.items():
            vals = set()
            for m in pat.finditer(text):
                vals.add("-".join(g for g in m.groups() if g))
            if vals:
                facts[topic][d.doc_id] = vals

    contradictions = []
    for topic, per_doc in facts.items():
        distinct = {v for vs in per_doc.values() for v in vs}
        if len(per_doc) >= 2 and len(distinct) > 1:
            contradictions.append(Contradiction(
                topic=topic, values={k: ", ".join(sorted(v)) for k, v in per_doc.items()},
                resolution_hint="Pick one value with the director; the Master System Specification wins ties."))

    # Mode A vs Mode B
    wavs = [d for d in docs if d.audio and d.audio.get("container") == "wav"]
    good_wavs = [d for d in wavs if d.audio.get("ok_for_timing")]
    mp3s = [d for d in docs if d.audio and d.audio.get("container") == "compressed"]
    has_lyrics = any(d.role == DocRole.AUDIO_LYRIC_ASSET and not d.audio for d in docs) or bool(bible.lyrics)
    if good_wavs:
        mode, why = Mode.AUDIO_ANCHORED, f"48 kHz WAV found: {good_wavs[0].name}"
    elif wavs:
        mode, why = Mode.UNDETERMINED, (f"WAV found but not 48 kHz ({wavs[0].audio.get('sample_rate')} Hz): re-export "
                                        "master.wav at 48 kHz to run Mode B.")
    elif has_lyrics:
        mode, why = Mode.LYRICS_ONLY, "Lyrics present, no mastered WAV: Mode A with PROVISIONAL_PRE_MASTER timing."
    else:
        mode, why = Mode.UNDETERMINED, "No lyrics and no mastered WAV found yet."

    missing = []
    roles = {d.role for d in docs}
    if mode != Mode.AUDIO_ANCHORED:
        missing.append("Mastered 48 kHz / 24-bit WAV (master.wav) aligned to Bar 1, Frame 0 (unlocks Mode B).")
    if mp3s:
        missing.append("MP3/compressed audio present (" + ", ".join(d.name for d in mp3s[:3]) + "): not usable for "
                       "timing or stems; supply WAV.")
    if not has_lyrics:
        missing.append("Ground-truth lyrics.")
    if DocRole.ARTIST_PROFILE not in roles and not bible.artist:
        missing.append("Artist profile (genre, persona, look).")
    if not bible.genres:
        missing.append("Musical genre(s) (drives provisional BPM in Mode A and casting cues).")
    if DocRole.VISUAL_REFERENCE not in roles and not bible.character_bank:
        missing.append("Character reference images for the turnaround sheet (Stage 3).")
    if mode == Mode.AUDIO_ANCHORED and not any(s.is_dry_lead for s in bible.audio.stems):
        missing.append("Isolated 100% dry lead vocal stem (no reverb, delay, doubles, harmonies) for lip sync.")
    if DocRole.BUDGET_CONSTRAINT not in roles and bible.budget.per_song_ceiling <= 0:
        missing.append("Per-song budget ceiling (paid renders stay blocked until it is set).")
    if not bible.aspect_ratio:
        missing.append("Target aspect ratio (16:9, 21:9 or 9:16).")

    long_docs = [d for d in docs if d.word_count >= LONG_DOC_WORDS]
    rank = lambda b: sorted(b.items(), key=lambda kv: -len(kv[1]))   # noqa: E731
    return Synthesis(
        mode=mode, mode_reason=why,
        goals=[Finding(text=t, sources=sorted(s)) for t, s in rank(goals)[:10]],
        preferred_tools=[Finding(text=t, sources=sorted(s)) for t, s in rank(tools)],
        hard_constraints=[Finding(text=t, sources=sorted(s)) for t, s in rank(constraints)[:15]],
        contradictions=contradictions,
        deprecated_apis=[Finding(text=t, sources=sorted(s)) for t, s in rank(deprecated)[:10]],
        missing_inputs=missing,
        ultracode_recommended=len(long_docs) >= 10,
    )
