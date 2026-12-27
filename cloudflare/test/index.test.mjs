// node --test cloudflare/test/   (Node 20+: Request/Response are built in)
import assert from "node:assert/strict";
import { test } from "node:test";

import worker, { COMPUTER_OFF, resetServerState } from "../src/index.js";

const ORIGIN = "https://lifeos.example.workers.dev";

function mac(answer) {
  const seen = [];
  return { seen, fetch: async (req) => { seen.push(req); return typeof answer === "function" ? answer(req) : answer; } };
}
const lifeos = (body = "{}", init = {}) =>
  new Response(body, { status: 200, ...init, headers: { "x-lifeos": "0.23.0", ...(init.headers || {}) } });
const assets = { fetch: async (req) => new URL(req.url).pathname === "/app/"
  ? new Response("<!doctype html><title>Life OS</title>", { headers: { "content-type": "text/html" } })
  : new Response("nope", { status: 404 }) };

test("passes requests to Life OS on the computer, marked as coming from Cloudflare", async () => {
  const MAC = mac(lifeos('{"ok":true}'));
  const req = new Request(`${ORIGIN}/api/todos?sec=todo`, { method: "POST", body: '{"text":"milk"}',
    headers: { "cf-connecting-ip": "81.2.69.160", "x-forwarded-for": "127.0.0.1", "x-lifeos-via": "nope",
      "content-type": "application/json", cookie: "lifeos_session=abc" } });
  const res = await worker.fetch(req, { MAC });
  assert.equal(res.status, 200);
  const sent = MAC.seen[0];
  assert.equal(sent.url, "http://127.0.0.1:8800/api/todos?sec=todo");
  assert.equal(sent.method, "POST");
  assert.equal(await sent.text(), '{"text":"milk"}');
  assert.equal(sent.headers.get("x-forwarded-for"), "81.2.69.160"); // a made-up one is replaced
  assert.equal(sent.headers.get("x-forwarded-host"), "lifeos.example.workers.dev");
  assert.equal(sent.headers.get("x-forwarded-proto"), "https");
  assert.equal(sent.headers.get("x-lifeos-via"), "cloudflare");
  assert.equal(sent.headers.get("cookie"), "lifeos_session=abc"); // Life OS's own sign-in still decides
});

test("this-computer pages never go through", async () => {
  const MAC = mac(lifeos());
  for (const path of ["/local/key?t=1", "/setup", "/setup/save", "/LOCAL/key", "/%6Cocal/key", "/local%2Fkey",
    "//local/key", "/%73etup", "/Setup%2Fsave", "/%4C%4F%43%41%4C/key", "/setup%0a", "/local%0A", "/setup%0a?code=1"]) {
    const res = await worker.fetch(new Request(ORIGIN + path), { MAC });
    assert.equal(res.status, 403, path);
  }
  assert.equal(MAC.seen.length, 0);
});

test("the home address opens the app", async () => {
  const res = await worker.fetch(new Request(`${ORIGIN}/`), { MAC: mac(lifeos()) });
  assert.equal(res.status, 302);
  assert.equal(res.headers.get("location"), `${ORIGIN}/app/`);
});

test("computer off: the app still opens, everything else says so and is marked offline", async () => {
  const MAC = { fetch: async () => { throw new Error("no route to tunnel"); } };
  const page = await worker.fetch(new Request(`${ORIGIN}/app/`), { MAC, ASSETS: assets });
  assert.equal(page.status, 200);
  assert.equal(page.headers.get("x-lifeos-offline"), "1");
  assert.match(await page.text(), /Life OS/);
  const api = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, ASSETS: assets });
  assert.equal(api.status, 503);
  assert.equal(api.headers.get("x-lifeos-offline"), "1");
  assert.equal((await api.json()).detail, COMPUTER_OFF);
});

test("tunnel up but Life OS not running counts as off; Life OS's own errors pass through", async () => {
  const bad = await worker.fetch(new Request(`${ORIGIN}/health`), { MAC: mac(new Response("Bad gateway", { status: 502 })) });
  assert.equal(bad.status, 503);
  assert.equal(bad.headers.get("x-lifeos-offline"), "1");
  const own = await worker.fetch(new Request(`${ORIGIN}/api/todos`, { method: "POST", body: "{}" }),
    { MAC: mac(lifeos('{"detail":"Couldn\'t add that just now"}', { status: 503 })) });
  assert.equal(own.status, 503);
  assert.equal(own.headers.get("x-lifeos-offline"), null);
});

