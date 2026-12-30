"""Document ingestion: store, extract, classify (pack roles), chunk and full-text index."""
from __future__ import annotations

import hashlib
import mimetypes
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import text as sql
from sqlmodel import Session, select

from ..db.tables import Chunk, Document, Project
from . import audit
from .errors import NotFound
from .packs import PackSpec
from .projects import project_dir

TEXT_EXT = {".md", ".txt", ".json", ".csv", ".yaml", ".yml", ".html", ".htm",
            ".markdown", ".mdx", ".rst", ".jsonl", ".tsv", ".xml", ".toml", ".ini", ".log", ".srt", ".vtt", ".css", ".sql",
            ".py", ".js", ".mjs", ".ts", ".jsx", ".tsx", ".sh", ".ps1", ".bat"}
CHUNK_CHARS, OVERLAP = 1200, 150


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name)[:120] or "file"


def wav_header(path: Path) -> dict[str, Any]:
    """Minimal RIFF/WAVE header read (PCM, float, extensible) - media metadata only."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
                return {}
            info: dict[str, Any] = {}
            while True:
                h = f.read(8)
                if len(h) < 8:
                    break
                cid, size = h[:4], struct.unpack("<I", h[4:])[0]
                if cid == b"fmt ":
                    tag, ch, sr, _br, _al, bits = struct.unpack("<HHIIHH", f.read(size)[:16])
                    info.update(format_tag=tag, channels=ch, sample_rate=sr, bit_depth=bits)
                    continue
                if cid == b"data":
                    info["data_bytes"] = size
                f.seek(size + (size & 1), 1)
            if info.get("sample_rate") and info.get("channels") and info.get("bit_depth") and info.get("data_bytes"):
                info["duration_s"] = round(info["data_bytes"] / (info["channels"] * info["bit_depth"] // 8)
                                           / info["sample_rate"], 3)
            return info
    except (OSError, struct.error):
        return {}


def extract_text(path: Path) -> tuple[str, str]:
    """Returns (text, status) where status is indexed | unsupported | failed:<reason>."""
    ext = path.suffix.lower()
    try:
        if ext in TEXT_EXT:
            t = path.read_text(encoding="utf-8", errors="replace")
            if ext in (".html", ".htm"):
                t = re.sub(r"<[^>]+>", " ", t)
            return t, "indexed"
        if ext == ".pdf":
            from pypdf import PdfReader
            return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages), "indexed"
        if ext == ".docx":
            with zipfile.ZipFile(path) as z:
                xml = z.read("word/document.xml").decode("utf-8", errors="replace")
            return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n")), "indexed"
    except Exception as exc:  # a bad file is reported on its record, never fatal
        return "", f"failed:{exc.__class__.__name__}: {exc}"[:300]
    return "", "unsupported"


def classify(spec: PackSpec, path: Path, text: str) -> tuple[str, float, str]:
    ext = path.suffix.lower()
    for r in spec.document_roles:
        if ext in r.extensions:
            return r.role, 0.95, f"file type {ext}"
    if not text.strip():
        return "Other", 0.0, "no extractable text"
    low = (path.name + " " + text[:300_000]).lower()
    scores = {}
    for r in spec.document_roles:
        if not r.keywords:
            continue
        sc = sum(low.count(k.lower()) for k in r.keywords) / len(r.keywords)
        if any(k.lower() in path.name.lower() for k in r.keywords if len(k) > 3):
            sc += 3.0
        scores[r.role] = sc
    total = sum(scores.values())
    if not scores or total == 0:
        return "Other", 0.0, "no role keywords found"
    best = max(scores, key=scores.get)
    hits = [k for k in next(r for r in spec.document_roles if r.role == best).keywords if k.lower() in low][:4]
    return best, round(scores[best] / total, 2), "keywords: " + ", ".join(hits)


def chunk_text(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > CHUNK_CHARS:                       # hard-wrap very long paragraphs
            head, p = p[:CHUNK_CHARS], p[CHUNK_CHARS - OVERLAP:]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 2 > CHUNK_CHARS and cur:
            chunks.append(cur)
            cur = cur[-OVERLAP:] + "\n\n" + p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return chunks


@dataclass
class Stored:
    """A file written to the project's docs folder, with everything read from it."""
    rel_path: str
    sha256: str
    mime: str
    ext: str
    size_bytes: int
    word_count: int
    status: str
    error: str
    meta: dict[str, Any]
    text: str

    def fields(self) -> dict[str, Any]:
        return {k: v for k, v in vars(self).items() if k != "text"}


