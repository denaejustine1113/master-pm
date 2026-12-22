# Co-PM deployment runbook

For the person running the server. Follow it top to bottom; every step says what you should see.
A tick-list version with accounts, costs and the order of work is in [VPS_CHECKLIST.md](VPS_CHECKLIST.md).

**The target: a rented server (VPS)**

- **PM server:** an x86 VPS with Ubuntu Server 24.04 LTS, 4 vCPU, 16 GB RAM, 60 GB or more of system disk,
  Docker + Compose. Hetzner Cloud, DigitalOcean or similar. This guide calls it "the VM".
- **Storage:** a 500 GB block volume from the same provider, for project files, Postgres and the newest backup (§3b).
- **Off-site backups:** nightly, encrypted, to object storage at a *different* company (§7).
- **Access:** Tailscale only. `tailscale serve` on the VM gives `https://<vm>.<tailnet>.ts.net`. The VPS has a public
  IP, so its firewalls must block everything inbound from the internet except Tailscale's own UDP port (§8.5).
- **GPU: not active at launch.** `PM_GPU_WORKER_TOKEN` stays empty. A separate workstation on the same tailnet can be
  added later (§9). Co-PM works fully without it.

> **Pending (hosting partner):** the earlier plan ran this on a partner's Proxmox VM with TrueNAS storage. Nothing in
> the main steps depends on it any more. Those instructions are kept in [Appendix A](#appendix-a-partner-hosted-vm-with-truenas-pending),
> and every line there is pending the partner's confirmation.

**Who does what**

- **Server owner:** the VPS account and its bill, Docker, `.env` and every key, `git pull`, backups, networking,
  `create-owner`. Works over SSH.
- **Director:** the only Co-PM account. They choose its password (step 5) and make every approval in the app.
  The platform has no other account. On the rented server both roles can be the same person.

**What runs**

| Where | What | Runs as | Reachable from |
|---|---|---|---|
| VM, host | `tailscale serve`: HTTPS for `*.ts.net` | root (tailscaled) | your tailnet only |
| VM, `web` container | nginx serving the UI, proxying `/api` | uid 101 (non-root) | `127.0.0.1:8080` on the VM only |
| VM, `api` container | Python backend | uid `PM_UID` (10001, non-root) | only the `web` container |
| VM, `db` container | Postgres 16 | Postgres's own user | only the VM (`127.0.0.1:5432`) |
| VM, `init-data` | the api image, one-shot | root, only to fix data-folder ownership, then exits | — |
| GPU workstation | `gpu_worker/copm_worker.py` in front of ComfyUI (optional) | a normal user | the VM's Tailscale IP only |

No Co-PM port listens on the internet. The only way in is the tailnet.

```
browser (tailnet device) --HTTPS--> tailscale serve (VM) --> 127.0.0.1:8080 web/nginx --> api --> db
                                                                                        \--> GPU worker (optional, tailnet)
```

---

## 1. Prerequisites

**The server.** In the provider's console create an **x86** server (the images are untested on Arm) with Ubuntu 24.04,
4 vCPU and 16 GB RAM, in the region closest to you. Add your SSH **public** key while creating it, so there is never
a root password. Create a 500 GB volume in the **same region** and attach it, but don't let the provider format or
mount it; §3b does that.

**Provider firewall.** Create one in the provider's console and attach it to the server before anything else. For now
allow inbound **TCP 22 from your own IP address only** and **UDP 41641 from anywhere** (Tailscale). Leave outbound
open. The SSH rule goes away in §8.5.

**First login.** Some providers (Hetzner, DigitalOcean) give you `root`. Make a normal user with sudo and work as that
user from here on:

```bash
ssh root@<server-public-ip>
```

```bash
adduser copm && usermod -aG sudo copm && install -d -m 700 -o copm -g copm /home/copm/.ssh && install -m 600 -o copm -g copm /root/.ssh/authorized_keys /home/copm/.ssh/authorized_keys
```

`adduser` asks for a password: it is for `sudo` and the provider's web console. Keep it in your password manager.
Log out, then log in as `copm` and check that sudo works before going on:

```bash
ssh copm@<server-public-ip>
```

```bash
sudo apt update && sudo apt full-upgrade -y && sudo apt install -y git openssl jq restic unattended-upgrades
```

If `/var/run/reboot-required` exists afterwards, run `sudo reboot` and log in again.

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

Outbound internet is needed while building (Docker Hub, PyPI, npm) and for the nightly off-site backup. The running
app needs none unless the director turns on the optional brain.

## 2. Get the code

If the repository is private, give the server read-only access with a deploy key: run
`ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""`, add the contents of `~/.ssh/id_ed25519.pub` under the GitHub
repository's Settings → Deploy keys (leave "Allow write access" off), and clone
`git@github.com:denaejustine1113/master-pm.git` instead.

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

Choose where data lives. On the VPS use the paths from §3b; the defaults put everything inside this folder.

| Key | Default | What it holds |
|---|---|---|
| `PM_DATA_DIR` | `./data` | Project files: `projects/<id>/docs`, `assets`, … |
| `PM_PG_DIR` | `./pgdata` | Postgres data |
| `PM_BACKUP_DIR` | `./backups` | Backups (§7) |
| `PM_BACKUP_KEEP` | `14` | How many backups stay on the server. Use `1` on the VPS; older ones are kept off-site (§7). |
| `PM_UID` / `PM_GID` | `10001` | The api's user. Keep 10001. |
| `PM_BIND_ADDR` / `PM_HTTP_PORT` | `127.0.0.1` / `8080` | Where the web UI listens. Always localhost; Tailscale fronts it (§8). |
| `PM_PUBLIC_URL` | `http://localhost:8080` | The address people type in the browser. Sign-in checks it; set in §8. |
| `PM_TRUSTED_PROXIES` | empty | Set in §8 so logs record real client IPs. |
| `PM_GPU_WORKER_TOKEN` | empty | Leave empty at launch. Only for the optional GPU worker (§9). |

Then lock the file down. `.env` holds the database password; it is already excluded from git and from images.

```bash
chmod 600 .env
```

Do §3b (storage) next. §8 (Tailscale) comes after the app runs. §9 (GPU worker) is not part of the launch.

## 3b. Storage: the block volume

| What | Where | Why |
|---|---|---|
| Project files (`PM_DATA_DIR`) | `/mnt/copm/data` | Large (assets, renders). The volume can grow later. |
| Postgres (`PM_PG_DIR`) | `/mnt/copm/pgdata` | Small. Safe here because the volume is a block disk, not a network share. |
| Newest backup (`PM_BACKUP_DIR`) | `/mnt/copm/backups` | Quick rollback. The copies that protect you are off-site (§7). |

Everything that matters is on one volume, so a broken server can be replaced by attaching the volume to a new one.
Never put `PM_PG_DIR` on NFS, SMB or a mounted object-storage bucket: that is a classic way to corrupt Postgres.

**Find the volume.** It is the 500G disk with no partitions, no `FSTYPE` and no mount point:

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS,MODEL
```

**Format it. This erases the disk**, so check the name twice, and never do it to a volume that already holds Co-PM
data. Replace `<sdX>` with the name you found:

```bash
sudo mkfs.ext4 -L copm /dev/<sdX>
```

`mkfs` stops and asks if it finds an existing filesystem. Answer yes only if this is the brand-new volume and the
provider already formatted it. In any other case answer no and look again.

**Mount it**, with the empty mount point made immutable first. If the volume is ever missing, the app then refuses to
start instead of quietly writing to the system disk:

```bash
sudo mkdir -p /mnt/copm && sudo chattr +i /mnt/copm
```

```bash
echo "LABEL=copm /mnt/copm ext4 defaults,noatime,nofail 0 2" | sudo tee -a /etc/fstab
```

```bash
sudo systemctl daemon-reload && sudo mount -a && findmnt /mnt/copm && df -h /mnt/copm
```

You should see the volume's device and about 490G. (`nofail` lets the server boot, so you can still log in, if the
volume is missing.) Create the folders and make Docker wait for the volume at boot:

```bash
sudo mkdir -p /mnt/copm/data /mnt/copm/pgdata /mnt/copm/backups && sudo chown "$USER": /mnt/copm/backups && sudo chmod 700 /mnt/copm/backups
```

```bash
sudo mkdir -p /etc/systemd/system/docker.service.d && printf '[Unit]\nRequiresMountsFor=/mnt/copm\n' | sudo tee /etc/systemd/system/docker.service.d/copm-mounts.conf && sudo systemctl daemon-reload
```

Then in `.env`:

```
PM_DATA_DIR=/mnt/copm/data
PM_PG_DIR=/mnt/copm/pgdata
PM_BACKUP_DIR=/mnt/copm/backups
PM_BACKUP_KEEP=1
PM_UID=10001
PM_GID=10001
```

On every start the one-shot `init-data` step gives anything under `PM_DATA_DIR` to uid 10001, then proves that user can
write. `docker compose ps -a` shows it `Exited (0)`; if it exits with `1`, its log (`docker compose logs init-data`)
says why.

**Growing it later.** Enlarge the volume in the provider's console, then run `sudo resize2fs /dev/disk/by-label/copm`.
Volumes can grow but not shrink, so starting smaller than 500 GB and growing is the cheaper direction.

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

**Send it off-site.** A backup on the same volume does not survive a deleted volume, a closed account or a hacked
server. The provider's own server backups may not help either: Hetzner's, for one, leave out attached volumes. So each
night's backup also goes, encrypted by [restic](https://restic.readthedocs.io/), to object storage at a different
company. The example uses Backblaze B2; any S3-compatible storage works.

1. In Backblaze, create a **private** bucket. Under its Lifecycle Settings keep prior versions for 7 days, so a backup
   deleted by mistake can still be recovered.
2. Create an application key limited to that bucket, with read and write access. The secret is shown once.
3. On the VM, make the restic password and **copy it to your password manager, off this server**. Without it the
   backups cannot be opened by anyone, including you:

   ```bash
   (umask 077; openssl rand -base64 32 > ~/.copm-restic-password) && cat ~/.copm-restic-password
   ```

4. Create the settings file, then fill in the values from Backblaze. It holds keys, so it stays outside the repository:

   ```bash
   install -m 600 /dev/null ~/.copm-offsite.env && nano ~/.copm-offsite.env
   ```

   ```
   export AWS_ACCESS_KEY_ID=<keyID>
   export AWS_SECRET_ACCESS_KEY=<applicationKey>
   export RESTIC_REPOSITORY=s3:<bucket endpoint>/<bucket name>
   export RESTIC_PASSWORD_FILE=$HOME/.copm-restic-password
   ```

5. Set up the empty backup store, once:

   ```bash
   . ~/.copm-offsite.env && restic init
   ```

6. Send the first copy and look at it:

   ```bash
   . ~/.copm-offsite.env && restic backup --tag copm /mnt/copm/backups && restic snapshots
   ```

   You should see one snapshot of `/mnt/copm/backups`.

**Schedule both** nightly. Run `crontab -e` and add these two lines (server time, normally UTC; adjust the path if the
code isn't in `~/master-pm`). The first makes the backup and sends it; the second, on Sundays, thins out old copies and
checks the store:

```
17 3 * * * (cd ~/master-pm && deploy/backup.sh && . ~/.copm-offsite.env && restic backup --tag copm /mnt/copm/backups) >> ~/copm-backup.log 2>&1
17 6 * * 0 (. ~/.copm-offsite.env && restic forget --tag copm --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune && restic check) >> ~/copm-backup.log 2>&1
```

Nothing alerts you if a night fails. Once a week, check that the newest snapshot is from last night:

```bash
. ~/.copm-offsite.env && restic snapshots --latest 1
```

**Know the limit.** Every backup is a full compressed copy of the project files. While a new one is being made, the volume
holds the files plus two copies, and media barely compresses. A 500 GB volume therefore fits about 150 GB of project
files, not 500. Off-site, plan for about 30 full copies: the schedule above, plus up to a week of new and just-deleted
ones. Before project files pass 100 GB, change the backup to an incremental one or grow the volume.

Backups contain every document and the database, including the director's password hash. They do **not** contain
`.env`: keep its API keys in your password manager too.

**Fetch a backup from off-site** (skip this if the folder you want is still in `/mnt/copm/backups`). On a new server,
first recreate `~/.copm-offsite.env` and `~/.copm-restic-password` from your password manager:

```bash
. ~/.copm-offsite.env && restic snapshots && restic restore latest --target ~/copm-restore && ls ~/copm-restore/mnt/copm/backups
```

If the system disk is too small for it, use a folder on the volume as the target. To pick an older night, replace
`latest` with a snapshot ID from the list.

**Restore** into a fresh install: do steps 1 to 3b on the new machine (a new `.env` is fine) but **not** step 4, because
the restore starts the app itself. Build the images, then run the restore with the path of the backup folder, for
example `~/copm-restore/mnt/copm/backups/<UTC time>`:

```bash
docker compose build
```

```bash
deploy/restore.sh <backup folder>
```

It checks the checksums (a damaged backup changes nothing), restores the database and files, fixes file ownership,
starts everything and verifies the audit hash chain. The last lines should read `audit chain: intact` and
`owner: <name>`. The director signs in with the password they had when the backup was made.

To overwrite an install that already has data (for example, rolling back, or a new one you already started), add `--force` as the last argument.
This replaces its data with the backup's.

**Test a restore** before launch and every few months after. Rent a small server for an hour, restore the off-site copy
onto it, check the last lines, then delete it. Don't test in a second checkout on the live server: both would use the
same Compose project name.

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

Open the link it prints and approve the machine. (`--ssh` turns on Tailscale SSH, which becomes the only SSH way in
after §8.5.) In the admin console, open this machine's menu and choose **Disable key expiry**. Otherwise its login runs
out (after 180 days by default) and you lose access to both the app and SSH. In the Tailscale admin console, under **DNS**, turn on **MagicDNS** and **HTTPS Certificates**.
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

**8.5 Close the public door.** The VPS has a public IP, so this step is not optional. Do it in this order, so you
can't lock yourself out:

1. From your own computer, signed in to the tailnet, open a **new** terminal and check that Tailscale SSH works. Keep
   your existing session open meanwhile:

   ```bash
   ssh copm@copm
   ```

2. In the provider's firewall, delete the **TCP 22** rule. The only inbound rule left is **UDP 41641**, which carries
   Tailscale's encrypted traffic. (Tailscale still works without it, sometimes slower.)
3. Add the same rules on the VM as a second layer:

   ```bash
   sudo ufw default deny incoming && sudo ufw default allow outgoing && sudo ufw allow in on tailscale0 && sudo ufw allow 41641/udp && sudo ufw enable
   ```

4. From a device that is **not** on the tailnet (a phone on mobile data with Tailscale off), check that
   `http://<server-public-ip>`, `http://<server-public-ip>:8080` and `ssh copm@<server-public-ip>` all time out.

If you are ever locked out, use the provider's web console, or add the TCP 22 rule back for your own IP and run
`sudo ufw allow 22/tcp` from that console.

Docker-published ports bypass ufw, which is why every Co-PM port is bound to `127.0.0.1` and why the provider's
firewall matters. Keep both that way.

**8.6 Tailnet access control (recommended).** In the admin console's Access controls, tag the VM `tag:copm` (and,
if it is ever added, the GPU workstation `tag:gpu`), and allow only what's needed:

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

