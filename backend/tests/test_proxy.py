"""Behind tailscale serve + nginx, sign-ins, sessions, approvals and the audit log record the real Tailscale client
address (never 127.0.0.1 or the Docker gateway), and a client can't forge it. Secure cookies follow the scheme
the browser actually used, but only when a trusted proxy says so."""
from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import proxy
from app.db.tables import Approval, AuditEvent, AuthSession
from app.domain import auth
from app.main import create_app
from conftest import OWNER, OWNER_PW, app_settings, pass_g1, upload, BRIEF, SPEC, wav_bytes

NGINX = "172.30.231.3"          # the web container, inside the Compose subnet
SUBNET = "172.30.231.0/24"
PHONE = "100.101.102.103"       # the director's device on the tailnet
NETS = proxy.parse_networks(SUBNET)


# ------------------------------------------------------------------ the pure function
@pytest.mark.parametrize("peer,xff,trust,nets,want", [
    (NGINX, PHONE, True, NETS, PHONE),                                    # nginx -> api
    (NGINX, f"6.6.6.6, {PHONE}", True, NETS, PHONE),                       # forged left entry ignored
    (NGINX, f"{PHONE}, 172.30.231.1", True, NETS, PHONE),                  # several of our own hops
    (NGINX, "", True, NETS, NGINX),                                       # no header: the peer
    ("203.0.113.9", PHONE, True, NETS, "203.0.113.9"),                     # untrusted peer: header ignored
    (NGINX, PHONE, False, NETS, NGINX),                                   # proxy trust off
    (NGINX, "not-an-ip", True, NETS, NGINX),                              # garbage: keep the peer
    (NGINX, f"{PHONE}, garbage", True, NETS, NGINX),                       # garbage at the right stops the walk
    ("10.0.0.5", PHONE, True, (), PHONE),                                 # no list: the direct peer is trusted
    (NGINX, "[fd7a:115c:a1e0::1]:443", True, NETS, "fd7a:115c:a1e0::1"),   # bracketed IPv6 with a port
    (NGINX, "100.101.102.103:51234", True, NETS, PHONE),                   # IPv4 with a port
    ("::ffff:172.30.231.3", PHONE, True, NETS, PHONE),                     # IPv4-mapped peer
])
def test_client_ip_walks_the_chain_right_to_left(peer, xff, trust, nets, want):
    assert proxy.client_ip(peer, xff, trust, nets) == want


def test_forwarded_https_only_from_a_trusted_peer():
    assert proxy.forwarded_https(NGINX, "https", True, NETS)
    assert not proxy.forwarded_https("203.0.113.9", "https", True, NETS)
    assert not proxy.forwarded_https(NGINX, "https", False, NETS)
    assert not proxy.forwarded_https(NGINX, "http", True, NETS)


def test_bad_trusted_proxy_setting_fails_at_startup(monkeypatch, tmp_path):
    from app.config import load_settings
    monkeypatch.setenv("PM_TRUSTED_PROXIES", "172.30.231.0/24, not-a-network")
    with pytest.raises(ValueError):
        load_settings(tmp_path)


# ------------------------------------------------------------------ through the real app
def _client(home, peer=NGINX, trust=True, cookie_secure="auto") -> TestClient:
    st = dataclasses.replace(app_settings(home), trust_proxy=trust, trusted_proxies=NETS, cookie_secure=cookie_secure,
                             allowed_origins=("https://copm.tail1234.ts.net",))
    app = create_app(st)
    with app.state.db.write() as s:
        if auth.owner(s) is None:
            auth.create_owner(s, OWNER, OWNER_PW, "Owner")
    return TestClient(app, client=(peer, 40000), base_url="http://copm.tail1234.ts.net",
                      headers={"X-PM-Request": "1"})


