"""Editing, replacing and deleting files, and notes: only the current version reaches search and the brain."""
from __future__ import annotations

import io

import pytest
from conftest import BRIEF, SPEC, upload
from test_brain import enable, fake  # noqa: F401  (fixture)
from test_jobs import box, brain_on  # noqa: F401  (fixture)

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731
OLD = "# Scerena\n\nScerena has raven hair and wears a parka everyday.\n"
NEW = "# Scerena\n\nScerena has platinum hair and wears punk shirts.\n"


def docs(client, pid):
    return {d["filename"]: d for d in client.get(P(pid, "/documents")).json()}


def add(client, pid, name="scerena.md", data=OLD.encode()):
    return upload(client, pid, {name: data}).json()["added"][0]


def edit(client, pid, d, text, **kw):
    return client.put(P(pid, f"/documents/{d['id']}/content"), json={"text": text, "base_sha256": d["sha256"], **kw})


def replace(client, pid, d, name, data):
    return client.put(P(pid, f"/documents/{d['id']}/file"), files={"file": (name, io.BytesIO(data))})


def hits(client, pid, q):
    return [h["document_id"] for h in client.get(P(pid, "/search"), params={"q": q}).json()]


def stored(client, pid):
    from app.domain.projects import project_dir
    return sorted(x.read_bytes() for x in (project_dir(client.app.state.settings.home, pid) / "docs").iterdir())


def test_an_edit_replaces_the_text_everywhere(client, project, fake):  # noqa: F811
    d = add(client, project)
    assert d["editable"] and client.get(P(project, f"/documents/{d['id']}/content")).json()["text"] == OLD
    r = edit(client, project, d, NEW)
    assert r.status_code == 200, r.text
    new = r.json()["document"]
    assert new["id"] == d["id"] and new["filename"] == "scerena.md" and new["sha256"] != d["sha256"]
    assert hits(client, project, "raven") == [] and hits(client, project, "platinum") == [d["id"]]
    assert stored(client, project) == [NEW.encode()]                # the old version is off the disk
    enable(client, project)
    t = client.post(P(project, "/turn"), json={"message": "What does Scerena wear, a parka everyday?"}).json()
    assert "punk shirts" in t["brain_context"]["excerpts"][0]["text"]
    prompt = fake["calls"][-1].calls[0]["user"]
    assert "platinum" in prompt and "raven" not in prompt


def test_an_edit_never_overwrites_a_newer_one(client, project):
    d = add(client, project)
    assert edit(client, project, d, NEW).status_code == 200
    assert edit(client, project, d, "something else").status_code == 409
    assert hits(client, project, "platinum") == [d["id"]]


def test_edit_keeps_the_files_own_newlines_type_and_a_role_the_director_picked(client, project):
    d = add(client, project, data=b"one line\r\nanother line\r\n")
    client.patch(P(project, f"/documents/{d['id']}"), json={"role": "Budget Constraint"})
    r = edit(client, project, d, "one line\nchanged line\n", filename="Scerena look").json()["document"]
    assert stored(client, project) == [b"one line\r\nchanged line\r\n"]
    assert r["filename"] == "Scerena look.md" and r["role"] == "Budget Constraint"
    again = edit(client, project, r, "one line\nchanged line\n", filename="Scerena.md").json()["document"]
    assert again["filename"] == "Scerena.md" and again["sha256"] == r["sha256"] and len(stored(client, project)) == 1


def test_what_cannot_be_edited_says_so_and_changes_nothing(client, project):
    d, other = add(client, project), add(client, project, "other.md", b"velvet curtain notes")
    latin = add(client, project, "latin.txt", "caf\u00e9".encode("latin-1"))
    pdf = add(client, project, "scan.pdf", b"%PDF-1.4 not really")
    assert not pdf["editable"]
    for x in (latin, pdf):
        assert client.get(P(project, f"/documents/{x['id']}/content")).status_code == 422
        assert edit(client, project, x, "text").status_code == 422
    assert edit(client, project, d, "  \n").status_code == 422
    before = stored(client, project)
    same = edit(client, project, d, "velvet curtain notes")
    assert same.status_code == 409 and "other.md" in same.json()["message"]
    assert replace(client, project, d, "other.md", b"velvet curtain notes").status_code == 409
    assert stored(client, project) == before and hits(client, project, "raven") == [d["id"]]
    assert hits(client, project, "velvet") == [other["id"]]


def test_replace_swaps_the_file_and_keeps_its_place(client, project):
    d = add(client, project)
    r = replace(client, project, d, "scerena-v2.txt", NEW.encode()).json()["document"]
    assert (r["id"], r["filename"], r["ext"]) == (d["id"], "scerena-v2.txt", ".txt")
    assert hits(client, project, "raven") == [] and hits(client, project, "platinum") == [d["id"]]
    assert stored(client, project) == [NEW.encode()]
    assert replace(client, project, d, "x.md", b"").status_code == 422