test("a redirect to Life OS's local address points at the Cloudflare address", async () => {
  const MAC = mac(lifeos("", { status: 303, headers: { location: "http://localhost:8800/app/#settings" } }));
  const res = await worker.fetch(new Request(`${ORIGIN}/auth/google/callback?code=x`), { MAC });
  assert.equal(res.status, 303);
  assert.equal(res.headers.get("location"), `${ORIGIN}/app/#settings`);
});

test("computer off with no built-in copy: the app's files come from the project on GitHub, nothing else does", async () => {
  const MAC = { fetch: async () => { throw new Error("tunnel down"); } };
  const asked = [];
  const SHELL_FETCH = async (u) => { asked.push(u); return new Response("console.log(1)"); };
  const js = await worker.fetch(new Request(`${ORIGIN}/app/app.js`), { MAC, SHELL_FETCH });
  assert.equal(js.status, 200);
  assert.equal(js.headers.get("content-type"), "text/javascript; charset=utf-8");
  assert.equal(js.headers.get("x-lifeos-offline"), "1");
  const home = await worker.fetch(new Request(`${ORIGIN}/app/`), { MAC, SHELL_FETCH });
  assert.equal(home.headers.get("content-type"), "text/html; charset=utf-8");
  for (const bad of ["/app/../.env", "/app/%2e%2e/secrets", "/app/data.db", "/app/x.py"]) {
    const r = await worker.fetch(new Request(ORIGIN + bad), { MAC, SHELL_FETCH });
    assert.notEqual(r.status, 200, bad);
  }
  assert.deepEqual(asked, ["https://raw.githubusercontent.com/japple-dotcom/lifeos/main/web/app.js",
    "https://raw.githubusercontent.com/japple-dotcom/lifeos/main/web/index.html"]);
});

// ---------- v0.24: moving to a server ----------
const waiting = () => new Response('{"waiting":true}', { headers: { "x-lifeos-waiting": "1" } });

test("until the server runs Life OS, everything still goes to the Mac", async () => {
  resetServerState();
  const MAC = mac(() => lifeos('{"from":"mac"}'));
  const SERVER = mac((req) => (new URL(req.url).pathname === "/health" ? waiting() : lifeos('{"from":"server"}')));
  const res = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal((await res.json()).from, "mac");
  assert.deepEqual(SERVER.seen.map((r) => new URL(r.url).pathname), ["/health"]); // only asked if it's ready
});

test("once the server runs Life OS, everything goes there and the Mac isn't asked", async () => {
  resetServerState();
  const MAC = mac(() => lifeos('{"from":"mac"}'));
  const SERVER = mac(() => lifeos('{"from":"server"}'));
  const a = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  const b = await worker.fetch(new Request(`${ORIGIN}/api/todos`, { method: "POST", body: "{}" }), { MAC, SERVER });
  assert.equal((await a.json()).from, "server");
  assert.equal((await b.json()).from, "server");
  assert.equal(MAC.seen.length, 0);
  assert.equal(SERVER.seen.filter((r) => new URL(r.url).pathname === "/health").length, 1); // remembered
});

test("a Mac Life OS has moved away from counts as off, never as an answer", async () => {
  resetServerState();
  const MAC = mac(new Response('{"detail":"moved"}', { status: 410, headers: { "x-lifeos-moved": "1" } }));
  const res = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC });
  assert.equal(res.status, 503);
  assert.equal(res.headers.get("x-lifeos-offline"), "1");
});

test("the move routes go to the right computer, and nothing else does", async () => {
  resetServerState();
  const MAC = mac(() => lifeos("bundle"));
  const SERVER = mac(() => lifeos('{"ok":true}'));
  const pull = await worker.fetch(new Request(`${ORIGIN}/_server/move/pull`, { method: "POST", body: '{"code":"X"}' }),
    { MAC, SERVER });
  assert.equal(pull.status, 200);
  assert.equal(SERVER.seen[0].url, "http://127.0.0.1:8800/api/move/pull");
  const bundle = await worker.fetch(new Request(`${ORIGIN}/_mac/move/bundle`, { headers: { "x-lifeos-move": "CODE" } }),
    { MAC, SERVER });
  assert.equal(await bundle.text(), "bundle");
  assert.equal(MAC.seen[0].url, "http://127.0.0.1:8800/api/move/bundle");
  assert.equal(MAC.seen[0].headers.get("x-lifeos-move"), "CODE");
  for (const [path, method] of [["/_mac/api/me", "GET"], ["/_mac/move/bundle", "POST"], ["/_server/api/me", "GET"],
    ["/_server/move/pull", "GET"]]) {
    const r = await worker.fetch(new Request(ORIGIN + path, { method }), { MAC, SERVER });
    assert.equal(r.status, 404, `${method} ${path}`);
  }
  const none = await worker.fetch(new Request(`${ORIGIN}/_server/move/pull`, { method: "POST", body: "{}" }), { MAC });
  assert.equal(none.status, 404); // no server connected yet
});

