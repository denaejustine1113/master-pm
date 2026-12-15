"""Owner account administration (run on the host; there is no web sign-up).

    python -m app.cli create-owner --username <name> [--display-name "<name>"]
    python -m app.cli reset-password --username <name>      # also signs out every session
    python -m app.cli revoke-sessions                        # sign everyone out
    python -m app.cli status
    python -m app.cli audit-verify                           # exit 1 if the hash chain is broken
    python -m app.cli gpu-worker-check --url http://100.x.y.z:8765   # can this server reach the GPU worker?

Passwords are typed at a hidden prompt (twice). For automation, --password-stdin reads one line
from standard input instead. Passwords are never read from .env, arguments or logs.
In Docker:  docker compose exec api python -m app.cli create-owner --username <name>
"""
from __future__ import annotations

import argparse
import getpass
import sys

from sqlmodel import select

from .config import load_settings
from .db.session import Database
from .db.tables import AuthSession, User
from .domain import auth
from .domain.errors import DomainError


def _password(args: argparse.Namespace) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass(f"New password (at least {auth.MIN_PASSWORD} characters): ")
    if getpass.getpass("Repeat it: ") != first:
        raise SystemExit("The two passwords differ. Nothing changed.")
    return first


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli", description="Owner account administration.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-owner", help="create the single director account")
    c.add_argument("--username", required=True)
    c.add_argument("--display-name", default="")
    c.add_argument("--password-stdin", action="store_true")
    r = sub.add_parser("reset-password", help="set a new password and sign out every session")
    r.add_argument("--username", required=True)
    r.add_argument("--password-stdin", action="store_true")
    sub.add_parser("revoke-sessions", help="sign out every session")
    sub.add_parser("status", help="show the owner account and active sessions")
    sub.add_parser("audit-verify", help="check the audit hash chain (exit 1 if broken)")
    g = sub.add_parser("gpu-worker-check", help="check the optional remote GPU worker (exit 1 unless it accepts jobs)")
    g.add_argument("--url", required=True, help="e.g. http://100.101.102.103:8765 (the workstation's Tailscale IP)")
    g.add_argument("--auth-env", default="PM_GPU_WORKER_TOKEN", help="environment variable holding the token")
    args = ap.parse_args(argv)
    if args.cmd == "gpu-worker-check":
        return _gpu_check(args.url, args.auth_env)

    db = Database(load_settings().db_url)
    db.migrate()
    try:
        with db.write() as s:
            if args.cmd == "create-owner":
                u = auth.create_owner(s, args.username, _password(args), args.display_name)
                print(f"Owner account '{u.username}' created. Sign in at the web UI.")
            elif args.cmd == "reset-password":
                u = auth.reset_password(s, args.username, _password(args))
                print(f"Password for '{u.username}' changed; every session was signed out.")
            elif args.cmd == "revoke-sessions":
                print(f"Signed out {auth.revoke_all(s)} session(s).")
            elif args.cmd == "audit-verify":
                from .domain import audit
                v = audit.verify(s)
                print(f"audit chain: {'intact' if v['ok'] else 'BROKEN'} · entries: {v['entries']}"
                      f"{' · ' + v['problem'] if v['problem'] else ''}")
                return 0 if v["ok"] else 1
            else:
                o = auth.owner(s)
                active = len(s.exec(select(AuthSession).where(AuthSession.revoked == False)).all())  # noqa: E712
                users = len(s.exec(select(User)).all())
                print(f"owner: {o.username if o else 'none (run create-owner)'} · accounts: {users} · "
                      f"active sessions: {active}")
    except DomainError as exc:
        print(f"Refused: {exc.message}", file=sys.stderr)
        return 2
    return 0


def _gpu_check(url: str, auth_env: str) -> int:
    """Uses the same client, token and kill switch as the platform. Reads nothing from the database except the
    kill switch, and changes nothing."""
    from . import outbound
    from .domain.gpu_worker import probe
    db = Database(load_settings().db_url)
    db.migrate()
    with db.session() as s:
        outbound.load(s)
    h = probe({"url": url, "auth_env": auth_env})
    gpu = h.get("gpu") or {}
    print(f"gpu worker: {h['state']}" + (f" · {h['detail']}" if h["detail"] else ""))
    if gpu:
        print(f"gpu: {gpu.get('name')} · {gpu.get('memory_used_mb')}/{gpu.get('memory_total_mb')} MB · "
              f"{gpu.get('utilization_pct')}% busy")
    if h.get("queue"):
        print(f"queue: {h['queue'].get('running', 0)} running · {h['queue'].get('pending', 0)} waiting")
    return 0 if h["available"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
