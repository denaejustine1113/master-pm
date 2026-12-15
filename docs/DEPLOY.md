# Co-PM deployment runbook

For the people running the server. Follow it top to bottom; every step says what you should see.

**The target (Phase E)**

- **PM VM:** Ubuntu Server 24.04 LTS on Proxmox VE. 4 vCPU, 16 GB RAM, 60 GB SSD system disk, Docker + Compose.
- **Storage:** a TrueNAS share (500 GB to 1 TB) for project files and backups. Postgres stays on the VM's disk (§3b).
- **Access:** Tailscale only. `tailscale serve` on the VM gives `https://<vm>.<tailnet>.ts.net`. No router ports open.
- **GPU (optional):** a separate workstation on the same tailnet (RTX 4070, ComfyUI) runs a small worker. Co-PM
  works fully when it is off, asleep or busy (§9).

**Who does what**

- **Server owner:** the VM, Docker, `.env`, `git pull`, backups, networking, `create-owner`. Works over SSH.
- **Director:** the only Co-PM account. They choose its password (step 5) and make every approval in the app.
  The server owner never needs that password, and the platform has no other account.

**What runs**

| Where | What | Runs as | Reachable from |
|---|---|---|---|
| VM, host | `tailscale serve`: HTTPS for `*.ts.net` | root (tailscaled) | your tailnet only |
| VM, `web` container | nginx serving the UI, proxying `/api` | uid 101 (non-root) | `127.0.0.1:8080` on the VM only |
| VM, `api` container | Python backend | uid `PM_UID` (10001, non-root) | only the `web` container |
| VM, `db` container | Postgres 16 | Postgres's own user | only the VM (`127.0.0.1:5432`) |
| VM, `init-data` | the api image, one-shot | root, only to fix data-folder ownership, then exits | — |
| GPU workstation | `gpu_worker/copm_worker.py` in front of ComfyUI (optional) | a normal user | the VM's Tailscale IP only |

Nothing listens on the LAN or the internet. The only way in is the tailnet.

```
browser (tailnet device) --HTTPS--> tailscale serve (VM) --> 127.0.0.1:8080 web/nginx --> api --> db
                                                                                        \--> GPU worker (optional, tailnet)
```

---

## 1. Prerequisites

**The VM (Proxmox).** Create it with Ubuntu Server 24.04 LTS, 4 vCPU (CPU type `host`), 16 GB RAM and a 60 GB disk
(VirtIO SCSI, Discard and SSD emulation on). Turn on the QEMU guest agent in the VM's Options and install it inside:

```bash
sudo apt update && sudo apt install -y qemu-guest-agent git openssl nfs-common jq && sudo systemctl enable --now qemu-guest-agent
```

**SSH.** The server owner works over SSH (key login). Either the LAN (`ssh <user>@<vm-lan-ip>`) or, once §8 is
done, Tailscale SSH (`sudo tailscale up --ssh`), which needs no open port at all.

