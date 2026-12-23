# Rented server (VPS) checklist

Work top to bottom. Each line points to the section of [DEPLOY.md](DEPLOY.md) with the commands. The
server owner holds all of it: the accounts, the bill, `.env`, the keys and every deploy. Never paste a key or password into this file.

## What it costs

**The choice: one Hetzner Cloud server in Helsinki, plus Backblaze B2 for backups.** Checked 22 December 2026, before tax:

| Item | Per month |
|---|---|
| Hetzner CPX32, Helsinki: 4 vCPU, 8 GB RAM, 160 GB disk | €29.99 |
| Public IPv4 address | €0.50 |
| **Server total** | **€30.49** |
| Backblaze B2 backups: first 10 GB free, then $6.95 per TB | $0 at first, about $2 with 10 GB of project files |

**Cheaper if you can get it:** the CX33 (also 4 vCPU and 8 GB, with an 80 GB disk) is €8.49, or €8.99 with IPv4. It
was sold out when checked. If the console offers it in Helsinki, take it. Its disk fits about 20 GB of project files.

**Confirm the price in Hetzner's console before ordering.** Prices rose sharply in 2026. The Helsinki CPX32 price comes
from two price trackers; Hetzner's own June list says €35.49 for Germany and Finland.

Why these:

- **No separate volume.** The server's disk is included, bigger than the 100 GB volume first considered, and skips
  the formatting and mounting steps. Storage can be added later.
- **Backblaze rather than Hetzner's own storage.** It is cheapest while the backups are small (Hetzner Storage Box about
  €3.20, Hetzner Object Storage €6.49), and it survives a problem with the Hetzner account.
- **Hetzner's server backups are off.** They add 20% (about €6) and would not survive the account being closed.

Sources: [Hetzner price list, June 2026](https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/),
[CloudTally](https://cloudtally.eu/hetzner-cloud-prices), [TrackVPS](https://trackvps.com/hetzner-cloud-pricing),
[Storage Box (CloudTier)](https://cloudtier.io/storage/hetzner/hetzner-storage-box-bx11/),
[Hetzner Object Storage](https://www.hetzner.com/storage/object-storage/),
[Backblaze B2](https://www.backblaze.com/cloud-storage/pricing).

## 1. Accounts

- [ ] Hetzner account created, with two-factor sign-in and a billing alert if the provider offers one.
- [ ] Backblaze account created, with two-factor sign-in.
- [ ] Tailscale account ready, and Tailscale installed on your own computer and phone.
- [ ] Password manager ready for: the server user's password, database password, restic password, storage key, API keys.
- [ ] An SSH key on your computer (`ssh-keygen -t ed25519`). Only the `.pub` half ever leaves it.

## 2. Server (DEPLOY.md §1)

- [ ] CPX32 (or CX33) server created in Helsinki with Ubuntu 24.04 and your SSH public key.
- [ ] Provider firewall attached: inbound TCP 22 from your IP only, UDP 41641 from anywhere, nothing else.
- [ ] Logged in as `copm`, not root, and `sudo` works.
- [ ] Updates installed. Docker and Compose installed.

## 3. Storage and settings (§2, §3, §3b)

- [ ] Repository cloned to `~/master-pm`.
- [ ] `.env` created with a generated database password, and `chmod 600`.
- [ ] The `/srv/copm` folders created.
- [ ] The three `/srv/copm/…` paths and `PM_BACKUP_KEEP=1` are in `.env`.
- [ ] `PM_GPU_WORKER_TOKEN` is empty (no GPU worker at launch).

## 4. Start (§4 to §6)

- [ ] `docker compose up -d --build`, and `db`, `api` and `web` are healthy.
- [ ] Owner account created.
- [ ] `/health` says `ok`, and `audit-verify` says `intact`.

## 5. Private access (§8)

- [ ] Server joined to the tailnet, with **key expiry disabled** for it.
- [ ] MagicDNS and HTTPS certificates on.
- [ ] `PM_PUBLIC_URL`, `PM_TRUSTED_PROXIES` and `PM_COOKIE_SECURE` set, then `docker compose up -d`.
- [ ] `tailscale serve` running (never `funnel`), and sign-in works at `https://<vm>.<tailnet>.ts.net`.
- [ ] `/api/auth/me` shows your device's `100.x.y.z` address and `"https": true`.
- [ ] Tailscale SSH works in a **new** terminal. Only then: TCP 22 rule deleted and ufw on.
- [ ] From a phone with Tailscale off, the public IP answers nothing.

## 6. Backups (§7)

- [ ] Private bucket created, prior versions kept 7 days, and a key limited to that bucket.
- [ ] Restic password saved **off the server**.
- [ ] First off-site backup made by hand and visible in `restic snapshots`.
- [ ] Both cron lines added. The next morning, last night's snapshot is there.
- [ ] Restore tested from the off-site copy on a throwaway server, ending in `audit chain: intact`. Then delete that
      server so it stops billing.

## 7. Go live

- [ ] Reboot the server once. The app comes back by itself.
- [ ] The security checklist (§12) is all ticked.
- [ ] Real project files go in only after all of the above.

## Afterwards

- **Weekly:** the newest off-site snapshot is from last night, and `df -h /srv/copm` shows room.
- **Monthly:** upgrade (§10) and look at the bill.
- **Every few months:** test a restore.
- **Before project files reach 30 GB (15 GB on a CX33):** revisit the backup method (§7, "Know the limit").

## Pending: hosting partner

None of this blocks the VPS. It only matters if you go back to the partner's server
([DEPLOY.md, Appendix A](DEPLOY.md#appendix-a-partner-hosted-vm-with-truenas-pending)).

- [ ] PENDING: VM connection details.
- [ ] PENDING: whether the 500 GB is a block disk or an NFS share.
- [ ] PENDING: the partner's backup setup.
- [ ] PENDING: tell the partner whether their server is still needed.
