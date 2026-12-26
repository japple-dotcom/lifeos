// Life OS front door (a Cloudflare Worker on the free plan).
//
// Every request goes to Life OS on the home computer through a Cloudflare Tunnel (Workers VPC), so phones need one
// https address and no Tailscale. This keeps nothing, reads none of the household's data and adds no powers: Life
// OS's own sign-in (household key, session cookie) decides everything, exactly as before.
//
// When the computer is off, asleep or offline, this answers for it: the phone app still opens (a copy of it is kept
// here), and every other request gets a short "computer is off" answer marked X-LifeOS-Offline, which the app treats
// like no connection: it shows its last saved screens and keeps adds and ticks until the computer is back.

const LIFEOS = "http://127.0.0.1:8800"; // Life OS as the home computer sees it (the VPC service's host and port)

// The phone app's own files, for when the computer is off and the Worker has no copy of its own (deployed without
// assets): the same files Life OS serves, read from the project on GitHub. App files only, never data.
const SHELL_SOURCE = "https://raw.githubusercontent.com/japple-dotcom/lifeos/main/web";
const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript; charset=utf-8", css: "text/css; charset=utf-8",
  webmanifest: "application/manifest+json", json: "application/json", png: "image/png", svg: "image/svg+xml" };

// Pages that only ever open on the computer itself (Life OS checks this too; this is a second lock)
const THIS_COMPUTER_ONLY = [/^\/local(\/|$)/i, /^\/setup(\/|$)/i];

// The path as Life OS will see it (v0.27): its web server decodes %xx once, so "/%6Cocal/key" and "/local%2Fkey" are
// "/local/key" there. Decoded byte by byte like Python's unquote, so a malformed one never throws.
export function plainPath(pathname) {
  return pathname.replace(/%([0-9a-f]{2})/gi, (_, hex) => String.fromCharCode(parseInt(hex, 16))).replace(/\/{2,}/g, "/");
}

// Headers a phone (or anyone) could send to pretend to be something else: always replaced here
const SPOOFABLE = ["x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded",
  "x-lifeos-via", "host"];

export const COMPUTER_OFF = "Can't reach Life OS: its computer is off, asleep or offline. What you add or tick is " +
  "kept on this phone and sent when it's back.";

// v0.24, moving to a server: with a SERVER binding (Life OS on an always-on server, its own tunnel), requests go to
// the server once it answers as Life OS, and to the Mac (MAC) until then. The move itself uses two fixed routes:
//   /_server/move/pull   -> the waiting server (scripts/movein.py), started from Settings on the Mac
//   /_mac/move/bundle|done -> the Mac's /api/move/*, which the server calls with the move code
// Nothing ever goes to both: once the server is running the Mac is off duty and answers "moved" (X-LifeOS-Moved),
// which counts as "computer off" here.
//
// v0.27: no /health question in front of requests any more while the server is fine. A fresh copy of this front
// door (Cloudflare starts them often for a quiet household) and one whose last answer from the server was Life OS
// send requests straight there, and the answer itself says whether it's Life OS. After a failure the next request
// asks /health first, and a server that isn't ready is asked again only every 15 s.
let serverState = { ready: null, at: 0 }; // ready: true, false, or null (this copy hasn't heard from it yet)
const NOT_READY_FOR_MS = 15000;

// After a failure or a move: ask /health before the next request. Tests pass a state of their own.
export function resetServerState(state = { ready: false, at: 0 }) { serverState = state; }

async function serverReady(env) {
  if (!env.SERVER) return false;
  if (serverState.ready !== false) return true;
  if (Date.now() - serverState.at < NOT_READY_FOR_MS) return false;
  let ready = false;
  try {
    const ask = env.SERVER.fetch(new Request(`${LIFEOS}/health`, { headers: { "x-lifeos-via": "cloudflare" } }));
    const late = new Promise((_, no) => setTimeout(() => no(new Error("slow")), 3000)); // never hold a phone up long
    const r = await Promise.race([ask, late]);
    ready = r.ok && !!r.headers.get("x-lifeos") && !r.headers.get("x-lifeos-waiting") && !r.headers.get("x-lifeos-moved");
  } catch { ready = false; }
  serverState = { ready, at: Date.now() };
  return ready;
}

