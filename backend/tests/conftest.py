from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

BRIEF = """# Creative Brief - Spring Launch
The goal is to ship a 60-second launch film for the spring campaign.
The budget is $5000 for all generation work. The deadline is 2027-03-01.
We must never publish without a human review. Always keep the brand palette.
"""
SPEC = """# Technical Specification
Architecture: a pipeline of three modules with a JSON schema contract.
The total budget is $8000 including assembly. Cap automatic retries at 3 attempts per item.
Outputs must be delivered as 1080p H.264. The deadline is 2027-03-01.
"""


def wav_bytes(sr: int = 48000, seconds: float = 0.1) -> bytes:
    n = int(sr * seconds)
    data = b"\x00\x00" * n
    fmt = struct.pack("<HHIIHH", 1, 1, sr, sr * 2, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


OWNER, OWNER_PW = "owner", "correct horse battery staple"


def signed_in(home) -> TestClient:
    """A client for `home`, signed in as the single owner (created on first use) via the real login route."""
    from app.domain import auth
    app = create_app(load_settings(home))
    with app.state.db.write() as s:
        if auth.owner(s) is None:
            auth.create_owner(s, OWNER, OWNER_PW, "Owner")
    c = TestClient(app, headers={"X-PM-Request": "1"})
    r = c.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture()
def client(tmp_path) -> TestClient:
    return signed_in(tmp_path / "home")


@pytest.fixture()
def project(client) -> str:
    r = client.post("/api/projects", json={"name": "Spring Launch"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def upload(client, pid: str, files: dict[str, bytes]):
    return client.post(f"/api/projects/{pid}/documents",
                       files=[("files", (name, io.BytesIO(data))) for name, data in files.items()])


@pytest.fixture()
def kicked_off(client, project) -> str:
    upload(client, project, {"brief.md": BRIEF.encode(), "spec.md": SPEC.encode(), "master.wav": wav_bytes()})
    r = client.post(f"/api/projects/{project}/kickoff")
    assert r.status_code == 200, r.text
    return project


def pass_g1(client, pid: str) -> None:
    """Resolve findings, complete the brief, draft + lock the plan, tick and approve Gate 1."""
    for f in client.get(f"/api/projects/{pid}/findings", params={"status": "open"}).json():
        if f["kind"] in ("contradiction", "missing_input"):
            assert client.patch(f"/api/projects/{pid}/findings/{f['id']}",
                                json={"status": "resolved", "resolution": "decided with director"}).status_code == 200
    brief = next(d for d in client.get(f"/api/projects/{pid}/state").json() if d["name"] == "brief")
    r = client.put(f"/api/projects/{pid}/state/brief", json={
        "base_version": brief["version"], "reason": "kickoff",
        "data": {"objective": "60-second launch film", "audience": "existing customers",
                 "success_criteria": ["approved by brand"], "constraints": [], "deadline": "2027-03-01"}})
    assert r.status_code == 200, r.text
    client.post(f"/api/projects/{pid}/plan/draft")
    assert client.post(f"/api/projects/{pid}/plan/lock", json={"confirmation": "YES"}).status_code == 200
    client.put(f"/api/projects/{pid}/gates/G1/checklist/scope_reviewed", json={"checked": True})
    r = client.post(f"/api/projects/{pid}/gates/G1/approve", json={"confirmation": "YES"})
    assert r.status_code == 200, r.text
