# Rented server (VPS) checklist

Work top to bottom. Each line points to the section of [DEPLOY.md](DEPLOY.md) with the commands. The
server owner holds all of it: the accounts, the bill, `.env`, the keys and every deploy. Never paste a key or password into this file.

## What it costs

**The choice: an OVHcloud VPS-2 in the US, plus Backblaze B2 for backups. About $10 to $12 a month.** Checked 22 December
2026, in US dollars, before tax. Backups are $0 at first (10 GB free, then $6.95 per TB) and about $2 once there are
10 GB of project files.

| Option (all 8 GB RAM) | Server | Backups | Total per month |
|---|---|---|---|
| **OVHcloud VPS-2, Virginia or Oregon:** 4 vCPU, 75 GB disk | $10.00 | $0 to $2 | **$10 to $12** |
| Hetzner CPX32, Helsinki: 4 vCPU, 160 GB disk | $36.08 | $0 to $2 | $36 to $38 |
| DigitalOcean Basic, US: 4 vCPU, 160 GB disk | $48.00 | $0 to $2 | $48 to $50 |
| Hetzner CCX13, US: 2 dedicated vCPU, 80 GB disk | $51.58 | $0 to $2 | $52 to $54 |

The Hetzner figures include about $0.59 for the public IPv4 address. The OVHcloud price is month to month; paying for a
year brings it to $8.50.

**Confirm the price at checkout.** OVHcloud's own page shows the $8.50 yearly price; the $10 monthly price comes from two
trackers. The Hetzner figures come from a tracker dated November. DigitalOcean and Backblaze are from their own pages.

What you give up at this price: a smaller disk (about 20 GB of project files, and it can grow), and billing by the
month rather than the hour. OVHcloud includes a backup of the server's disk, but it stays with OVHcloud, so the Backblaze
copy is still needed.

Sources: [OVHcloud US](https://us.ovhcloud.com/vps/), [Kuraberu](https://kuraberu.app/vps/offer/ovh-vps-2027-model2),
[Best USA VPS](https://bestusavps.com/reviews/ovh/), [CloudTally (Hetzner)](https://cloudtally.eu/hetzner-cloud-prices),
[DigitalOcean](https://www.digitalocean.com/pricing/droplets), [Backblaze B2](https://www.backblaze.com/cloud-storage/pricing).

## 1. Accounts

- [ ] OVHcloud US account created, with two-factor sign-in.
- [ ] Backblaze account created, with two-factor sign-in.
- [ ] Tailscale account ready, and Tailscale installed on your own computer and phone.
- [ ] Password manager ready for: the server user's password, database password, restic password, storage key, API keys.

## 2. Server (DEPLOY.md §1)

- [ ] VPS-2 ordered with Ubuntu 24.04, month to month, in Virginia or Oregon.
- [ ] Temporary password replaced with a long random one.
- [ ] Logged in as `ubuntu`, not root, and `sudo` works.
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
- [ ] Tailscale SSH works in a **new** terminal. Only then: ufw on, with port 22 closed.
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
- **Before project files reach 15 GB:** revisit the backup method (§7, "Know the limit").

## Pending: hosting partner

None of this blocks the VPS. It only matters if you go back to the partner's server
([DEPLOY.md, Appendix A](DEPLOY.md#appendix-a-partner-hosted-vm-with-truenas-pending)).

- [ ] PENDING: VM connection details.
- [ ] PENDING: whether the 500 GB is a block disk or an NFS share.
- [ ] PENDING: the partner's backup setup.
- [ ] PENDING: tell the partner whether their server is still needed.
