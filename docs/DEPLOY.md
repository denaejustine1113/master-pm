# Co-PM deployment runbook

For the person running the server. Follow it top to bottom; every step says what you should see.

**Who does what**

- **Server owner (you):** the machine, Docker, `.env`, backups, networking.
- **Director:** the only Co-PM account. They choose its password (step 5) and make every approval in the app.
  You never need their password, and the platform has no other account.

**What runs**

| Container | Image | Runs as | Reachable from |
|---|---|---|---|
| `web` | nginx serving the UI, proxying `/api` | uid 101 (non-root) | `PM_BIND_ADDR:PM_HTTP_PORT` (default `127.0.0.1:8080`) |
| `api` | Python backend | uid `PM_UID` (default 10001, non-root) | only the `web` container |
| `db` | Postgres 16 | Postgres's own user | only this machine (`127.0.0.1:5432`) |
| `init-data` | the api image, one-shot | root, only to `chown` the data folder, then exits | — |

Nothing listens on a public interface until you choose networking (§8).

---

## 1. Prerequisites

- A 64-bit Linux host (x86_64 or arm64): 2 CPU cores, 4 GB RAM, 20 GB free disk, plus room for documents and backups.
- **Docker Engine 24 or newer with the Compose plugin.** Install it from the official instructions for your
  distribution: https://docs.docker.com/engine/install/

  Check both:

  ```bash
  docker --version
  ```

  ```bash
  docker compose version
  ```

  You should see `Docker version 24` (or newer) and `Docker Compose version v2` (or newer).
- `git` and `openssl`.
- Outbound internet while building: Docker Hub, PyPI and the npm registry. The running app needs no internet
  unless the director later turns on the optional Claude "brain".
- The user who runs these commands must be able to use Docker (in the `docker` group, or use `sudo`).

## 2. Get the code

```bash
git clone https://github.com/denaejustine1113/master-pm.git
```

```bash
cd master-pm
```

## 3. Configure `.env`

```bash
cp .env.example .env
```

Generate a database password (hex, so it needs no escaping) and write it into `.env` in both places it appears:

```bash
PW=$(openssl rand -hex 32) && sed -i "s/change-me-to-a-long-random-string/$PW/g" .env && unset PW
```

Choose where data lives. Absolute paths are best on a server; the defaults put everything inside this folder.

| Key | Default | What it holds |
|---|---|---|
| `PM_DATA_DIR` | `./data` | Project files: `projects/<id>/docs`, `assets`, … |
| `PM_PG_DIR` | `./pgdata` | Postgres data |
| `PM_BACKUP_DIR` | `./backups` | Backups (§7) |
| `PM_UID` / `PM_GID` | `10001` | The api's user. Set them to your own `id -u` / `id -g` if you want to browse `PM_DATA_DIR` without sudo. |
| `PM_BIND_ADDR` / `PM_HTTP_PORT` | `127.0.0.1` / `8080` | Where the web UI listens. Keep localhost until §8. |
| `PM_PUBLIC_URL` | `http://localhost:8080` | The address people type in the browser. Sign-in checks it, so update it in §8. |

Then lock the file down. `.env` holds the database password; it is already excluded from git and from images.

```bash
chmod 600 .env
```

Leave the networking and GPU lines commented out for now.

## 4. Build and start

```bash
docker compose up -d --build
```

The first build takes a few minutes. Then check status:

```bash
docker compose ps
```

You should see `db`, `api` and `web` as `Up … (healthy)`. (`init-data` runs once and exits; that is expected.)
If something is not healthy, see §11.

## 5. Create the director's account (once)

The director types their own password at a hidden prompt (twice). Do this with them present: in person, or in an
SSH session they can see. The password is never stored in `.env`, files or logs.

```bash
docker compose exec api python -m app.cli create-owner --username <director-username>
```

You should see `Owner account '<name>' created.` A second owner is refused by design. To check at any time:

