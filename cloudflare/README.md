# Life OS front door (Cloudflare, free plan)

One https address for every phone, with no Tailscale app:

```
phone ──https──> Cloudflare Worker "lifeos" (lifeos.<you>.workers.dev)
                      │  Workers VPC service "lifeos-mac" (http://localhost:8800)
                      ▼
                 Cloudflare Tunnel "lifeos-mac" ──> cloudflared on the home computer ──> Life OS
```

- Nothing is stored at Cloudflare and the Worker reads no household data. Life OS's own sign-in decides everything.
- `/local/*` and `/setup*` never go through (Life OS checks this as well: `localonly.is_local` is false for anything
  carrying `x-lifeos-via` / `cf-connecting-ip`).
- The Worker replaces any `X-Forwarded-*` the caller sent with the real address (Cloudflare's `CF-Connecting-IP`),
  so Life OS's wrong-key limit works per phone.
- Computer off, asleep or Life OS not running (a 5xx without Life OS's own `X-LifeOS` header, or no tunnel): `/app/*`
  is served from a copy of `web/` built into the Worker, and everything else gets `503` + `X-LifeOS-Offline: 1`,
  which the phone app treats like no connection (saved screens, outbox).
- Workers VPC is free on every Workers plan while in beta. The Worker uses the free plan's 100,000 requests a day.

## Set-up (once)

1. **Tunnel**: Workers > VPC > Tunnels > Create, name `lifeos-mac`, macOS. On the computer, install `cloudflared`
   and run the `sudo cloudflared service install <token>` command the dashboard shows (it starts with the computer).
   Workers VPC needs the tunnel to use QUIC (outbound UDP 7844), which home broadband allows.
2. **VPC service**: Workers > VPC > VPC Services > Create, name `lifeos-mac`, tunnel `lifeos-mac`, host `localhost`,
   HTTP port `8800`. Put its service ID in `wrangler.jsonc` (`vpc_services[0].service_id`).
3. **Deploy**: Workers Builds (Workers & Pages > Create > Import a repository > this repo, root directory
   `cloudflare`), so every push to main deploys; or `npx wrangler deploy` from this folder.
4. **Life OS**: Settings > Updates and this computer > Keys and addresses > Address for phones:
   `https://lifeos.<you>.workers.dev`, Save and restart. Add
   `https://lifeos.<you>.workers.dev/auth/google/callback` to the Google OAuth client's redirect URIs before connecting
   a Google account again (and the Spotify redirect for the radio).

## Moving to a server (v0.24)

With a second binding, `SERVER` (Workers VPC service `lifeos-server` over its own tunnel), the Worker sends everything
to the server once its `/health` answers as Life OS (checked every 30 s; 3 s timeout), and to the Mac until then. The
move uses three fixed routes: `POST /_server/move/pull` (to the waiting server), `GET /_mac/move/bundle` and
`POST /_mac/move/done` (to the Mac's `/api/move/*`, with the one-off move code). Every other `/_server/` and `/_mac/`
path is 404. A Mac that has moved answers `X-LifeOS-Moved`, which counts as "computer off". Runbook: `docs/server.md`.

Deployed now: only the `MAC` binding (the move routes answer "no server yet"). Before v0.24 the deployed version was
`27d5d81b-ddf4-47a9-8663-0c8865f52af9` (roll back to it in Deployments if ever needed).

Tests: `node --test cloudflare/test/*.test.mjs` (run in CI with the Python tests).