def store(folder: Path, filename: str, data: bytes) -> Stored:
    digest, name = hashlib.sha256(data).hexdigest(), _safe_name(filename)
    rel = f"docs/{digest[:8]}_{name}"
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    txt, status = extract_text(path)
    txt = txt.replace("\x00", "")                         # Postgres can't store NUL characters in text
    ext = path.suffix.lower()
    return Stored(rel_path=rel, sha256=digest, mime=mimetypes.guess_type(name)[0] or "application/octet-stream", ext=ext,
                  size_bytes=len(data), word_count=len(txt.split()), status=status.split(":")[0],
                  error=status.split(":", 1)[1] if status.startswith("failed") else "",
                  meta={"wav": wav_header(path)} if ext == ".wav" else {}, text=txt)


def index(s: Session, doc: Document, text: str) -> None:
    for i, c in enumerate(chunk_text(text)):
        ch = Chunk(document_id=doc.id, project_id=doc.project_id, ordinal=i, text=c)
        s.add(ch)
        s.flush()
        if _dialect(s) == "sqlite":          # Postgres indexes chunk.tsv automatically (generated column)
            s.connection().execute(sql("INSERT INTO chunk_fts(text, chunk_id, project_id, document_id) "
                                       "VALUES (:t, :c, :p, :d)"), {"t": c, "c": ch.id, "p": doc.project_id, "d": doc.id})


def unindex(s: Session, doc_id: str) -> None:
    """Remove every trace of a document's text from search and from what the brain reads."""
    s.connection().execute(sql("DELETE FROM chunk WHERE document_id = :d"), {"d": doc_id})
    if _dialect(s) == "sqlite":
        s.connection().execute(sql("DELETE FROM chunk_fts WHERE document_id = :d"), {"d": doc_id})


def ingest(s: Session, home: Path, project: Project, spec: PackSpec, filename: str, data: bytes,
           actor: str = "director") -> tuple[Document, bool]:
    digest = hashlib.sha256(data).hexdigest()
    dup = s.exec(select(Document).where(Document.project_id == project.id, Document.sha256 == digest)).first()
    if dup:
        return dup, False
    f = store(project_dir(home, project.id), filename, data)
    role, conf, why = classify(spec, Path(f.rel_path), f.text)
    doc = Document(project_id=project.id, filename=filename, role=role, role_confidence=conf, role_reason=why, **f.fields())
    s.add(doc)
    s.flush()
    index(s, doc, f.text)
    audit.record(s, project.id, actor, "document.ingested",
                 {"document_id": doc.id, "filename": filename, "role": role, "status": doc.status})
    s.commit()
    return doc, True


def set_role(s: Session, project: Project, doc_id: str, role: str, actor: str = "director") -> Document:
    doc = s.get(Document, doc_id)
    if doc is None or doc.project_id != project.id:
        raise NotFound(f"No document {doc_id}.")
    old = doc.role
    doc.role, doc.role_confidence, doc.role_reason = role, 1.0, f"set by {actor}"
    s.add(doc)
    audit.record(s, project.id, actor, "document.role_changed", {"document_id": doc_id, "from": old, "to": role})
    s.commit()
    return doc


def document_text(s: Session, doc_id: str) -> str:
    """Re-joined chunk text (overlapping tails may repeat; consumers dedupe sentences)."""
    rows = s.exec(select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.ordinal)).all()
    return "\n\n".join(r.text for r in rows)


