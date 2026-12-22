# Rented server (VPS) checklist

Work top to bottom. Each line points to the section of [DEPLOY.md](DEPLOY.md) with the commands. Everything here is
owned by Denae: the accounts, the bill, `.env`, the keys and every deploy. Never paste a key or password into this file.

## What it costs

Checked 22 December 2026, before tax. **Prices rose sharply in 2026, so confirm them in the provider's console before
ordering.** The Hetzner figures come from a third-party price tracker.

| Option (x86) | Server | 500 GB volume | Per month |
|---|---|---|---|
| Hetzner, Finland: CPX42, 8 vCPU / 16 GB | €58.99 | €28.60 | **about €88** |
| Hetzner, US: CCX23, 4 vCPU / 16 GB | €87.49 | €28.60 | **about €116** |
| DigitalOcean: Basic, 8 vCPU / 16 GB | $96 | $50 | **about $146** |
| Smaller start, Hetzner Finland: CPX32, 4 vCPU / 8 GB, 100 GB volume | €29.99 | €5.72 | **about €36** |

Add about €0.50 for Hetzner's public IPv4 address, and off-site backups at $6.95 per TB per month (Backblaze B2, first
10 GB free). The schedule keeps about 30 full copies, so 10 GB of
project files costs about $2 a month and 100 GB about $21.

The smaller start is reasonable for one user, because the heavy work (the AI model, any GPU) runs elsewhere. Co-PM's
memory use has not been measured on 8 GB, though. Volumes can grow later but never shrink, and servers can be moved to a
bigger plan with a short shutdown.

Sources: [Hetzner prices (CloudTally)](https://cloudtally.eu/hetzner-cloud-prices),
[DigitalOcean Droplets](https://www.digitalocean.com/pricing/droplets),
[DigitalOcean volumes](https://docs.digitalocean.com/products/volumes/details/pricing/),
[Backblaze B2](https://www.backblaze.com/cloud-storage/pricing).

## 1. Accounts and decisions

- [ ] Choose the provider, region (closest to you) and size.
- [ ] VPS account created, with two-factor sign-in and a billing alert if the provider offers one.
- [ ] Object storage account at a **different** company, with two-factor sign-in.
- [ ] Tailscale account ready, and Tailscale installed on your own computer and phone.
- [ ] Password manager ready for: the server user's password, database password, restic password, storage key, API keys.
- [ ] An SSH key on your computer (`ssh-keygen -t ed25519`). Only the `.pub` half ever leaves it.

## 2. Server (DEPLOY.md §1)

- [ ] x86 server created with Ubuntu 24.04 and your SSH public key.
- [ ] Volume created in the same region and attached, **not** formatted by the provider.
- [ ] Provider firewall attached: inbound TCP 22 from your IP only, UDP 41641 from anywhere, nothing else.
- [ ] Logged in as `copm`, not root, and `sudo` works.
- [ ] Updates installed. Docker and Compose installed.

## 3. Storage and settings (§2, §3, §3b)

- [ ] Repository cloned to `~/master-pm`.
- [ ] `.env` created with a generated database password, and `chmod 600`.
- [ ] Volume formatted once, mounted at `/mnt/copm`, mount point immutable.
- [ ] The three `/mnt/copm/…` paths and `PM_BACKUP_KEEP=1` are in `.env`.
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

- **Weekly:** the newest off-site snapshot is from last night, and `df -h /mnt/copm` shows room.
- **Monthly:** upgrade (§10) and look at the bill.
- **Every few months:** test a restore.
- **Before project files reach 100 GB:** revisit the backup method (§7, "Know the limit").

## Pending: hosting partner

None of this blocks the VPS. It only matters if you go back to the partner's server
([DEPLOY.md, Appendix A](DEPLOY.md#appendix-a-partner-hosted-vm-with-truenas-pending)).

- [ ] PENDING: VM connection details.
- [ ] PENDING: whether the 500 GB is a block disk or an NFS share.
- [ ] PENDING: the partner's backup setup.
- [ ] PENDING: tell the partner whether their server is still needed.