Merge this into your existing policy rather than replacing it, and keep a session open while you do: a mistake in the
`ssh` part blocks Tailscale SSH. Then repeat step 1 of §8.5.

**Future option, not active: Cloudflare Tunnel.** If Co-PM ever needs to be reached from outside the tailnet,
`cloudflared` on the VM can tunnel to `http://127.0.0.1:8080` with Cloudflare Access in front, and
`PM_PUBLIC_URL=https://<hostname>`. That would need its own trusted-proxy entry and a review first. Don't set it up
alongside Tailscale without one.

## 9. Optional: remote GPU worker over Tailscale

> **Not active at launch.** Skip this section and leave `PM_GPU_WORKER_TOKEN` empty. Come back when you want it.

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
| `Permission denied` under `/data`, or `init-data` exited with 1 | `docker compose logs init-data`. Is the volume mounted (`findmnt /mnt/copm`)? |
| Docker won't start after a reboot | The volume isn't mounted, and Docker waits for it on purpose (§3b). Check that it is attached in the provider's console, then `sudo mount -a && sudo systemctl start docker`. |
| The disk is full | `df -h` and `sudo du -xsh /mnt/copm/*`. Usually backups: see "Know the limit" (§7). |
| Off-site backup fails | `tail -50 ~/copm-backup.log`. Usual causes: a wrong or expired key, a wrong bucket endpoint, or a stale lock after a crash (`. ~/.copm-offsite.env && restic unlock`). |
| Can't reach the server at all | Is your own device on the tailnet? Did the VM's Tailscale key expire (§8.1)? Then use the provider's web console (§8.5). |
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
- [ ] The provider firewall allows inbound UDP 41641 only, ufw is on, and the public IP answers nothing (§8.5).
- [ ] The tailnet ACL is set (§8.6) and key expiry is off for the VM (§8.1).
- [ ] The VPS, Backblaze, Tailscale and GitHub accounts all use two-factor sign-in. Whoever controls the VPS account
      controls the server.