def search(s: Session, project_id: str, q: str, limit: int = 20) -> list[dict[str, Any]]:
    terms = re.findall(r"[A-Za-z0-9]+", q)
    if not terms:
        return []
    if _dialect(s) == "postgresql":
        # Same semantics as FTS5 here: every term must match (AND), English stemming, best first.
        rows = s.connection().execute(sql(
            "SELECT id AS chunk_id, document_id, "
            "ts_headline('english', text, q, 'StartSel=[, StopSel=], MaxWords=18, MinWords=6, "
            "MaxFragments=2, FragmentDelimiter=\" ... \"') AS snip, ts_rank_cd(tsv, q) AS score "
            "FROM chunk, plainto_tsquery('english', :m) AS q "
            "WHERE project_id = :p AND tsv @@ q ORDER BY score DESC, id LIMIT :n"),
            {"m": " ".join(terms), "p": project_id, "n": limit}).all()
        scores = [round(float(r.score), 4) for r in rows]
    else:
        match = " ".join(f'"{t}"' for t in terms)
        rows = s.connection().execute(sql(
            "SELECT chunk_id, document_id, snippet(chunk_fts, 0, '[', ']', ' ... ', 18) AS snip, bm25(chunk_fts) AS score "
            "FROM chunk_fts WHERE chunk_fts MATCH :m AND project_id = :p ORDER BY score LIMIT :n"),
            {"m": match, "p": project_id, "n": limit}).all()
        scores = [round(-r.score, 4) for r in rows]
    names = {d.id: d.filename for d in s.exec(select(Document).where(Document.project_id == project_id))}
    return [{"chunk_id": r.chunk_id, "document_id": r.document_id, "filename": names.get(r.document_id, ""),
             "snippet": r.snip, "score": sc} for r, sc in zip(rows, scores)]


def _dialect(s: Session) -> str:
    return s.get_bind().dialect.name



# ------------------------------------------------------------------ retrieval for the brain
STOPWORDS = set("""a an and are as at be but by can do does for from has have how i if in into is it its me my no not
of on or our should so than that the their them then there these they this to was we were what when where which who
why will with would you your next now about please tell show give get let us also any all just more most""".split())


def retrieve(s: Session, project_id: str, query: str, k: int, max_chars: int,
             per_excerpt: int = 1500) -> dict[str, Any]:
    """The most relevant chunks for `query` (any term may match, best first), capped at `max_chars` in total.
    Returns what would be sent, so the caller can show it."""
    terms = []
    for w in re.findall(r"[A-Za-z0-9]+", query.lower()):
        if len(w) >= 3 and w not in STOPWORDS and w not in terms:
            terms.append(w)
    terms = terms[:12]
    out: dict[str, Any] = {"terms": terms, "excerpts": [], "chars": 0, "cap": max_chars, "k": k}
    if not terms or k <= 0 or max_chars <= 0:
        return out
    if _dialect(s) == "postgresql":
        rows = s.connection().execute(sql(
            "SELECT id AS chunk_id, document_id, text FROM chunk, to_tsquery('english', :q) AS q "
            "WHERE project_id = :p AND tsv @@ q ORDER BY ts_rank_cd(tsv, q) DESC, id LIMIT :n"),
            {"q": " | ".join(terms), "p": project_id, "n": k}).all()
    else:
        rows = s.connection().execute(sql(
            "SELECT f.chunk_id AS chunk_id, f.document_id AS document_id, c.text AS text FROM chunk_fts f "
            "JOIN chunk c ON c.id = f.chunk_id WHERE chunk_fts MATCH :m AND f.project_id = :p "
            "ORDER BY bm25(chunk_fts) LIMIT :n"),
            {"m": " OR ".join(f'"{x}"' for x in terms), "p": project_id, "n": k}).all()
    names = {d.id: d.filename for d in s.exec(select(Document).where(Document.project_id == project_id))}
    for r in rows:
        room = max_chars - out["chars"]
        if room < 200:                                    # not worth a fragment
            break
        text = r.text.strip()[:min(per_excerpt, room)]
        out["excerpts"].append({"document_id": r.document_id, "filename": names.get(r.document_id, ""),
                                "chunk_id": r.chunk_id, "chars": len(text), "text": text})
        out["chars"] += len(text)
    return out
