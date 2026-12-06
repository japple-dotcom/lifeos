// node --test cloudflare/test/   (Node 20+: Request/Response are built in)
import assert from "node:assert/strict";
import { test } from "node:test";

import worker, { COMPUTER_OFF } from "../src/index.js";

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
  for (const path of ["/local/key?t=1", "/setup", "/setup/save", "/LOCAL/key"]) {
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
