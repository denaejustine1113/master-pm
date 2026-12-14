"""Asset file uploads: strict names, no path traversal, streamed to disk, size-limited, versioned, audited."""
from __future__ import annotations

import hashlib
import os

import pytest

from app.domain.asset_files import safe_filename
from conftest import OWNER, signed_in

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


@pytest.mark.parametrize("raw,clean", [
    ("../../etc/passwd", "passwd"),
    ("..\\..\\windows\\win.ini", "win.ini"),
    ("/abs/path/take.wav", "take.wav"),
    ("a/b/../c.mp4", "c.mp4"),
    (".htaccess", "htaccess"),
    ("....", "file"),
    ("", "file"),
    ("evil\x00.png", "evil_.png"),
    ("shot 01 (final)?.mov", "shot_01_final_.mov"),
    ("café–mix.wav", "cafe_mix.wav"),
    ("CON.txt", "_CON.txt"),
    ("nul", "_nul"),
    ("x" * 300 + ".flac", "x" * 115 + ".flac"),
    ("a..b..c.wav", "a.b.c.wav"),
])
def test_filenames_are_reduced_to_a_strict_allowlist(raw, clean):
    out = safe_filename(raw)
    assert out == clean
    assert "/" not in out and "\\" not in out and not out.startswith(".") and ".." not in out and len(out) <= 120


def _asset(client, pid, key="SH01"):
    assert client.post(P(pid, "/assets"), json={"key": key, "kind": "shot"}).status_code == 201


def _put(client, pid, key, name, body, **kw):
    return client.put(P(pid, f"/assets/{key}/files"), params={"filename": name}, content=body,
                      headers={"Content-Type": "application/octet-stream", **kw.pop("headers", {})}, **kw)


def test_upload_streams_to_the_asset_folder_with_versions_and_checksums(client, project):
    _asset(client, project)
    home = client.app.state.settings.home
    body = os.urandom(3 * 1024 * 1024 + 17)

    def chunks():                                               # a chunked body: no Content-Length at all
        for i in range(0, len(body), 256 * 1024):
            yield body[i:i + 256 * 1024]
    r = _put(client, project, "SH01", "../../take 1.wav", chunks())
    assert r.status_code == 201, r.text
    f1 = r.json()
    assert f1["version"] == 1 and f1["filename"] == "v1_take_1.wav" and f1["original_name"] == "../../take 1.wav"
    assert f1["size_bytes"] == len(body) and f1["sha256"] == hashlib.sha256(body).hexdigest()
    assert f1["uploaded_by"] == OWNER
    stored = home / "projects" / project / "assets" / "SH01" / "v1_take_1.wav"
    assert stored.read_bytes() == body
    f2 = _put(client, project, "SH01", "take 1.wav", b"second take").json()
    assert f2["version"] == 2
    listing = client.get(P(project, "/assets/SH01/files")).json()
    assert [f["version"] for f in listing["files"]] == [2, 1] and listing["max_upload_mb"] == 200
    dl = client.get(P(project, f"/assets/SH01/files/{f1['id']}"))
    assert dl.content == body and dl.headers["content-type"] == "application/octet-stream"
    assert dl.headers["content-disposition"].startswith("attachment") and "v1_take_1.wav" in dl.headers["content-disposition"]
    ev = [e for e in client.get(P(project, "/audit")).json() if e["event"] == "asset.file_uploaded"]
    assert len(ev) == 2 and ev[-1]["data"]["user"] == OWNER and ev[-1]["data"]["sha256"] == f1["sha256"]
    assert not list((home / "projects" / project / "assets" / "SH01").glob("*.part"))


def test_size_limit_is_enforced_up_front_and_mid_stream(tmp_path, monkeypatch):
    monkeypatch.setenv("PM_MAX_UPLOAD_MB", "1")
    client = signed_in(tmp_path / "small")
    pid = client.post("/api/projects", json={"name": "Limits"}).json()["id"]
    _asset(client, pid)
    big = b"x" * (1024 * 1024 + 1)
    r = _put(client, pid, "SH01", "big.wav", big)                # declared Content-Length is too big
    assert r.status_code == 413 and "PM_MAX_UPLOAD_MB" in r.json()["message"]

    def lying():                                                  # chunked: only the stream reveals the size
        for _ in range(5):
            yield b"y" * (300 * 1024)
    r = _put(client, pid, "SH01", "sneaky.wav", lying())
    assert r.status_code == 413 and "stopped" in r.json()["message"]
    folder = tmp_path / "small" / "projects" / pid / "assets" / "SH01"
    assert not folder.exists() or list(folder.iterdir()) == []   # no partial file, no record
    assert client.get(P(pid, "/assets/SH01/files")).json()["files"] == []
    assert _put(client, pid, "SH01", "fine.wav", b"z" * 1024).status_code == 201


def test_unsafe_asset_keys_and_unknown_assets_are_refused(client, project):
    for bad in ("../escape", "a/b", ".hidden", "with space", "x" * 65):
        r = client.post(P(project, "/assets"), json={"key": bad})
        assert r.status_code == 422 and "folder" in r.json()["message"], bad
    r = _put(client, project, "..%2Fescape", "a.wav", b"data")
    assert r.status_code in (404, 422)
    r = _put(client, project, "NOPE", "a.wav", b"data")
    assert r.status_code == 404
    assert _put(client, project, "SH01", "", b"").status_code in (404, 422)
    home = client.app.state.settings.home
    assert not (home / "projects" / project / "escape").exists() and not (home / "projects" / "escape").exists()


def test_upload_needs_the_owner_session_and_csrf_header(client, project):
    _asset(client, project)
    from fastapi.testclient import TestClient
    bare = TestClient(client.app)
    bare.cookies = client.cookies
    assert bare.put(P(project, "/assets/SH01/files"), params={"filename": "a.wav"}, content=b"d").status_code == 403
    anon = TestClient(client.app, headers={"X-PM-Request": "1"})
    assert anon.put(P(project, "/assets/SH01/files"), params={"filename": "a.wav"}, content=b"d").status_code == 401
