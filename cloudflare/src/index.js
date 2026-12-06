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

// Headers a phone (or anyone) could send to pretend to be something else: always replaced here
const SPOOFABLE = ["x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded",
  "x-lifeos-via", "host"];

export const COMPUTER_OFF = "Can't reach Life OS: its computer is off, asleep or offline. What you add or tick is " +
  "kept on this phone and sent when it's back.";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/" || url.pathname === "/app") return Response.redirect(`${url.origin}/app/${url.search}`, 302);
    if (THIS_COMPUTER_ONLY.some((r) => r.test(url.pathname))) {
      return new Response("That page only opens on the computer Life OS runs on.", {
        status: 403, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" },
      });
    }
    const forward = toComputer(request, url);
    let res;
    try {
      res = await env.MAC.fetch(forward);
    } catch {
      return computerOff(request, env, url);
    }
    // Life OS marks its own answers (X-LifeOS). A server error without that mark came from the tunnel: Life OS
    // isn't running, or the computer can't be reached.
    if (res.status >= 500 && !res.headers.get("x-lifeos")) return computerOff(request, env, url);
    return fromComputer(res, url);
  },
};

export function toComputer(request, url) {
  const headers = new Headers(request.headers);
  for (const h of SPOOFABLE) headers.delete(h);
  headers.set("x-forwarded-for", request.headers.get("cf-connecting-ip") || "0.0.0.0");
  headers.set("x-forwarded-proto", "https");
  headers.set("x-forwarded-host", url.host);
  headers.set("x-lifeos-via", "cloudflare"); // never "this computer", whatever else the request says
  const hasBody = !["GET", "HEAD"].includes(request.method);
  return new Request(LIFEOS + url.pathname + url.search, {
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
