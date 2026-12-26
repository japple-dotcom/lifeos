# Life OS on an always-on server (v0.24)

**Live since 8 Dec 2026:** Google Cloud free tier, project `life-os-server` ("Life OS server", moved there on 9 Dec), instance
`lifeos-server` (e2-micro, us-east1-c, Debian 13, 30 GB standard disk, daily snapshot schedule, deletion protection),
installed by the startup script below. Cloudflare tunnel `lifeos-server` (a41f917e-3c49-4bdc-b5b1-567630e07428), Workers
VPC service `lifeos-server` (01a257d0-42cc-7721-a2a5-003c998b3c30), Worker binding `SERVER` next to `MAC`. Oracle's
sign-up failed, so the Oracle steps below are kept only as an alternative. The Google billing account started as a
90-day free trial: it must be upgraded to a full account (still free within the free tier) or Google deletes the server.
Serial port 1 in the console shows the install log (`== n/4` lines).
**Keep billing off the "LifeOS" project (gen-lang-client-0330644020):** it holds the Gemini API key and the Google sign-in
client, and linking a billing account moves Gemini off its free tier (every call then fails with 402 "prepayment credits
are depleted"). That's why the server has its own project. On 9 Dec the server's disk was copied across (image `lifeos-server-move`,
same tunnel token), then the old VM, image and snapshot were deleted and billing taken off LifeOS: Gemini is free tier again.

So Life OS keeps working when the Mac is off. The server runs all of Life OS; the phones keep the same address
(`https://lifeos.joes-house.workers.dev`) and stay signed in. Free: Oracle Cloud's Always Free Ampere server in
London, plus the same free Cloudflare Worker.

```
phone ──https──> Worker "lifeos" ──SERVER──> tunnel "lifeos-server" ──> Life OS on the server
                                 └─MAC (until the move, and for the move itself)──> tunnel "lifeos-mac" ──> the Mac
```

## What stays on the Mac
Only things that need to be in the house: a Google speaker with no Home Assistant (Cast needs the home network) and
Mac-only voices. Everything else (to-dos, Google, notifications, the radio on the phone, the wall display, Gemini
bridge) runs on the server.

## Steps

### 1. Joe: make the server (about 15 minutes, once)
1. Sign up at oracle.com/cloud/free. **Home region: UK South (London)** (it can't be changed later).
2. Upgrade the account to **Pay As You Go** (Billing > Upgrade). It still costs nothing within the Always Free
   limits, but free-only accounts have their servers stopped when they look idle (under 20% CPU, network and memory
   for 7 days, which Life OS always is) and often get "Out of host capacity". Add a budget alert of £1.
3. Create instance: image **Ubuntu 24.04**, shape **VM.Standard.A1.Flex**, 1 OCPU and 6 GB memory. No public IP
   needed. Paste the **Initialization script** Claude gives you (step 2) under Advanced options > Management.

### 2. Claude: the tunnel and the script
1. Cloudflare: create tunnel `lifeos-server`, take its token.
2. Give Joe the initialization script (it only runs the installer with the token):
   ```
   #!/bin/bash
   curl -fsSL https://raw.githubusercontent.com/japple-dotcom/lifeos/main/scripts/install-server.sh | \
     bash -s -- --tunnel-token <token> --source https://lifeos.joes-house.workers.dev
   ```
3. When the tunnel shows healthy: create the VPC service `lifeos-server` (tunnel `lifeos-server`, host localhost,
   port 8800), add it to the Worker as `SERVER` next to `MAC`, and redeploy. Until the move the Worker keeps using the
   Mac: a waiting server says `X-LifeOS-Waiting`, so reads go on to the Mac (v0.27: a fresh copy of the Worker tries
   the server first; a POST it meets there is answered "offline" once, and the phone sends it again).

### 3. Joe: press Move
Settings > Updates and this computer > **Move Life OS to a server** > **Yes, move Life OS to the server now**, on a
phone or the Mac, at the Cloudflare address. The Mac must be awake. It takes under a minute.

What happens:
1. The Mac keeps a full copy first: `~/Library/Application Support/Life OS/before-move-<date>/` (database, .env,
   settings, secrets, files).
2. The Mac makes a one-off code (60 minutes, 3 downloads, locked after 10 wrong tries) and the page hands it to the
   waiting server through the Worker (`/_server/move/pull`).
3. The server fetches everything from the Mac with that code (`/_mac/move/bundle`), encrypted with it, checks the
   database opens, puts it in place and tells the Mac (`/_mac/move/done`).
4. The Mac goes off duty: no background jobs, and it answers "moved" to everything, which the Worker treats as off.
   The server's Life OS starts, the Worker sees it and sends everything there.

## Going back (revert points)
- **Use the Mac again:** open Life OS on the Mac (menu bar icon, or http://localhost:8800). It shows "Life OS has
  moved" with **Use this computer again**. Press it, then stop the server (`sudo systemctl stop lifeos` or stop the
  instance in Oracle). Note: anything added on the server after the move is not on the Mac.
- **The Mac's data as it was just before the move:** the `before-move-<date>` folder (Settings > Backups can restore
  any backup; this folder is a plain copy).
- **Code:** release v0.23.8 (commit 5944356) is the last version without the move.
- **Worker:** version `27d5d81b-ddf4-47a9-8663-0c8865f52af9` is the front door before the move routes (Mac only).
  Roll back: Workers & Pages > lifeos > Deployments > that version > Rollback.

## Backups on the server
The Mac's backup folder and passphrase never travel. On the server: Settings > Backups, folder
`/var/lib/lifeos/backups`, and a new passphrase (write it down). That protects against mistakes, not against losing
the server; for that, keep the Mac's `before-move` copy and set a second backup when needed.

## Looking after it
- Updates arrive as on the Mac (Settings > Updates, or automatically overnight); new packages install themselves.
- Logs: `journalctl -u lifeos -f`. Install log: `/var/log/lifeos-install.log`. Re-running the installer is safe.
- Files: code `/opt/lifeos/current`, packages `/opt/lifeos/venv`, everything else `/var/lib/lifeos/home` (owned by the
  `lifeos` user, private). Life OS listens on 127.0.0.1 only; nothing is open to the internet.