- [ ] `/mnt/copm` is the block volume, and its mount point is `chattr +i` underneath (§3b).
- [ ] GPU worker: `PM_GPU_WORKER_TOKEN` is empty at launch. If added later: bound to the workstation's Tailscale IP, allow-list = the VM only, 64-character token,
      firewall rule limited to the VM. `gpu-worker-check` reports `online`.
- [ ] The director created their own password (step 5); nobody else knows it.
- [ ] Backups run nightly, reach the off-site store, and a restore from off-site has been tested.
- [ ] The restic password, the storage key and `.env`'s API keys are in a password manager, not only on the server.
- [ ] You know where **Block outbound** is, and that `PM_ALLOW_OUTBOUND=false` locks it off server-side.
- [ ] `docker compose exec api python -m app.cli audit-verify` reports `intact`.
- [ ] The host gets OS security updates; Docker images are refreshed with `docker compose up -d --build --pull always` during upgrades.

## Appendix A: partner-hosted VM with TrueNAS (pending)

> **PENDING, not the current plan.** Kept in case the hosting partner's server is used after all. Every line below
> depends on the partner and is unconfirmed: the VM itself, whether the 500 GB is a block disk or an NFS share, and
> their backup setup. If it turns out to be a block disk, ignore this appendix and follow §3b.

**The VM (Proxmox).** Ubuntu Server 24.04 LTS, 4 vCPU (CPU type `host`), 16 GB RAM and a 60 GB disk (VirtIO SCSI,
Discard and SSD emulation on). Turn on the QEMU guest agent in the VM's Options, then inside the VM:

```bash
sudo apt install -y qemu-guest-agent nfs-common && sudo systemctl enable --now qemu-guest-agent
```

**What differs from the main guide:** files and backups go on TrueNAS NFS shares, Postgres stays on the VM's disk
(`/srv/copm/pgdata`), and the ufw rules also allow SSH from the LAN admin network
(`sudo ufw allow from <lan-admin-subnet> to any port 22 proto tcp`). The rest is the same.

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

If the NAS reboots, `hard` mounts wait for it and resume by themselves. If not: `sudo mount -a`, then
`docker compose up -d`.