const json = (status, body) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/" || url.pathname === "/app") return Response.redirect(`${url.origin}/app/${url.search}`, 302);
    if (THIS_COMPUTER_ONLY.some((r) => r.test(plainPath(url.pathname)))) {
      return new Response("That page only opens on the computer Life OS runs on.", {
        status: 403, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
      });
    }
    // ---- the move (v0.24) ----
    if (url.pathname.startsWith("/_server/")) {
      if (url.pathname !== "/_server/move/pull" || request.method !== "POST") return json(404, { detail: "Not here." });
      if (!env.SERVER) return json(404, { detail: "No server is connected to Life OS yet: set the server up first." });
      try {
        const res = await env.SERVER.fetch(toComputer(request, url, "/api/move/pull"));
        resetServerState(); // it may be Life OS from now on
        return res;
      } catch {
        return json(502, { detail: "The server isn't answering. Check it's switched on and set up, then try again." });
      }
    }
    if (url.pathname.startsWith("/_mac/")) {
      const allowed = { "/_mac/move/bundle": "GET", "/_mac/move/done": "POST" };
      if (allowed[url.pathname] !== request.method) return json(404, { detail: "Not here." });
      try {
        return await env.MAC.fetch(toComputer(request, url, url.pathname.replace("/_mac/", "/api/")));
      } catch {
        return json(502, { detail: "The old computer isn't answering: wake it up, then try again." });
      }
    }
    // ---- everything else: the server once it's running, otherwise the Mac ----
    const onServer = await serverReady(env);
    const backend = onServer ? env.SERVER : env.MAC;
    const forward = toComputer(request, url);
    let res;
    try {
      res = await backend.fetch(forward);
    } catch {
      if (onServer) resetServerState();
      return computerOff(request, env, url);
    }
    // Life OS marks its own answers (X-LifeOS). A server error without that mark came from the tunnel: Life OS
    // isn't running, or the computer can't be reached. A computer Life OS has moved away from counts as off too, and
    // so does a server still waiting for the move (it's never Life OS).
    if ((res.status >= 500 && !res.headers.get("x-lifeos")) || res.headers.get("x-lifeos-moved") ||
        res.headers.get("x-lifeos-waiting")) {
      if (onServer) resetServerState();
      return computerOff(request, env, url);
    }
    if (onServer && serverState.ready !== true) serverState = { ready: true, at: Date.now() };
    return fromComputer(res, url);
  },
};

export function toComputer(request, url, path = url.pathname) {
  const headers = new Headers(request.headers);
  for (const h of SPOOFABLE) headers.delete(h);
  headers.set("x-forwarded-for", request.headers.get("cf-connecting-ip") || "0.0.0.0");
  headers.set("x-forwarded-proto", "https");
  headers.set("x-forwarded-host", url.host);
  headers.set("x-lifeos-via", "cloudflare"); // never "this computer", whatever else the request says
  const hasBody = !["GET", "HEAD"].includes(request.method);
  return new Request(LIFEOS + path + url.search, {
    method: request.method, headers, body: hasBody ? request.body : undefined, redirect: "manual",
    ...(hasBody ? { duplex: "half" } : {}), // a streamed body (Node and newer runtimes ask for this)
  });
}

// Life OS sometimes answers with its own local address in a redirect: point that at this address instead.
const LOCAL_ADDRESS = /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?(?=\/|$)/i;

export function fromComputer(res, url) {
  const where = res.headers.get("location");
  if (!where || !LOCAL_ADDRESS.test(where)) return res;
  const out = new Response(res.body, res);
  out.headers.set("location", where.replace(LOCAL_ADDRESS, url.origin));
  return out;
}

export async function shellCopy(request, env, url) {
  if (env.ASSETS) {
    const copy = await env.ASSETS.fetch(new Request(url.origin + url.pathname, { headers: request.headers }));
    if (copy.ok) return copy;
  }
  const file = url.pathname.slice("/app/".length) || "index.html";
  const type = TYPES[file.split(".").pop().toLowerCase()];
  if (!type || !/^[a-z0-9_\-]+(\/[a-z0-9_\-]+)*\.[a-z]+$/i.test(file)) return null;
  const got = await (env.SHELL_FETCH || fetch)(`${SHELL_SOURCE}/${file}`, { cf: { cacheTtl: 3600, cacheEverything: true } });
  return got.ok ? new Response(got.body, { headers: { "content-type": type } }) : null;
}

export async function computerOff(request, env, url) {
  if (request.method === "GET" && url.pathname.startsWith("/app/")) {
    const copy = await shellCopy(request, env, url).catch(() => null);
    if (copy) {
      const out = new Response(copy.body, copy);
      out.headers.set("cache-control", "no-cache");
      out.headers.set("x-lifeos-offline", "1");
      return out;
    }
  }
  return new Response(JSON.stringify({ ok: false, offline: true, detail: COMPUTER_OFF }), {
    status: 503,
    headers: { "content-type": "application/json", "x-lifeos-offline": "1", "cache-control": "no-store",
      "retry-after": "30" },
  });
}
