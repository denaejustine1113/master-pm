"""Import a whole project from another AI or tool: a zip, a folder, loose files or an account export.

    upload (staged) -> read (what is in it, grouped into projects) -> the director picks -> items become documents

* Staged under <data>/imports/<id>/ and removed after the import, or after a day. Nothing leaves the server and no AI
  is used, so it is free.
* Understood by shape: Claude account exports (projects, instructions, knowledge, memory, chats), ChatGPT exports (chats,
  grouped by project) and Gemini Takeout chats. Anything else is taken as plain files, so any source works.
* Zip members are read into numbered files, never extracted to the paths they name. Unpacked size and count are capped.
* Keys and password files, version-control folders and installed packages are left out and reported.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import time
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator

from sqlmodel import Session

from ..db.tables import Project
from .asset_files import TooLarge, check_size
from .errors import Invalid, NotFound
from .ingestion import ingest
from .packs import PackSpec

ID_RX = re.compile(r"^imp_[0-9a-f]{12}$")
KEEP_SECONDS = 24 * 3600
MAX_FILES, MAX_BYTES, ZIP_DEPTH = 5_000, 2 * 1024 ** 3, 2
MAX_ITEMS_PER_CALL = 50
SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".venv", "venv", "__macosx", ".idea"}
JUNK = {".ds_store", "thumbs.db", "desktop.ini"}
SECRET_RX = re.compile(r"^(\.env(\..+)?|id_(rsa|dsa|ecdsa|ed25519)|\.?credentials(\.json)?|\.netrc|\.npmrc|\.pypirc|"
                       r".+\.(pem|key|p12|pfx|keystore|jks|kdbx))$", re.I)
SECRET_OK = re.compile(r"\.(example|sample|template)$", re.I)
ACCOUNT_FILES = {"users.json", "user.json", "login_history.json", "user_settings.json", "message_feedback.json",
                 "shared_conversations.json", "export_manifest.json"}


# ------------------------------------------------------------------ staging
def _root(home: Path) -> Path:
    return home / "imports"


def _dir(home: Path, import_id: str) -> Path:
    d = _root(home) / import_id
    if not ID_RX.match(import_id) or not d.is_dir():
        raise NotFound("That import is no longer here. Upload the files again.")
    return d


def start(home: Path) -> str:
    """A new empty import. Uploads abandoned for more than a day are removed here."""
    root = _root(home)
    root.mkdir(parents=True, exist_ok=True)
    for old in root.iterdir():
        if ID_RX.match(old.name) and time.time() - old.stat().st_mtime > KEEP_SECONDS:
            shutil.rmtree(old, ignore_errors=True)
    iid = f"imp_{uuid.uuid4().hex[:12]}"
    (root / iid / "raw").mkdir(parents=True)
    return iid


def add_file(home: Path, import_id: str, path: str, data: bytes) -> None:
    """Keep one uploaded file with the path it had in its folder (recorded beside it, never used as a real path)."""
    d = _dir(home, import_id) / "raw"
    check_size(len(data), MAX_BYTES, d)
    key = uuid.uuid4().hex
    (d / f"{key}.bin").write_bytes(data)
    (d / f"{key}.json").write_text(json.dumps({"path": path, "at": time.time_ns()}), encoding="utf-8")


def discard(home: Path, import_id: str) -> None:
    shutil.rmtree(_dir(home, import_id), ignore_errors=True)


# ------------------------------------------------------------------ walking uploads
def _clean(path: str) -> str:
    parts = [p for p in re.split(r"[\\/]+", path.replace("\x00", "")) if p not in ("", ".", "..")]
    return "/".join(parts)


class _Reader:
    """Every file in the upload, zips opened, as (root, path, data). `root` is the folder or zip it came from."""

    def __init__(self) -> None:
        self.files = self.bytes = 0
        self.skipped: list[dict[str, str]] = []
        self.folders: Counter[str] = Counter()

    def skip(self, path: str, reason: str) -> None:
        self.skipped.append({"path": path, "reason": reason})

    def left_out(self, path: str) -> bool:
        parts = path.split("/")
        for p in parts[:-1]:
            if p.lower() in SKIP_DIRS:
                self.folders[p] += 1
                return True
        name = parts[-1]
        if name.lower() in JUNK or name.startswith("._"):
            return True
        if SECRET_RX.match(name) and not SECRET_OK.search(name):
            self.skip(path, "may hold keys or passwords")
            return True
        return False

    def one(self, root: str, path: str, read: Callable[[], bytes], depth: int = 0) -> Iterator[tuple[str, str, bytes]]:
        path = _clean(path)
        if not path or self.left_out(path):
            return
        self.files += 1
        if self.files > MAX_FILES:
            raise Invalid(f"That is more than {MAX_FILES:,} files. Import a smaller folder.")
        try:
            data = read()
        except (RuntimeError, zipfile.BadZipFile, NotImplementedError, EOFError, OSError, ValueError) as exc:
            self.skip(path, "password-protected" if "password" in str(exc) else "could not be read")
            return
        self.bytes += len(data)
        if self.bytes > MAX_BYTES:
            raise TooLarge(f"The upload unpacks to more than {MAX_BYTES // 1024 ** 3} GB. Import a smaller part.")
        if not data:
            self.skip(path, "empty")
        elif path.lower().endswith(".zip"):
            yield from self.zip(root, path, data, depth)
        else:
            yield root, path, data

    def zip(self, root: str, path: str, data: bytes, depth: int) -> Iterator[tuple[str, str, bytes]]:
        if depth >= ZIP_DEPTH:
            return self.skip(path, "a zip inside a zip inside a zip")
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return self.skip(path, "a damaged zip")
        members = [(i, _clean(i.filename)) for i in z.infolist() if not i.is_dir()]
        tops = {n.split("/")[0] for _, n in members if n and n.split("/")[0].lower() != "__macosx"}
        single = len(tops) == 1 and all("/" in n for _, n in members)
        stem = PurePosixPath(path).stem
        for info, name in members:
            def read(info=info) -> bytes:
                with z.open(info) as f:                  # the size a zip declares isn't trusted: read up to the cap
                    return f.read(MAX_BYTES - self.bytes + 1)
            if root:                                     # a zip inside a folder keeps its place there
                yield from self.one(root, f"{path[:-4]}/{name}", read, depth + 1)
            elif single:
                top, _, rest = name.partition("/")
                yield from self.one(top, rest, read, depth + 1)
            else:
                yield from self.one(stem, name, read, depth + 1)

    def walk(self, raw: Path) -> Iterator[tuple[str, str, bytes]]:
        metas = [(json.loads(m.read_text(encoding="utf-8")), m.with_suffix(".bin")) for m in raw.glob("*.json")]
        for meta, blob in sorted(metas, key=lambda x: x[0]["at"]):
            path = _clean(meta["path"]) or "file"
            top, sep, rest = path.partition("/")
            yield from self.one(top if sep else "", rest if sep else path, blob.read_bytes)


# ------------------------------------------------------------------ chats as readable text
def _day(v: Any) -> str:
    if isinstance(v, (int, float)) and v > 0:
        try:
            return datetime.fromtimestamp(v, timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return ""
    return v[:10] if isinstance(v, str) and re.match(r"\d{4}-\d\d-\d\d", v) else ""


def _list(v: Any) -> list[dict]:
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _str(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _claude_message(m: dict) -> str:
    out = []
    for b in _list(m.get("content")):
        if b.get("type") == "text":
            out.append(_str(b.get("text")))
        elif b.get("type") == "tool_use" and isinstance(b.get("input"), dict):      # files and artifacts it wrote
            i = b["input"]
            body = next((i[k] for k in ("content", "file_text", "new_str") if _str(i.get(k)).strip()), "")
            if body:
                out.append(f"[File written in this chat: {i.get('title') or i.get('path') or 'untitled'}]\n{body}")
    if not any(x.strip() for x in out):
        out = [_str(m.get("text"))]
    for a in _list(m.get("attachments")):
        if _str(a.get("extracted_content")).strip():
            out.append(f"[Attached: {a.get('file_name') or 'file'}]\n{a['extracted_content']}")
    names = [_str(f.get("file_name")) for f in _list(m.get("files")) if f.get("file_name")]
    if names:
        out.append(f"[Attached, not included in the export: {', '.join(names)}]")
    return "\n\n".join(x.strip() for x in out if x.strip())


def _claude_chat(c: dict) -> list[tuple[str, str]]:
    return [("You" if m.get("sender") == "human" else "Claude", _claude_message(m)) for m in _list(c["chat_messages"])]


def _chatgpt_chat(c: dict) -> list[tuple[str, str]]:
    """The branch the chat ended on, from its last message back to the first."""
    nodes, key, path, seen = c["mapping"], c.get("current_node"), [], set()
    if key not in nodes:
        key = next((k for k in reversed(list(nodes)) if not (nodes[k] or {}).get("children")), None)
    while key in nodes and key not in seen:
        seen.add(key)
        path.append(nodes[key] or {})
        key = path[-1].get("parent")
    out = []
    for n in reversed(path):
        m = n.get("message") or {}
        role, content = (m.get("author") or {}).get("role"), m.get("content") or {}
        if content.get("content_type") == "user_editable_context":
            text = "\n\n".join(_str(content.get(k)) for k in ("user_profile", "user_instructions"))
            out.append(("Custom instructions", text))
        elif role in ("user", "assistant") and not (m.get("metadata") or {}).get("is_visually_hidden_from_conversation"):
            if content.get("content_type") in ("text", "multimodal_text", "code"):
                parts = [p if isinstance(p, str) else _str(p.get("text")) or "[Image or file]"
                         for p in content.get("parts") or [] if isinstance(p, (str, dict))]
                out.append(("You" if role == "user" else "ChatGPT", "\n\n".join(parts) or _str(content.get("text"))))
    return out


def _gemini_chat(c: dict) -> list[tuple[str, str]]:
    return [("You" if m.get("role") == "user" else "Gemini",
             "\n\n".join(p if isinstance(p, str) else _str(p.get("text")) for p in m.get("parts") or []
                         if isinstance(p, (str, dict)))) for m in _list(c.get("messages"))]


def _chat_md(title: str, day: str, app: str, turns: list[tuple[str, str]]) -> str:
    body = "\n\n".join(f"## {who}\n\n{text.strip()}" for who, text in turns if text.strip())
    return f"# {title}\n\n{app} chat{', ' + day if day else ''}\n\n{body}\n" if body else ""


# ------------------------------------------------------------------ reading an upload
def _file_part(name: str, fallback: str = "untitled") -> str:
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name)).strip(" .")[:90] or fallback


def _is_all(rows: Any, key: str, kind: type) -> bool:
    return isinstance(rows, list) and bool(rows) and all(isinstance(r, dict) and isinstance(r.get(key), kind) for r in rows)


class _Found:
    """What the upload holds: groups (one per project) and items (each becomes one document)."""

    def __init__(self, out: Path):
        self.out, self.items, self.groups = out, [], {}

    def group(self, key: str, name: str, source: str, description: str = "", note: str = "") -> str:
        g = self.groups.setdefault(key, {"id": f"g{len(self.groups) + 1}", "name": name, "source": source,
                                         "description": description, "note": note})
        return g["id"]

    def add(self, group: str, kind: str, name: str, data: str | bytes, source: str, day: str = "") -> None:
        raw = data.encode("utf-8", "replace") if isinstance(data, str) else data
        if not raw.strip():
            return
        iid = f"i{len(self.items) + 1}"
        (self.out / iid).write_bytes(raw)
        self.items.append({"id": iid, "group": group, "kind": kind, "name": name, "source": source, "date": day,
                           "size": len(raw)})


def _claude_project(f: _Found, p: dict) -> None:
    name = _str(p.get("name")).strip() or "Untitled project"
    gid = f.group(f"claude:{p['uuid']}", name, "Claude", _str(p.get("description")).strip())
    f.add(gid, "instructions", "Project instructions.md", _str(p.get("prompt_template")), "Claude")
    for d in _list(p.get("docs")):
        fn = _file_part(_str(d.get("filename")))
        # The export holds each file's text, not the original, so a PDF or Word file is kept as the text it is.
        if re.search(r"\.(pdf|docx?|pptx?|xlsx?|rtf|odt|epub)$", fn, re.I) or "." not in fn:
            fn += ".txt"
        f.add(gid, "file", fn, _str(d.get("content")), "Claude", _day(d.get("created_at")))


def _claude_memory(f: _Found, m: dict, later: list) -> bool:
    if not {"conversations_memory", "project_memories", "memory_files"} & set(m):
        return False
    f.add("", "memory", "Claude memory.md", _str(m.get("conversations_memory")), "Claude")
    if isinstance(m.get("project_memories"), dict):
        later.extend((k, _str(v)) for k, v in m["project_memories"].items())
    for x in _list(m.get("memory_files")):
        name = _clean(_str(x.get("path")) or "note.md")
        f.add("", "memory", f"Claude memory/{name}", _str(x.get("content")), "Claude", _day(x.get("updated_at")))
    return True


def _known(f: _Found, path: str, data: bytes, memories: list) -> str:
    """Take apart a file that belongs to a known export. Returns the app it came from, or "" for any other file."""
    if not path.lower().endswith(".json"):
        return ""
    try:
        j = json.loads(data)
    except (ValueError, RecursionError):
        return ""
    rows = j if isinstance(j, list) else [j]
    if _is_all(rows, "chat_messages", list):
        for c in rows:
            title, day = _str(c.get("name")).strip() or "Untitled chat", _day(c.get("created_at"))
            f.add("", "chat", f"chats/{day + ' ' if day else ''}{_file_part(title)}.md",
                  _chat_md(title, day, "Claude", _claude_chat(c)), "Claude", day)
        return "Claude"
    if _is_all(rows, "uuid", str) and all("prompt_template" in r or isinstance(r.get("docs"), list) for r in rows):
        for p in rows:
            _claude_project(f, p)
        return "Claude"
    if _is_all(rows, "mapping", dict):
        for c in rows:
            title, day = _str(c.get("title")).strip() or "Untitled chat", _day(c.get("create_time"))
            pid = next((v for v in (_str(c.get("gizmo_id")), _str(c.get("conversation_template_id")))
                        if v.startswith("g-p-")), "")
            text = _chat_md(title, day, "ChatGPT", _chatgpt_chat(c))
            gid = f.group(f"chatgpt:{pid}", "", "ChatGPT") if pid and text else ""
            f.add(gid, "chat", f"chats/{day + ' ' if day else ''}{_file_part(title)}.md", text, "ChatGPT", day)
        return "ChatGPT"
    if len(rows) == 1 and isinstance(rows[0], dict) and _claude_memory(f, rows[0], memories):
        return "Claude"
    if "gemini" in path.lower() and isinstance(j, dict):
        c = j["conversation"] if isinstance(j.get("conversation"), dict) else j
        if _is_all(c.get("messages"), "parts", list):
            title, day = _str(c.get("title")).strip() or PurePosixPath(path).stem, _day(c.get("create_time"))
            f.add("", "chat", f"chats/{day + ' ' if day else ''}{_file_part(title)}.md",
                  _chat_md(title, day, "Gemini", _gemini_chat(c)), "Gemini", day)
            return "Gemini"
    return ""


def read(home: Path, import_id: str) -> dict[str, Any]:
    """Work out what was uploaded. Safe to run again after adding more files."""
    d = _dir(home, import_id)
    out = d / "items"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    r, f = _Reader(), _Found(out)
    memories: list[tuple[str, str]] = []
    apps: dict[str, str] = {}                            # upload root -> the export it turned out to be
    account = []
    for root, path, data in r.walk(d / "raw"):
        if app := _known(f, f"{root}/{path}", data, memories):
            apps[root] = app
        elif PurePosixPath(path).name.lower() in ACCOUNT_FILES or path.lower() == "chat.html":
            account.append((root, path, data))           # only account details if this turns out to be an export
        else:
            f.add(f.group(f"files:{root}", root or "Imported files", "Files"), "file", path, data, "Files")
    for root, path, data in account:
        if apps:
            r.skip(path, "account details or a copy of the chats, not project work")
        else:
            f.add(f.group(f"files:{root}", root or "Imported files", "Files"), "file", path, data, "Files")
    for uid, text in memories:
        g = f.groups.get(f"claude:{uid}")
        f.add(g["id"] if g else "", "memory", "Project memory.md" if g else "Memory of another project.md", text, "Claude")
    for root, app in apps.items():
        if g := f.groups.get(f"files:{root}"):
            g["name"] = f"Other files in the {app} export"
    for folder, n in r.folders.items():
        r.skip(f"{folder}/", f"{n} file{'s' if n != 1 else ''} of installed packages or tool data")

    counts: dict[str, Counter] = {}
    for i in f.items:
        counts.setdefault(i["group"], Counter())[i["kind"]] += 1
    groups, unnamed = [], 0
    for g in f.groups.values():
        if g["id"] not in counts:
            r.skip(g["name"], "a project with nothing in it")
            continue
        if not g["name"]:                                # ChatGPT's export has no project names: show its chats instead
            unnamed += 1
            g["name"] = f"ChatGPT project {unnamed}"
            titles = [PurePosixPath(i["name"]).stem[11 if i["date"] else 0:] for i in f.items if i["group"] == g["id"]]
            g["note"] = "Chats: " + ", ".join(titles[:4]) + (f" and {len(titles) - 4} more" if len(titles) > 4 else "")
        groups.append({**g, "counts": dict(counts[g["id"]])})
    if not f.items:
        raise Invalid("There was nothing to import in that upload.",
                      reasons=[f"{x['path']}: {x['reason']}" for x in r.skipped[:20]])
    (d / "index.json").write_text(json.dumps(f.items), encoding="utf-8")
    return {"import_id": import_id, "groups": groups, "items": f.items, "skipped": r.skipped[:200],
            "skipped_total": len(r.skipped)}


# ------------------------------------------------------------------ into a project
def bring_in(s: Session, home: Path, project: Project, spec: PackSpec, import_id: str,
             item_ids: list[str]) -> dict[str, Any]:
    """Turn picked items into the project's documents. Repeating it is harmless: a file already there stays as it is."""
    d = _dir(home, import_id)
    if not (d / "index.json").is_file():
        raise Invalid("Read the upload before importing from it.")
    if not item_ids or len(item_ids) > MAX_ITEMS_PER_CALL:
        raise Invalid(f"Import 1 to {MAX_ITEMS_PER_CALL} items at a time.")
    items = {i["id"]: i for i in json.loads((d / "index.json").read_text(encoding="utf-8"))}
    if unknown := [i for i in item_ids if i not in items]:
        raise NotFound(f"No item {unknown[0]} in this import.")
    added = already = 0
    not_readable = []
    for iid in item_ids:
        doc, new = ingest(s, home, project, spec, items[iid]["name"], (d / "items" / iid).read_bytes())
        added, already = added + new, already + (not new)
        if doc.status != "indexed":
            not_readable.append(doc.filename)
    return {"added": added, "already_there": already, "not_readable": not_readable}