// ---------- v0.27: no /health question in front of requests while the server is fine ----------
test("a fresh front door sends requests straight to the server, without asking /health first", async () => {
  resetServerState({ ready: null, at: 0 });
  const MAC = mac(() => lifeos('{"from":"mac"}'));
  const SERVER = mac(() => lifeos('{"from":"server"}'));
  for (const path of ["/api/me", "/api/today", "/app/app.js"]) {
    const res = await worker.fetch(new Request(ORIGIN + path), { MAC, SERVER });
    assert.equal(res.status, 200, path);
  }
  assert.deepEqual(SERVER.seen.map((r) => new URL(r.url).pathname), ["/api/me", "/api/today", "/app/app.js"]);
  assert.equal(MAC.seen.length, 0);
});

test("a server that fails is asked /health before the next request, and used again once it's back", async () => {
  resetServerState({ ready: true, at: Date.now() - 3600_000 }); // fine an hour ago: no need to ask again
  let down = true;
  const MAC = mac(() => new Response('{"detail":"moved"}', { status: 410, headers: { "x-lifeos-moved": "1" } }));
  const SERVER = mac(() => { if (down) throw new Error("tunnel down"); return lifeos('{"from":"server"}'); });
  const off = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal(off.status, 503);
  assert.equal(off.headers.get("x-lifeos-offline"), "1");
  down = false;
  const back = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal((await back.json()).from, "server");
  assert.deepEqual(SERVER.seen.map((r) => new URL(r.url).pathname), ["/api/me", "/health", "/api/me"]);
  const again = await worker.fetch(new Request(`${ORIGIN}/api/todos`), { MAC, SERVER });
  assert.equal(again.status, 200);
  assert.equal(SERVER.seen.filter((r) => new URL(r.url).pathname === "/health").length, 1); // not asked again
});

test("a fresh front door meeting a server that isn't Life OS asks the Mac at once (a read) or says offline (a change)", async () => {
  resetServerState({ ready: null, at: 0 });
  const MAC = mac(() => lifeos('{"from":"mac"}'));
  const SERVER = mac(() => waiting());
  const first = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal((await first.json()).from, "mac"); // switched back to the Mac, or a move under way: still answered
  const next = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal((await next.json()).from, "mac");
  const later = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER });
  assert.equal((await later.json()).from, "mac");
  assert.deepEqual(SERVER.seen.map((r) => new URL(r.url).pathname), ["/api/me", "/health"]); // then 15 s on the Mac
  resetServerState({ ready: null, at: 0 });
  const add = await worker.fetch(new Request(`${ORIGIN}/api/todos`, { method: "POST", body: '{"text":"milk"}' }),
    { MAC, SERVER });
  assert.equal(add.status, 503); // its body was read: the phone keeps it and sends it again
  assert.equal(add.headers.get("x-lifeos-offline"), "1");
  assert.equal(MAC.seen.filter((r) => r.method === "POST").length, 0); // never sent twice
});

test("a stuck server is noticed in the background, and the requests after it are told offline at once", async () => {
  resetServerState({ ready: true, at: Date.now() - 60_000 }); // last answered a minute ago
  const later = [];
  const ctx = { waitUntil: (p) => later.push(p) };
  const MAC = mac(new Response('{"detail":"moved"}', { status: 410, headers: { "x-lifeos-moved": "1" } }));
  const SERVER = mac((req) => (new URL(req.url).pathname === "/health"
    ? Promise.reject(new Error("no answer")) : lifeos('{"from":"server"}')));
  const res = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER }, ctx);
  assert.equal((await res.json()).from, "server");
  assert.equal(later.length, 1);
  await Promise.all(later);
  const next = await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER }, ctx);
  assert.equal(next.status, 503);
  assert.equal(later.length, 1); // no second check while it's known to be down
  // a fresh copy of the front door checks too
  resetServerState({ ready: null, at: 0 });
  await worker.fetch(new Request(`${ORIGIN}/api/me`), { MAC, SERVER }, ctx);
  assert.equal(later.length, 2);
});
