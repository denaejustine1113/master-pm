"""Importing whole projects: exports from other AIs, zips, folders and loose files."""
from __future__ import annotations

import io
import json
import os
import time
import zipfile

import pytest

from app.domain import importer


def zipped(files: dict[str, bytes | str]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


def send(client, files: dict[str, bytes | str]) -> str:
    iid = client.post("/api/imports").json()["import_id"]
    raw = {n: d.encode() if isinstance(d, str) else d for n, d in files.items()}
    r = client.post(f"/api/imports/{iid}/files", data={"paths": list(raw)},
                    files=[("files", (n.split("/")[-1], io.BytesIO(d))) for n, d in raw.items()])
    assert r.status_code == 204, r.text
    return iid


def look(client, files):
    r = client.post(f"/api/imports/{send(client, files)}/read")
    assert r.status_code == 200, r.text
    return r.json()


def names(view, group):
    return {i["name"] for i in view["items"] if i["group"] == group}


CLAUDE_PROJECT = {"uuid": "p-1", "name": "Bakery Relaunch", "description": "New shop, new menu",
                  "prompt_template": "Always write in a warm voice.",
                  "docs": [{"uuid": "d1", "filename": "menu.md", "content": "Sourdough and rye.", "created_at": "2026-10-02T00:00:00Z"},
                           {"uuid": "d2", "filename": "lease.pdf", "content": "Lease ends in May.", "created_at": "2026-10-03T00:00:00Z"}]}
CLAUDE_CHAT = {"uuid": "c-1", "name": "Pricing: loaves/rolls", "created_at": "2026-11-05T10:00:00Z", "chat_messages": [
    {"sender": "human", "text": "What should a loaf cost?", "content": [{"type": "text", "text": "What should a loaf cost?"}],
     "attachments": [{"file_name": "costs.txt", "extracted_content": "Flour is 2 dollars."}], "files": [{"file_name": "shop.png"}]},
    {"sender": "assistant", "text": "", "content": [{"type": "text", "text": "Nine dollars."},
     {"type": "tool_use", "name": "create_file", "input": {"path": "prices.md", "file_text": "Loaf 9"}}]}]}


def gpt_chat(title, gizmo=None):
    def node(i, parent, kids, role, text, **meta):
        return {"id": i, "parent": parent, "children": kids, "message": {
            "author": {"role": role}, "content": {"content_type": "text", "parts": [text]}, "metadata": meta}}
    return {"title": title, "create_time": 1790000000.0, "gizmo_id": gizmo, "current_node": "d", "mapping": {
        "a": {"id": "a", "parent": None, "children": ["b"], "message": None},
        "b": node("b", "a", ["c", "d"], "user", "Name the cafe"),
        "c": node("c", "b", [], "assistant", "Abandoned answer"),
        "d": node("d", "b", [], "assistant", "Call it Ember")}}


def test_claude_export_becomes_a_project_with_instructions_files_memory_and_pickable_chats(client):
    v = look(client, {"data-2026.zip": zipped({
        "projects/p-1.json": json.dumps(CLAUDE_PROJECT), "conversations.json": json.dumps([CLAUDE_CHAT]),
        "memories.json": json.dumps([{"conversations_memory": "Likes short answers.", "project_memories": {"p-1": "Opening in June."},
                                      "account_uuid": "x"}]),
        "users.json": json.dumps([{"uuid": "x", "email_address": "someone@example.com"}])})})
    [g] = v["groups"]
    assert (g["name"], g["source"], g["description"]) == ("Bakery Relaunch", "Claude", "New shop, new menu")
    assert names(v, g["id"]) == {"Project instructions.md", "menu.md", "lease.pdf.txt", "Project memory.md"}
    assert names(v, "") == {"chats/2026-11-05 Pricing loaves rolls.md", "Claude memory.md"}      # the export doesn't tie chats to projects
    assert [s["path"] for s in v["skipped"]] == ["users.json"]

    pid = client.post("/api/projects", json={"name": g["name"]}).json()["id"]
    body = {"import_id": v["import_id"], "items": [i["id"] for i in v["items"]]}
    assert client.post(f"/api/projects/{pid}/import", json=body).json() == {"added": 6, "already_there": 0, "not_readable": []}
    assert client.post(f"/api/projects/{pid}/import", json=body).json()["already_there"] == 6
    docs = {d["filename"]: d["id"] for d in client.get(f"/api/projects/{pid}/documents").json()}
    chat = client.get(f"/api/projects/{pid}/documents/{docs['chats/2026-11-05 Pricing loaves rolls.md']}/text").json()["text"]
    for part in ("What should a loaf cost?", "Flour is 2 dollars.", "shop.png", "Nine dollars.", "prices.md", "Loaf 9"):
        assert part in chat
    assert client.get(f"/api/projects/{pid}/search", params={"q": "warm voice"}).json()[0]["filename"] == "Project instructions.md"


def test_older_claude_export_with_every_project_in_one_file(client):
    other = {**CLAUDE_PROJECT, "uuid": "p-2", "name": "Second"}
    empty = {"uuid": "p-3", "name": "Empty one", "prompt_template": "", "docs": []}
    v = look(client, {"projects.json": json.dumps([CLAUDE_PROJECT, other, empty])})
    assert [g["name"] for g in v["groups"]] == ["Bakery Relaunch", "Second"]
    assert v["skipped"][0]["path"] == "Empty one"


def test_chatgpt_export_groups_project_chats_and_follows_the_branch_you_kept(client):
    v = look(client, {"gpt.zip": zipped({
        "conversations-000.json": json.dumps([gpt_chat("Cafe name", "g-p-abc"), gpt_chat("Logo", "g-p-abc"), gpt_chat("Dinner")]),
        "chat.html": "<p>copy</p>", "user.json": "{}"})})
    [g] = v["groups"]
    assert g["source"] == "ChatGPT" and g["note"] == "Chats: Cafe name, Logo"
    assert len(names(v, g["id"])) == 2 and len(names(v, "")) == 1
    assert {s["path"] for s in v["skipped"]} == {"chat.html", "user.json"}
    first = client.app.state.settings.home / "imports" / v["import_id"] / "items" / "i1"
    assert "Call it Ember" in first.read_text() and "Abandoned" not in first.read_text()


def test_gemini_takeout_chats(client):
    c = {"conversation": {"title": "Trip", "create_time": "2026-05-01T00:00:00Z", "messages": [
        {"role": "user", "parts": [{"text": "Where to?"}]}, {"role": "model", "parts": [{"text": "Lisbon"}, {"inlineData": {}}]}]}}
    v = look(client, {"takeout.zip": zipped({"Takeout/Gemini Apps/Conversations/x.json": json.dumps(c)})})
    assert v["groups"] == [] and names(v, "") == {"chats/2026-05-01 Trip.md"}


def test_any_folder_or_zip_is_one_project_and_keeps_its_paths(client):
    for files in ({"My Project/instructions.md": "Be kind", "My Project/personas/ana.md": "Ana leads"},
                  {"export.zip": zipped({"My Project/instructions.md": "Be kind", "My Project/personas/ana.md": "Ana leads"})}):
        v = look(client, files)
        assert [(g["name"], g["counts"]) for g in v["groups"]] == [("My Project", {"file": 2})]
        assert names(v, "g1") == {"instructions.md", "personas/ana.md"}
    v = look(client, {"Loose Zip.zip": zipped({"a.md": "one", "b/c.json": '{"mapping": 1}', "user.json": '{"theme": "dark"}'})})
    assert v["groups"][0]["name"] == "Loose Zip" and len(v["items"]) == 3        # user.json is a normal file here


def test_keys_packages_and_damaged_files_are_left_out_and_named(client):
    v = look(client, {"App/notes.md": "hello", "App/.env": "KEY=1", "App/.env.example": "KEY=", "App/server.pem": "x",
                      "App/node_modules/a/index.js": "x", "App/bad.zip": "not a zip", "App/.claude/agents/ana.md": "Ana"})
    assert names(v, "g1") == {"notes.md", ".env.example", ".claude/agents/ana.md"}
    assert {s["path"] for s in v["skipped"]} == {".env", "server.pem", "node_modules/", "bad.zip"}


def test_a_zip_cannot_write_outside_or_unpack_without_limit(client, monkeypatch):
    home = client.app.state.settings.home
    before = {p for p in home.parent.rglob("*") if "imports" not in p.parts and "pm.db" not in p.name}
    v = look(client, {"evil.zip": zipped({"../../../escape.md": "x", "ok.md": "y"})})
    assert names(v, "g1") == {"escape.md", "ok.md"}
    pid = client.post("/api/projects", json={"name": "Safe"}).json()["id"]
    client.post(f"/api/projects/{pid}/import", json={"import_id": v["import_id"], "items": ["i1", "i2"]})
    new = {p for p in home.parent.rglob("*") if "imports" not in p.parts and "pm.db" not in p.name} - before
    assert all((home / "projects").resolve() in [p.resolve(), *p.resolve().parents] for p in new)

    iid = send(client, {"bomb.zip": zipped({"big.txt": "0" * 5000})})
    monkeypatch.setattr(importer, "MAX_BYTES", 1000)
    assert client.post(f"/api/imports/{iid}/read").status_code == 413


def test_nothing_usable_unknown_ids_and_cleanup(client, project):
    r = client.post(f"/api/imports/{send(client, {'.env': 'K=1'})}/read")
    assert r.status_code == 422 and r.json()["detail"]["reasons"] == [".env: may hold keys or passwords"]
    for bad in ("imp_000000000000", "..", "x"):
        assert client.post(f"/api/projects/{project}/import", json={"import_id": bad, "items": ["i1"]}).status_code == 404
    v = look(client, {"a.md": "one"})
    assert client.post(f"/api/projects/{project}/import", json={"import_id": v["import_id"], "items": ["../x"]}).status_code == 404
    root = client.app.state.settings.home / "imports"
    assert client.delete(f"/api/imports/{v['import_id']}").status_code == 204 and not (root / v["import_id"]).exists()
    old = send(client, {"a.md": "one"})
    os.utime(root / old, (time.time() - 90_000,) * 2)
    client.post("/api/imports")
    assert not (root / old).exists()


@pytest.mark.parametrize("text", ["nul \x00 inside", "half an emoji \ud83d here"])
def test_odd_characters_in_a_chat_do_not_break_the_import(client, project, text):
    chat = {**CLAUDE_CHAT, "chat_messages": [{"sender": "human", "text": text, "content": []}]}
    v = look(client, {"conversations.json": json.dumps([chat])})
    r = client.post(f"/api/projects/{project}/import", json={"import_id": v["import_id"], "items": ["i1"]})
    assert r.json()["added"] == 1, r.text