```bash
docker compose exec api python -m app.cli status
```

If the password is ever forgotten, `reset-password --username <name>` sets a new one and signs out every session.

## 6. Verify

```bash
curl http://127.0.0.1:8080/health
```

You should see `{"status":"ok"}`.

```bash
docker compose exec api python -m app.cli audit-verify
```

You should see `audit chain: intact`.

Until networking is set up, the director can reach the app through an SSH tunnel from their own computer:

```bash
ssh -L 8080:127.0.0.1:8080 <user>@<server>
```

Then they open http://localhost:8080 and sign in.

## 7. Backups and restore

**Back up** (database + every project file, with checksums; the app keeps running):

```bash
deploy/backup.sh
```

It writes `PM_BACKUP_DIR/<UTC time>/` with `db.dump`, `data.tgz`, `audit.txt`, `info.txt` and `SHA256SUMS`, and
keeps the newest 14 (set `PM_BACKUP_KEEP` in `.env` to change that). For a perfectly consistent copy, add
`--stop-app`: api and web stop for the few seconds it takes and start again by themselves.

**Schedule it** daily. Run `crontab -e` and add this line, with your real path:

```
17 3 * * * cd /path/to/master-pm && deploy/backup.sh >> backups/backup.log 2>&1
```

**Copy backups off this machine** (another disk or host). They contain every document and the database,
including the director's password hash, so keep them private.

**Restore** into a fresh install: the same steps 2–4 on the new machine (a new `.env` is fine). Copy the backup
folder over, then run:

```bash
deploy/restore.sh backups/<UTC time>
```

It checks the checksums (a damaged backup changes nothing), restores the database and files, fixes file ownership,
starts everything and verifies the audit hash chain. The last lines should read `audit chain: intact` and
`owner: <name>`. The director signs in with the password they had when the backup was made.

To overwrite an install that already has data (for example, rolling back), add `--force` as the last argument.
This replaces its data with the backup's.

**Test a restore** every few months, on a spare machine or a second checkout pointed at empty folders.

## 7b. Outbound kill switch, uploads and the brain's reading limits

- **Kill switch.** The director can stop every outbound call (Claude and any connector) with one click: **Block
  outbound** in the top bar. A red banner then shows on every screen until **Allow outbound again** is clicked, and
  both moments are recorded in the audit log. Dry runs keep working. The block survives restarts.
  To lock it off from the server side, set `PM_ALLOW_OUTBOUND=false` in `.env` and run `docker compose up -d`.
  The UI then cannot switch it back on.
- **Upload size.** `PM_MAX_UPLOAD_MB` (default 200) caps each asset file. nginx and the api both enforce it.
  Uploads stream straight to `PM_DATA_DIR/projects/<id>/assets/<asset>/`, so memory use stays flat even for
  multi-GB files. Make sure the disk has room: the api refuses an upload that would leave under 100 MB free.
- **Brain excerpts.** When the director has turned the brain on, each Co-PM turn includes up to `PM_RETRIEVAL_K`
  document excerpts (default 6, never more than 12) totalling at most `PM_RETRIEVAL_MAX_CHARS` characters
  (default 6000, about 1,500 tokens; never more than 20000). Every turn's "Why" shows exactly which excerpts were sent.

## 8. Networking (to be decided: pick one)

Until then, the app listens on `127.0.0.1` only. Whichever option is chosen:

- Set `PM_PUBLIC_URL` to the exact address people will use (scheme, host and port). Sign-in refuses others.
- Never publish port 8080 to the internet without TLS in front.
- Run `docker compose up -d` again after changing `.env`.

**A. Tailscale (simplest for a private team).**
1. Install Tailscale on the host and run `tailscale up`.
2. In `.env`, set `PM_BIND_ADDR` to the host's Tailscale IP (`tailscale ip -4`).
3. Set `PM_PUBLIC_URL=http://<tailscale-name>:8080`.

