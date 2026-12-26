/* Service worker: makes Life OS installable and lets the app open at once, even on a weak signal. (app.js keeps its
   own copy of the last Today, to-dos, lists and dinners on a signed-in grown-up's phone; signing out clears it.)
   v0.27:
   - The app opens from the files saved on the phone straight away; it no longer waits for the network first.
   - A version is saved whole when this worker installs, and replaced whole by the next one, so the files on a phone
     always belong to one version. The server names CACHE after its version and a fingerprint of these files
     (lifeos/app.py), so any change to them makes phones fetch the new set; the number below is only a fallback.
   - The app's own files (APP) and the stand-alone pages (PAGES: kitchen display, kids' tablet, sheets, box labels)
     are saved at install, so each opens as itself with no connection (only the app itself opens at /app/).
   - Never saved: copies the Cloudflare front door sends while the server is off (marked x-lifeos-offline), redirects,
     error pages and addresses with a query (shared text, sign-in codes). If any app file comes back that way during
     an install, the install stops and the phone keeps the version it has. */
const CACHE = "lifeos-shell-v54";
const APP = ["index.html", "styles.css", "app.js", "shell.js", "more.js", "extra.js", "qrdraw.js", "next.js", "radio.js",
  "search.js", "manifest.webmanifest", "icons/icon-192.png", "icons/icon-512.png", "icons/icon-maskable-512.png",
  "icons/apple-touch-icon.png"];
const PAGES = ["wall.html", "wall.css", "wall.js", "kids.html", "kids.js", "sitter.html", "sitter.js", "sitter.css",
  "week.html", "week.js", "week.css", "pages.js", "box.html", "box.js", "labels.html", "labels.js", "guest.html",
  "guest.js", "sheets.css", "about.html"];
const FILES = [...APP, ...PAGES];
const SAVED_PATHS = new Set(FILES.map((f) => new URL(f, self.registration.scope).pathname));
const good = (res) => !!res && res.ok && !res.redirected && res.type === "basic" && !res.headers.get("x-lifeos-offline");

self.addEventListener("install", (e) => {
  e.waitUntil((async () => {
    const got = await Promise.all(FILES.map(async (f) => [f, await fetch(new Request(f, { cache: "reload" }))]));
    if (!got.every(([, res]) => good(res))) throw new Error("Life OS's files aren't available: keeping this version");
    const c = await caches.open(CACHE);
    await Promise.all(got.map(([f, res]) => c.put(f, res)));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || !url.pathname.startsWith("/app/")) return;
  if (url.pathname.endsWith("/sw.js")) return;  // the browser checks for a new worker itself
  e.respondWith((async () => {
    const c = await caches.open(CACHE);
    const nav = e.request.mode === "navigate";
    const page = url.pathname === "/app/" || url.pathname === "/app/index.html";
    // This version's saved files. A page's own query (?add=1, shared text, a box label's ?id=) is read by its script,
    // so a page opened with one is the same saved page; any other file with a query goes to the network.
    if ((nav && page) || (SAVED_PATHS.has(url.pathname) && (nav || !url.search))) {
      const saved = await c.match(page ? "index.html" : url.pathname);
      if (saved) return saved;
    }
    try {
      return await fetch(e.request);
    } catch {
      return Response.error();  // never another page in its place (the kitchen display isn't the phone app)
    }
  })());
});

// ---------- notifications ----------
self.addEventListener("push", (e) => {
  let data = {};
  try { data = e.data ? e.data.json() : {}; } catch { data = { body: e.data && e.data.text() }; }
  const actions = (data.actions || []).map((a) => ({ action: a.action, title: a.title }));
  e.waitUntil(self.registration.showNotification(data.title || "Life OS", {
    body: data.body || "",
    icon: "icons/icon-192.png",
    badge: "icons/icon-192.png",
    tag: data.tag || undefined,  // v0.27: a shared tag made each new notification silently replace the last one
    renotify: !!data.tag,
    requireInteraction: !!(data.actions && data.actions.length),
    actions,
    data: { url: data.url || "/app/#today", actions: data.actions || [] },
  }));
});

self.addEventListener("notificationclick", (e) => {
  const n = e.notification;
  n.close();
  const chosen = (n.data.actions || []).find((a) => a.action === e.action);
  if (chosen) {
    // Approve / Reject straight from the notification, then confirm with a second notification.
    e.waitUntil(fetch(chosen.url, { method: "POST" }).then((r) =>
      self.registration.showNotification(r.ok ? (e.action === "approve" ? "Approved" : "Rejected") : "That didn't work",
        { body: r.ok ? n.body.split("\n")[0] : "Open Life OS to try again.", icon: "icons/icon-192.png", tag: "lifeos-result" })
    ).catch(() => self.registration.showNotification("No connection", { body: "Open Life OS to try again.", tag: "lifeos-result" })));
    return;
  }
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) if (c.url.includes("/app/")) { c.navigate(n.data.url); return c.focus(); }
    return clients.openWindow(n.data.url);
  }));
});

// v0.27: when the phone renews its notification address, tell Life OS the new one (they used to stop arriving
// without anyone knowing)
self.addEventListener("pushsubscriptionchange", (e) => {
  e.waitUntil((async () => {
    const old = e.oldSubscription;
    const key = old && old.options && old.options.applicationServerKey;
    const sub = e.newSubscription || (key ? await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }) : null);
    if (!sub) return;
    await fetch("/api/push/subscribe", { method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(sub.toJSON()) });
  })().catch(() => {}));
});