def _login(c: TestClient, **headers):
    """The test transport is plain http, so keep the session cookie even when it is marked Secure."""
    r = c.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW}, headers=headers)
    if r.status_code == 200:
        c.cookies.clear()
        c.cookies.set(auth.COOKIE, r.cookies.get(auth.COOKIE) or
                      r.headers["set-cookie"].split(";")[0].split("=", 1)[1])
    return r


def test_sign_in_session_approval_and_audit_record_the_tailscale_client(tmp_path):
    c = _client(tmp_path / "h")
    hops = {"X-Forwarded-For": PHONE, "X-Forwarded-Proto": "https"}       # what nginx sends after realip
    r = _login(c, **hops)
    assert r.status_code == 200, r.text
    assert "secure" in r.headers["set-cookie"].lower()                    # HTTPS at tailscale serve -> Secure cookie
    me = c.get("/api/auth/me", headers=hops).json()
    assert me["client_ip"] == PHONE and me["https"] is True
    c.headers.update(hops)
    pid = c.post("/api/projects", json={"name": "Proxy"}).json()["id"]
    upload(c, pid, {"brief.md": BRIEF.encode(), "spec.md": SPEC.encode(), "master.wav": wav_bytes()})
    assert c.post(f"/api/projects/{pid}/kickoff").status_code == 200
    c.patch(f"/api/projects/{pid}/settings", json={"budget_ceiling": 50})
    pass_g1(c, pid)
    dry = c.get(f"/api/projects/{pid}/connectors").json()["connectors"][0]["id"]
    a = c.post(f"/api/projects/{pid}/actions", json={"connector_id": dry, "tool": "simulate_paid_job",
                                                     "params": {"units": 1}}).json()["action"]
    assert c.post(f"/api/projects/{pid}/actions/{a['id']}/approve", json={"confirmation": "YES"}).status_code == 200
    with c.app.state.db.session() as s:
        assert {x.ip for x in s.exec(select(AuthSession))} == {PHONE}
        rows = s.exec(select(Approval)).all()
        assert {r.target_type for r in rows} == {"plan", "gate", "action"}        # plan lock, G1, the action
        assert {r.client_ip for r in rows} == {PHONE}
        login = s.exec(select(AuditEvent).where(AuditEvent.event == "auth.login")).one()
        assert login.data["ip"] == PHONE
        ips = {str(e.data.get("client_ip") or e.data.get("ip") or "") for e in s.exec(select(AuditEvent))} - {""}
        assert ips == {PHONE}


def test_a_client_cannot_forge_its_address_or_https(tmp_path):
    c = _client(tmp_path / "h", peer="203.0.113.9")                       # not one of our proxies
    r = _login(c, **{"X-Forwarded-For": "100.64.0.1", "X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert "secure" not in r.headers["set-cookie"].lower()
    me = c.get("/api/auth/me", headers={"X-Forwarded-For": "100.64.0.1"}).json()
    assert me["client_ip"] == "203.0.113.9" and me["https"] is False


def test_failed_sign_in_throttle_keys_on_the_real_client(tmp_path):
    c = _client(tmp_path / "h")
    for _ in range(20):
        r = c.post("/api/auth/login", json={"username": OWNER, "password": "wrong password!!"},
                   headers={"X-Forwarded-For": "100.64.0.9"})
        if r.status_code == 429:
            break
    assert r.status_code == 429
    # another tailnet device behind the same proxy is not locked out by the first one's mistakes
    assert _login(c, **{"X-Forwarded-For": PHONE}).status_code == 200


def test_cookie_secure_true_forces_secure_and_origin_check_uses_public_url(tmp_path):
    c = _client(tmp_path / "h", cookie_secure="true")
    assert "secure" in _login(c, **{"X-Forwarded-For": PHONE}).headers["set-cookie"].lower()
    ok = c.post("/api/projects", json={"name": "x"}, headers={"Origin": "https://copm.tail1234.ts.net"})
    assert ok.status_code == 201
    bad = c.post("/api/projects", json={"name": "y"}, headers={"Origin": "https://evil.example.com"})
    assert bad.status_code == 403