**Docker Engine 24+ with the Compose plugin**, from Docker's own apt repository
(https://docs.docker.com/engine/install/ubuntu/):

```bash
sudo install -m 0755 -d /etc/apt/keyrings && sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc && sudo chmod a+r /etc/apt/keyrings/docker.asc
```

```bash
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
```

```bash
sudo apt update && sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

```bash
sudo usermod -aG docker $USER
```

Log out and back in, then check:

```bash
docker --version && docker compose version
```

You should see `Docker version 2x` and `Docker Compose version v2.x`.

Outbound internet is needed while building (Docker Hub, PyPI, npm). The running app needs none unless the
director turns on the optional brain.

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

Choose where data lives. On the Proxmox VM use the paths from §3b; the defaults put everything inside this folder.

| Key | Default | What it holds |
|---|---|---|
| `PM_DATA_DIR` | `./data` | Project files: `projects/<id>/docs`, `assets`, … |
| `PM_PG_DIR` | `./pgdata` | Postgres data |
| `PM_BACKUP_DIR` | `./backups` | Backups (§7) |
| `PM_UID` / `PM_GID` | `10001` | The api's user. Keep 10001 with the TrueNAS share (§3b). |
| `PM_BIND_ADDR` / `PM_HTTP_PORT` | `127.0.0.1` / `8080` | Where the web UI listens. Always localhost; Tailscale fronts it (§8). |
| `PM_PUBLIC_URL` | `http://localhost:8080` | The address people type in the browser. Sign-in checks it; set in §8. |
| `PM_TRUSTED_PROXIES` | empty | Set in §8 so logs record real client IPs. |
| `PM_GPU_WORKER_TOKEN` | empty | Only for the optional GPU worker (§9). |

Then lock the file down. `.env` holds the database password; it is already excluded from git and from images.

```bash
chmod 600 .env
```

Do §3b (storage) next. §8 (Tailscale) and §9 (GPU worker) come after the app runs.

## 3b. Storage: TrueNAS for files and backups, VM disk for Postgres

| What | Where | Why |
|---|---|---|
| Project files (`PM_DATA_DIR`) | TrueNAS NFS share, e.g. `/mnt/copm-nas/data` | Large (assets, renders); grows to 1 TB. |
| Backups (`PM_BACKUP_DIR`) | TrueNAS NFS share, e.g. `/mnt/copm-nas/backups` | Off the VM; TrueNAS snapshots them. |
| Postgres (`PM_PG_DIR`) | VM disk, `/srv/copm/pgdata` | Small (metadata only). See the note below. |

**Why not Postgres on the NAS share?** Postgres over NFS is a classic source of corruption after a network blip
or NAS reboot, and the Postgres image can't `chown` its folder on a root-squashed share. The database is small, it
is copied to the NAS every night by `deploy/backup.sh`, and TrueNAS snapshots those copies. If you want the live
database on TrueNAS anyway, give the VM an **iSCSI** zvol (a block disk), format it ext4 and mount it at
`/srv/copm`. Never use NFS or SMB for `PM_PG_DIR`.

**On TrueNAS** (web UI):

1. Credentials → Local Users: add user `copm` with **UID 10001**, and its group `copm` with **GID 10001**
   (no login, no home). The numbers must match `PM_UID` / `PM_GID`.
2. Datasets: create `copm/data` and `copm/backups` on your pool. For each: Edit Permissions → owner `copm`,
   group `copm`, mode `750` (Unix permissions).
3. Shares → NFS: add one share per dataset. Under **Networks/Hosts**, allow only the VM's LAN IP. Under Advanced,
   set **Mapall User** `copm` and **Mapall Group** `copm`. Every file the VM writes then belongs to 10001,
   whoever writes it (the api, `backup.sh` run by you, a restore), so there are no permission surprises.
4. Data Protection: add a periodic snapshot task for `copm` (for example hourly, keep 2 weeks).

**On the VM**, create the mount points and make them **immutable while unmounted**, so a missing mount can never
fill the VM's own disk silently (Docker would bind the empty folder; with `+i` the app refuses to start instead):

```bash
sudo mkdir -p /mnt/copm-nas/data /mnt/copm-nas/backups /srv/copm/pgdata && sudo chattr +i /mnt/copm-nas/data /mnt/copm-nas/backups
```

Add the mounts to `/etc/fstab` (`hard` = wait for the NAS instead of returning errors to the app):

```bash
echo "<truenas-ip>:/mnt/<pool>/copm/data /mnt/copm-nas/data nfs4 rw,hard,noatime,_netdev 0 0" | sudo tee -a /etc/fstab
```

```bash
echo "<truenas-ip>:/mnt/<pool>/copm/backups /mnt/copm-nas/backups nfs4 rw,hard,noatime,_netdev 0 0" | sudo tee -a /etc/fstab
```

```bash
sudo systemctl daemon-reload && sudo mount -a && df -h /mnt/copm-nas/data /mnt/copm-nas/backups
```

You should see both shares with the NAS's size. Make Docker wait for them at boot:

```bash
sudo mkdir -p /etc/systemd/system/docker.service.d && printf '[Unit]\nRequiresMountsFor=/mnt/copm-nas/data /mnt/copm-nas/backups\n' | sudo tee /etc/systemd/system/docker.service.d/copm-mounts.conf && sudo systemctl daemon-reload
```

Check that uid 10001 can write (with Mapall it always can):

```bash
sudo -u '#10001' touch /mnt/copm-nas/data/.probe && sudo rm /mnt/copm-nas/data/.probe && echo writable
```

Then in `.env`:

```
PM_DATA_DIR=/mnt/copm-nas/data
PM_BACKUP_DIR=/mnt/copm-nas/backups
PM_PG_DIR=/srv/copm/pgdata
PM_UID=10001
PM_GID=10001
```

On every start the one-shot `init-data` step fixes ownership of anything not yet owned by 10001 (skipping what it
isn't allowed to change on the share), then proves uid 10001 can write. `docker compose ps -a` shows it
`Exited (0)`; if it exits with `1`, its log (`docker compose logs init-data`) says which folder is wrong.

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

Until Tailscale is set up (§8), the app can be reached through an SSH tunnel from your own computer:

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

## 8. Networking: Tailscale HTTPS

The app keeps listening on `127.0.0.1:8080` only. `tailscale serve` on the VM terminates HTTPS with a real
certificate for `<vm>.<tailnet>.ts.net` and forwards to it. Only devices signed in to your tailnet can connect.
No router ports, no public DNS. Never use `tailscale funnel` here: that would publish the app to the internet.

**8.1 Join the VM to the tailnet**

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

```bash
sudo tailscale up --hostname=copm --ssh
```

Open the link it prints and approve the machine. (`--ssh` turns on Tailscale SSH; leave it out to keep using
plain SSH.) In the Tailscale admin console, under **DNS**, turn on **MagicDNS** and **HTTPS Certificates**.
Then get the VM's full name:

```bash
tailscale status --json | jq -r '.Self.DNSName' | sed 's/\.$//'
```

You should see something like `copm.tail1234.ts.net`. Write it down.

**8.2 Tell Co-PM its address and its proxy.** In `.env`:

```
PM_BIND_ADDR=127.0.0.1
PM_PUBLIC_URL=https://copm.tail1234.ts.net
PM_TRUSTED_PROXIES=172.30.231.1
PM_COOKIE_SECURE=true
```

- `PM_PUBLIC_URL`: exactly what the browser shows, `https://` and no port. Sign-in and every change check the
  request's origin against it.
- `PM_TRUSTED_PROXIES`: `tailscale serve` reaches nginx through the published port, so nginx sees it as the Compose
  network's gateway, `172.30.231.1` (the first address of `PM_DOCKER_SUBNET`). Trusting exactly that address lets
  nginx read the real client from `X-Forwarded-For` (right to left, so a browser can't forge it) and the scheme
  from `X-Forwarded-Proto`. Approvals, sessions, sign-in throttling and the audit log then record the device's
  Tailscale IP (`100.x.y.z`) instead of `127.0.0.1` or `172.30.231.1`. The web container refuses to start if this
  is set while `PM_BIND_ADDR` isn't `127.0.0.1`.
- `PM_COOKIE_SECURE=true`: the sign-in cookie is only ever sent over HTTPS. (`auto` also works: it follows the
  forwarded scheme.) HSTS is added automatically on HTTPS responses.

Apply it:

```bash
docker compose up -d
```

**8.3 Start the HTTPS front door** (it survives reboots):

```bash
sudo tailscale serve --bg http://127.0.0.1:8080
```

```bash
tailscale serve status
```

You should see `https://copm.tail1234.ts.net (tailnet only)` proxying to `http://127.0.0.1:8080`. To remove it
later: `sudo tailscale serve reset`.

**8.4 Verify** from a laptop or phone on the tailnet:

1. Open `https://copm.tail1234.ts.net`: a valid certificate and the sign-in page. The first visit can take a few
   seconds while the certificate is issued.
2. Sign in, then open `https://copm.tail1234.ts.net/api/auth/me`. You should see your device's Tailscale IP in
   `client_ip` (match it with `tailscale ip -4` on that device) and `"https": true`.
3. On the VM:

   ```bash
   docker compose logs web --tail 20 | grep via
   ```

   Lines read `100.x.y.z via 172.30.231.1`: the client, then the proxy it came through.
4. Approve anything in the app, then check the audit entry or the approval: it shows the same `100.x.y.z`.

If `client_ip` shows `172.30.231.1`, the proxy isn't trusted (check `PM_TRUSTED_PROXIES` against
`docker network inspect co-pm_default | grep Gateway`). The repository's `deploy/tests/proxy-e2e.sh` runs this
whole chain against real nginx in Docker.

**8.5 Firewall the VM** (inbound: SSH from your LAN admin network and everything on `tailscale0`; nothing else):

```bash
sudo ufw default deny incoming && sudo ufw default allow outgoing && sudo ufw allow in on tailscale0 && sudo ufw allow from <lan-admin-subnet> to any port 22 proto tcp && sudo ufw enable
```

Docker-published ports bypass ufw, which is why every Co-PM port is bound to `127.0.0.1`. Keep it that way.

**8.6 Tailnet access control (recommended).** In the admin console's Access controls, tag the VM `tag:copm` and the
GPU workstation `tag:gpu`, and allow only what's needed:

```json
{
  "tagOwners": { "tag:copm": ["autogroup:admin"], "tag:gpu": ["autogroup:admin"] },
  "grants": [
    { "src": ["autogroup:member"], "dst": ["tag:copm"], "ip": ["tcp:443"] },
    { "src": ["autogroup:admin"],  "dst": ["tag:copm"], "ip": ["tcp:22"] },
    { "src": ["tag:copm"],         "dst": ["tag:gpu"],  "ip": ["tcp:8765"] }
  ],
  "ssh": [{ "action": "check", "src": ["autogroup:admin"], "dst": ["tag:copm"], "users": ["autogroup:nonroot"] }]
}
```

Merge this into your existing policy rather than replacing it.

**Future option, not active: Cloudflare Tunnel.** If Co-PM ever needs to be reached from outside the tailnet,
`cloudflared` on the VM can tunnel to `http://127.0.0.1:8080` with Cloudflare Access in front, and
`PM_PUBLIC_URL=https://<hostname>`. That would need its own trusted-proxy entry and a review first. Don't set it up
alongside Tailscale without one.

## 9. Optional: remote GPU worker over Tailscale

The VM has no GPU. Heavy generation runs on the workstation (RTX 4070 12 GB, Ryzen 7 5800X3D, 80 GB RAM) through
a small worker in front of its ComfyUI. The worker is **optional and independent**:

| Workstation is… | Co-PM shows | What happens |
|---|---|---|
| on, idle | online · accepting jobs | Approved GPU jobs run. |
| rendering | busy · new jobs queue | Jobs queue in ComfyUI. |
| paused (`PAUSED` file), ComfyUI closed, or queue full | not accepting jobs | Execute is refused, **approval kept**. |
| asleep, off, off the tailnet | offline | Execute is refused, **approval kept**. |
| outbound blocked (kill switch) | outbound blocked · not contacted | Nothing is sent, not even a health check. |

Everything else (documents, plans, approvals, other connectors, the brain) is unaffected in every row. Health
checks time out after 2 to 4 seconds and are cached for 15 seconds, so an offline worker never slows the app.

**How a GPU job is controlled:** the worker is registered as a connector of kind `gpu_worker` with exactly one tool,
`submit_workflow`, classified `dispatch`. It can't be made read-only or auto-approved. A job therefore needs Gate
G1, the director's typed **YES** bound to the exact workflow, and outbound calls allowed. The adapter checks the
guard's permit and the kill switch before any network I/O, like every other connector. If the worker vanishes
between the check and the send, nothing was queued: the action goes back to approved with its approval unspent.
The worker queues each Co-PM action at most once.

**Authentication:** three layers. Tailscale ACLs (§8.6: only `tag:copm` may reach port 8765), the worker's
address allow-list (`COPM_WORKER_ALLOW_FROM` = the VM's Tailscale IP), and a 64-character shared token. On the VM
the token lives only in `.env` (the connector stores the variable's name, never the value). Traffic is encrypted
by Tailscale (WireGuard), which is why plain `http://` is accepted, but only to Tailscale addresses.

**9.1 On the VM: make the token**

```bash
openssl rand -hex 32
```

Put it in `.env` as `PM_GPU_WORKER_TOKEN=<value>`, then `docker compose up -d`. Note the VM's Tailscale IP:

```bash
tailscale ip -4
```

**9.2 On the workstation: Tailscale and ComfyUI.** Install Tailscale (https://tailscale.com/download), sign in to the
same tailnet, and note its IP (`tailscale ip -4`, or the Tailscale tray menu). Keep ComfyUI on its default
`127.0.0.1:8188`; it should not listen on the network itself.

**9.3 Install the worker.** Copy the repository's `gpu_worker/` folder to the workstation (or `git clone` the repo
there). Python 3.10+.

Windows (PowerShell, in the `gpu_worker` folder):

```powershell
py -3 -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt; Copy-Item .env.example .env
```

Linux:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && cp .env.example .env && chmod 600 .env
```

Edit `.env`:

```
COPM_WORKER_TOKEN=<the same value as PM_GPU_WORKER_TOKEN>
COPM_WORKER_BIND=<this workstation's Tailscale IP>
COPM_WORKER_PORT=8765
COPM_WORKER_ALLOW_FROM=<the VM's Tailscale IP>/32
COMFYUI_URL=http://127.0.0.1:8188
```

Run it once in the foreground to check:

```powershell
.\.venv\Scripts\python copm_worker.py
```

It should log `Uvicorn running on http://100.x.y.z:8765`.

**9.4 Run it as a service.**

- Windows: allow the port from the VM only, then register a startup task (run PowerShell as Administrator in the
  `gpu_worker` folder):

  ```powershell
  New-NetFirewallRule -DisplayName "Co-PM GPU worker" -Direction Inbound -Protocol TCP -LocalPort 8765 -RemoteAddress <VM-Tailscale-IP> -Action Allow
  ```

  ```powershell
  $a = New-ScheduledTaskAction -Execute "$PWD\.venv\Scripts\python.exe" -Argument "copm_worker.py" -WorkingDirectory "$PWD"; $t = New-ScheduledTaskTrigger -AtLogOn; $s = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit 0; Register-ScheduledTask -TaskName "Co-PM GPU worker" -Action $a -Trigger $t -Settings $s
  ```

  It starts at logon (when ComfyUI is usually started too) and restarts if it stops.
- Linux: edit `User` and the paths in `gpu_worker/copm-gpu-worker.service`, then:

  ```bash
  sudo cp copm-gpu-worker.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now copm-gpu-worker
  ```

**9.5 Verify from the VM**, with the same client, token and kill switch the app uses:

```bash
docker compose exec api python -m app.cli gpu-worker-check --url http://<workstation-Tailscale-IP>:8765
```

You should see `gpu worker: online`, a `gpu: NVIDIA GeForce RTX 4070 · …` line and the queue. Other answers:
`offline` (worker not running, workstation asleep, or the Tailscale ACL blocks it), `unauthorized` (token mismatch,
or `COPM_WORKER_ALLOW_FROM` isn't the VM's IP), `misconfigured` (`PM_GPU_WORKER_TOKEN` missing from `.env`),
`paused` (with the reason).

**9.6 Register it in the app.** The director opens Connectors → Register a connector → **GPU worker**, enters
`http://<workstation-Tailscale-IP>:8765` and leaves the token variable as `PM_GPU_WORKER_TOKEN`. The card shows live
availability and a **Check now** button. GPU jobs are proposed like any other action (by the Co-PM brain, or
`POST /api/projects/<id>/actions` with `tool: "submit_workflow"` and `params: {"workflow": <ComfyUI workflow
saved with "Export (API)">}`), then need the YES. After it runs, the action's result holds the worker's `job_id`;
`GET /api/projects/<id>/connectors/<connector-id>/jobs/<job_id>` shows its state and output file names.

**Pause it** (gaming, maintenance, your own renders): create an empty file named `PAUSED` in the `gpu_worker`
folder. Delete it to resume. **Stop it**: stop the task or service; Co-PM simply shows it offline.

What's not covered yet: WanGP has no stable job API (use ComfyUI's Wan nodes), and output files stay in ComfyUI's
`output/` folder rather than being copied into Co-PM's assets.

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

Database migrations run automatically when the api starts. Then repeat §6 and §8.4. To roll back, check out the
previous version and use `deploy/restore.sh <backup> --force`. `tailscale serve` needs nothing after an upgrade.

GPU worker: on the workstation, `git pull` (or copy the new `gpu_worker/` folder), then restart the task or
service. Old and new versions of the PM and the worker talk the same `/v1` protocol.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `Set POSTGRES_PASSWORD in .env` | Step 3 was skipped: `.env` is missing or has no password. |
| `api` not healthy | `docker compose logs api --tail 50`. Common causes: a database password mismatch (next row), or permissions (row after). |
| Changed `POSTGRES_PASSWORD` after the first start and now the api can't connect | Postgres keeps the password it was created with. Either put the old one back, or change it inside the database too: `docker compose exec db psql -U pm -c "ALTER USER pm PASSWORD '<new>'"`, then `docker compose up -d`. |
| `Permission denied` under `/data`, or `init-data` exited with 1 | `docker compose logs init-data`. On the NAS share: owner/group 10001 and Mapall `copm` (§3b). Is the share mounted (`df -h /mnt/copm-nas/data`)? |
| Everything stopped after a NAS reboot | `hard` mounts wait for the NAS and resume by themselves. If not: `sudo mount -a`, then `docker compose up -d`. |
| `https://…ts.net` doesn't load | `tailscale serve status` shows the proxy? `curl http://127.0.0.1:8080/health` on the VM works? Is the device signed in to the tailnet and allowed by the ACL (§8.6)? |
| Signed in, but every click says `Sign in to continue` | The cookie is Secure but the page was opened over `http://`. Use the `https://…ts.net` address. |
| Approvals or the audit log show `172.30.231.1` instead of `100.x.y.z` | `PM_TRUSTED_PROXIES` is empty or not the gateway: compare with the `Gateway` in `docker network inspect co-pm_default`, then `docker compose up -d` (§8.4). |
| `web` exits with `refusing to start: PM_TRUSTED_PROXIES is set …` | `PM_BIND_ADDR` must be `127.0.0.1` when proxies are trusted (§8.2). |
| Docker network clash (`Pool overlaps with other one on this address space`) | Set `PM_DOCKER_SUBNET` to a free `/24` and `PM_TRUSTED_PROXIES` to its `.1`. |
| GPU worker shows offline | Workstation asleep, worker not running, or ACL. From the VM: `tailscale ping <workstation-ip>`, then §9.5. Co-PM keeps working meanwhile. |
| GPU worker shows unauthorized | `PM_GPU_WORKER_TOKEN` ≠ `COPM_WORKER_TOKEN`, or `COPM_WORKER_ALLOW_FROM` isn't the VM's Tailscale IP. |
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
- [ ] `PM_BIND_ADDR` is `127.0.0.1`. The only way in is `tailscale serve` (tailnet only, never `funnel`).
- [ ] `/api/auth/me` from a tailnet device shows its `100.x.y.z` address and `"https": true` (§8.4).
- [ ] ufw allows inbound only on `tailscale0` and SSH from the LAN admin network (§8.5); the tailnet ACL is set (§8.6).
- [ ] The NAS shares are restricted to the VM's IP, snapshotted, and the mount points are `chattr +i` (§3b).
- [ ] GPU worker (if used): bound to the workstation's Tailscale IP, allow-list = the VM only, 64-character token,
      firewall rule limited to the VM. `gpu-worker-check` reports `online`.
- [ ] The director created their own password (step 5); nobody else knows it.
- [ ] Backups run daily, are copied off the machine, and a restore has been tested.
- [ ] You know where **Block outbound** is, and that `PM_ALLOW_OUTBOUND=false` locks it off server-side.
- [ ] `docker compose exec api python -m app.cli audit-verify` reports `intact`.
- [ ] The host gets OS security updates; Docker images are refreshed with `docker compose up -d --build --pull always` during upgrades.
