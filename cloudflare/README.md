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
to the server. v0.27: no `/health` question in front of requests while the server is fine: a fresh copy of the Worker
and one whose last answer from the server was Life OS send requests straight there, and the answer itself decides.
When the server doesn't answer as Life OS, a request without a body goes to the Mac at once (a POST gets "offline",
and the phone sends it again), and the next request asks `/health` first (3 s limit; not ready = the Mac for 15 s).
After 30 s without an answer, `/health` is also asked in the background (8 s limit), so a stuck server is noticed.
The this-computer lock (`/local`, `/setup`) is tested on the path decoded as Life OS decodes it (`plainPath`). The
move uses three fixed routes: `POST /_server/move/pull` (to the waiting server), `GET /_mac/move/bundle` and
`POST /_mac/move/done` (to the Mac's `/api/move/*`, with the one-off move code). Every other `/_server/` and `/_mac/`
path is 404. A Mac that has moved answers `X-LifeOS-Moved`, which counts as "computer off". Runbook: `docs/server.md`.

Deployed: both bindings, `MAC` and `SERVER`: version `51166ef1-eeaf-46c2-85bb-658ac8929c91` (v0.27 code, 27 Dec 2026);
the one before it is `ccff38bd-8ae4-4c7b-9401-64a97d23ddff` (v0.24 code, both bindings). Redeploy with BOTH bindings: one without `SERVER` sends everything to the Mac, which is off duty, so every
phone shows "offline". Before v0.24 the deployed version was `27d5d81b-ddf4-47a9-8663-0c8865f52af9`.

Tests: `node --test cloudflare/test/*.test.mjs` (run in CI with the Python tests).