Only devices on your tailnet can reach it. For HTTPS, `tailscale serve` can front `127.0.0.1:8080` instead. Then
keep `PM_BIND_ADDR=127.0.0.1` and set `PM_PUBLIC_URL` to the `https://…ts.net` address.

**B. Reverse proxy with TLS (Caddy or nginx on the host, own domain).**
1. Keep `PM_BIND_ADDR=127.0.0.1`.
2. Point the proxy at `http://127.0.0.1:8080`.
3. Set `PM_PUBLIC_URL=https://<domain>`. The sign-in cookie becomes `Secure` automatically over HTTPS.

The web container records the connecting address of whatever talks to it. Behind a host proxy, approvals and the
audit log would show the proxy's IP until the web container is told to trust it (`set_real_ip_from`). That's a
small change, to be made when this option is chosen.

**C. Cloudflare Tunnel.**
1. Run `cloudflared` on the host with a tunnel to `http://127.0.0.1:8080`.
2. Keep `PM_BIND_ADDR=127.0.0.1`.
3. Set `PM_PUBLIC_URL=https://<hostname>`.

Put Cloudflare Access in front so only the director can reach the sign-in page. The token goes in `.env` as
`CLOUDFLARE_TUNNEL_TOKEN` if it is later run as a container.

## 9. GPU worker (later)

Not part of the stack yet. When the server's GPU is confirmed:
1. Install the NVIDIA driver and the NVIDIA Container Toolkit:
   https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html
2. Check that Docker can see the GPU:

   ```bash
   docker run --rm --gpus all ubuntu nvidia-smi
   ```

   It should list the GPU.

The worker service will then be added behind a `gpu` Compose profile, using `PM_GPU_DEVICES` in `.env`.

## 10. Upgrades

```bash
deploy/backup.sh
```

```bash
git pull
```

```bash
docker compose up -d --build
```

Database migrations run automatically when the api starts. Then repeat §6. To roll back, check out the previous
version and use `deploy/restore.sh <backup> --force`.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `Set POSTGRES_PASSWORD in .env` | Step 3 was skipped: `.env` is missing or has no password. |
| `api` not healthy | `docker compose logs api --tail 50`. Common causes: a database password mismatch (next row), or permissions (row after). |
| Changed `POSTGRES_PASSWORD` after the first start and now the api can't connect | Postgres keeps the password it was created with. Either put the old one back, or change it inside the database too: `docker compose exec db psql -U pm -c "ALTER USER pm PASSWORD '<new>'"`, then `docker compose up -d`. |
| `Permission denied` under `/data` | `init-data` sets ownership on every start; run `docker compose up -d` again. If `PM_DATA_DIR` is on a network share that ignores `chown`, use a local disk. |
| Port 8080 already in use | Set `PM_HTTP_PORT` in `.env` and update `PM_PUBLIC_URL` to match. |
| Sign-in says `Requests from … are not allowed` | `PM_PUBLIC_URL` doesn't match the address in the browser (§8). |
| `docker: permission denied … docker.sock` | Add your user to the `docker` group (then log out and in), or use `sudo`. |

Logs:

```bash
docker compose logs -f --tail 100
```

To stop everything (data is kept):

```bash
docker compose down
```

## 12. Security checklist

- [ ] `.env` is `chmod 600` and never copied into git, tickets or chat.
- [ ] `PM_BIND_ADDR` is `127.0.0.1` (or a Tailscale IP) and never `0.0.0.0` without TLS in front.
- [ ] The director created their own password (step 5); nobody else knows it.
- [ ] Backups run daily, are copied off the machine, and a restore has been tested.
- [ ] You know where **Block outbound** is, and that `PM_ALLOW_OUTBOUND=false` locks it off server-side.
- [ ] `docker compose exec api python -m app.cli audit-verify` reports `intact`.
- [ ] The host gets OS security updates; Docker images are refreshed with `docker compose up -d --build --pull always` during upgrades.