def test_delete_removes_the_file_its_text_and_lets_it_come_back(client, project):
    d = add(client, project)
    assert client.delete(P(project, f"/documents/{d['id']}")).json() == {"deleted": d["id"], "stopped": []}
    assert docs(client, project) == {} and hits(client, project, "raven") == [] and stored(client, project) == []
    assert client.delete(P(project, f"/documents/{d['id']}")).status_code == 404
    assert add(client, project)["id"] != d["id"]
    assert client.get("/api/audit/verify").json()["ok"]


def test_files_of_another_project_are_out_of_reach(client, project):
    d = add(client, project)
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    assert client.get(P(other, f"/documents/{d['id']}/content")).status_code == 404
    assert edit(client, other, d, NEW).status_code == 404
    assert replace(client, other, d, "a.md", b"abc").status_code == 404
    assert client.delete(P(other, f"/documents/{d['id']}")).status_code == 404
    assert hits(client, project, "raven") == [d["id"]]


def test_a_note_is_a_file_without_uploading_one(client, project):
    note = {"title": "Scerena", "text": "Nearly all platinum hair."}
    r = client.post(P(project, "/documents/notes"), json=note)
    assert r.status_code == 201 and r.json()["filename"] == "Scerena.md" and r.json()["editable"]
    assert hits(client, project, "Scerena platinum") == [r.json()["id"]]       # found by its title too
    assert client.post(P(project, "/documents/notes"), json={**note, "text": "Other"}).status_code == 409
    for bad in ({"title": " ", "text": "x"}, {"title": "x", "text": " "}):
        assert client.post(P(project, "/documents/notes"), json=bad).status_code == 422


@pytest.mark.parametrize("how", ["edit", "delete"])
def test_findings_from_the_old_text_are_held_back_until_the_kickoff_runs_again(client, project, fake, how):  # noqa: F811
    upload(client, project, {"brief.md": BRIEF.encode(), "spec.md": SPEC.encode()})
    client.post(P(project, "/kickoff"))
    open_ = lambda: [f for f in client.get(P(project, "/findings"), params={"kind": "contradiction"}).json()]  # noqa: E731
    was = open_()
    assert was and not any(f["detail"].get("outdated") for f in was)
    d = docs(client, project)["spec.md"]
    if how == "edit":
        assert edit(client, project, d, SPEC.replace("$8000", "$5000")).status_code == 200
    else:
        assert client.delete(P(project, f"/documents/{d['id']}")).status_code == 200
    assert open_() and all(f["detail"]["outdated"] for f in open_())             # still there, so the gate stays closed
    enable(client, project)
    t = client.post(P(project, "/turn"), json={"message": "hello"}).json()
    assert t["next_move"]["title"] == "Have Co-PM read your files again"
    assert not any("Contradiction" in x for x in t["checks"]["risks"])
    assert "documents disagree" not in fake["calls"][-1].calls[0]["user"]
    client.put(P(project, "/brain"), json={"enabled": False})
    client.post(P(project, "/kickoff"))
    assert not any("budget" in f["text"].lower() for f in open_())
    assert client.post(P(project, "/turn"), json={"message": ""}).json()["next_move"]["title"] != "Have Co-PM read your files again"


def test_started_work_holds_its_files_and_unstarted_work_steps_aside(client, project, box):  # noqa: F811
    import time
    d, d2 = add(client, project), add(client, project, "two.md", b"second document text")
    brain_on(client, project)
    body = {"kind": "doc_reconciliation", "title": "Read them", "instructions": "Summarize each document.",
            "item_source": {"type": "documents", "doc_ids": [d["id"], d2["id"]]}, "llm_cap": 5, "slice_size": 1}
    job = client.post(P(project, "/jobs"), json=body).json()["job"]
    d = edit(client, project, d, NEW).json()["document"]                         # only set up: it will read the new text
    assert client.post(P(project, f"/jobs/{job['id']}/start"), json={"confirmation": "YES"}).status_code < 300
    for _ in range(100):
        if client.get(P(project, f"/jobs/{job['id']}")).json()["job"]["status"] == "slice_review":
            break
        time.sleep(0.05)
    held = edit(client, project, d, OLD)
    assert held.status_code == 409 and "Read them" in held.json()["message"]
    assert client.delete(P(project, f"/documents/{d['id']}")).status_code == 409
    assert hits(client, project, "platinum") == [d["id"]] and len(stored(client, project)) == 2
    client.post(P(project, f"/jobs/{job['id']}/cancel"))
    client.post(P(project, "/jobs"), json=body)
    build = client.post(P(project, "/plan-builds"), json={"mode": "documents", "doc_ids": [d["id"]], "answers": {}})
    assert build.status_code == 201, build.text
    r = client.delete(P(project, f"/documents/{d['id']}")).json()
    assert sorted(r["stopped"]) == ["Plan build", "Read them"]
    assert client.get(P(project, "/plan-builds/latest")).json()["status"] == "cancelled"
