/* v0.24 Search: one button on every screen (the top bar, or Ctrl+K / Cmd+K) that finds where things are.
   The phone finds screens, parts of screens, settings and quick actions itself, from the page. /api/search finds the
   household's own things (to-dos, lists, renewals, dinners, documents, boxes, freezer...). A result opens the right
   screen, opens the right part, scrolls to it and puts the focus there. DOM built with el()/textContent only. */
(() => {
  const L = window.LifeOS;
  if (!L) return;
  const { $, el, api, openDialog, toast } = L;
  const Shell = window.LifeOSShell;
  const dialog = $("#search-dialog"), opener = $("#search-open"), input = $("#search-q");
  const out = $("#search-results"), status = $("#search-status");
  if (!dialog || !opener || !input) return;

  const SCREENS = ["today", "tasks", "lists", "home", "settings", "ask"];
  const PLACES_SHOWN = 6;
  // Quick actions: the same buttons the screens have
  const ACTIONS = [
    { title: "Add a job", detail: "Opens the Add box", button: "#fab-add", words: "new to-do task" },
    { title: "Brain dump", detail: "Type everything on your mind", button: "#today-dump", words: "ramble paste list" },
    { title: "Snap a letter", detail: "Photo of a school letter or bill", button: "#today-letter", words: "photo camera" },
    { title: "Radio", detail: "Music with breaks for the news and your day", button: "#today-radio", words: "spotify music" },
    { title: "Sunday agenda", detail: "The week ahead in one page", button: "#agenda-open", words: "week plan" },
  ];

  const norm = (t) => String(t || "").toLowerCase().replace(/['’-]/g, "");
  const words = (q) => norm(q).split(/[^\p{L}\p{N}£]+/u).filter(Boolean);
  function score(ws, title, ...rest) {
    const t = norm(title), r = norm(rest.join(" "));
    let n = 0;
    for (const w of ws) {
      if (t.startsWith(w) || t.includes(" " + w)) n += 3;
      else if (t.includes(w)) n += 2;
      else if (r.includes(w)) n += 1;
      else return 0;
    }
    return n;
  }
  const text = (node) => (node ? node.textContent.replace(/\s+/g, " ").trim() : "");

  // Every screen, every titled part of a screen and every opening section, read from the page itself
  function places() {
    const found = [], seen = new Set();
    const add = (p) => { const k = `${p.title}|${p.route}|${p.target || p.sec || ""}`; if (!seen.has(k)) { seen.add(k); found.push(p); } };
    for (const route of SCREENS) {
      const view = $("#view-" + route);
      if (!view) continue;
      const screen = text(view.querySelector("h1")) || route;
      add({ title: screen, detail: "Screen", route, words: "" });
      if (route === "tasks" || route === "lists") {
        view.querySelectorAll(".segmented button[data-sec]").forEach((b) =>
          add({ title: text(b), detail: `${screen} screen`, route, sec: b.dataset.sec, words: "" }));
      }
      view.querySelectorAll("h2[id]").forEach((h) => {
        if (h.closest(".notice")) return;                       // warnings come and go
        if (route === "today" && h.closest("[hidden]")) return; // so do most parts of Today
        const part = h.closest("section, .sec, .card") || h.parentElement;
        const hint = part ? [...part.querySelectorAll(".hint")].slice(0, 2).map(text).join(" ") : "";
        add({ title: text(h), detail: screen, route, target: h.id, words: hint });
      });
      view.querySelectorAll("details[id] > summary").forEach((sm) => {
        const d = sm.parentElement, part = d.closest("section");
        const heading = part ? text(part.querySelector("h2")) : "";
        add({ title: text(sm), detail: heading ? `${screen}, ${heading}` : screen, route, target: d.id,
          words: text(d.querySelector(".hint")) });
      });
    }
    for (const a of ACTIONS) if ($(a.button)) add({ ...a, route: "", detail: a.detail });
    return found;
  }

  // ---------- going there ----------
  const visible = (node) => !!node && node.getClientRects().length > 0;
  function nudge(node) {
    // A part of the To-do screen that's in another section: switch to it. A closed section: open it.
    const sec = node.closest("#view-tasks .sec, #view-lists .sec");
    if (sec && sec.hidden && !sec.classList.contains("feature")) {
      const b = document.querySelector(`.view .segmented button[data-sec="${sec.id.replace(/^sec-/, "")}"]`);
      if (b) b.click();
    }
    for (let d = node.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) d.open = true;
  }
  async function waitFor(id, ms = 5000) {
    const until = Date.now() + ms;
    while (Date.now() < until) {
      const node = document.getElementById(id);
      if (node) { nudge(node); if (visible(node)) return node; }
      await new Promise((r) => setTimeout(r, 150));
    }
    return null;
  }
  function land(node) {
    // v0.26: a part's own title is the page's title now: land on that
    const page = node.closest(".feature.current");
    if (page && node.tagName === "H2" && node === page.querySelector("h2")) node = $("#page-title");
    const focusable = node.tagName === "DETAILS" ? node.querySelector("summary") : node;
    if (focusable === node && !node.hasAttribute("tabindex")) node.setAttribute("tabindex", "-1");
    node.scrollIntoView({ block: "start" });
    focusable.focus({ preventScroll: true });
    node.classList.add("search-found");
    setTimeout(() => node.classList.remove("search-found"), 2500);
  }
  function hashGo(hash) {
    if (location.hash === hash) window.dispatchEvent(new HashChangeEvent("hashchange"));
    else location.hash = hash;
  }
  async function go(r) {
    dialog.close();
    if (r.button) { const b = $(r.button); if (b) b.click(); return; }
    if (r.href) {
      if (r.href.startsWith("#")) hashGo(r.href); else location.href = r.href;
      return;
    }
    // v0.26: each part of Home and Settings is its own page; Lists has its own tab
    const node0 = r.target ? document.getElementById(r.target) : null;
    if (r.sec) hashGo(["lists", "meals"].includes(r.sec) ? `#lists?sec=${r.sec}` : `#tasks?sec=${r.sec}`);
    else if (node0) hashGo(Shell.routeFor(node0));
    else hashGo("#" + r.route);
    if (!r.target) {
      await new Promise((res) => setTimeout(res, 50));
      const h1 = $("#pagebar").hidden ? $(`#view-${r.route} h1`) : $("#page-title");
      if (h1) { h1.setAttribute("tabindex", "-1"); h1.focus(); }
      return;
    }
    const node = await waitFor(r.target);
    if (node) land(node);
    else toast("That part isn't showing right now: it appears once it's set up or has something in it.");
  }

  // ---------- results ----------
  function hit(r) {
    return el("li", {}, el("button", { type: "button", class: "search-hit", onclick: () => go(r) },
      el("strong", { text: r.title }), r.detail ? el("span", { class: "meta", text: r.detail }) : null));
  }
  function group(label, items, more) {
    const id = "search-g-" + label.toLowerCase().replace(/[^a-z]+/g, "-");
    return el("section", { "aria-labelledby": id }, el("h3", { id, text: label }),
      el("ul", { class: "list compact", "aria-labelledby": id }, ...items.map(hit)),
      more ? el("p", { class: "meta", text: `and ${more} more: add another word to narrow it down` }) : null);
  }

  let seq = 0, timer = null;
  async function run(q) {
    const mine = ++seq;
    const ws = words(q);
    if (!ws.length || ws.join("").length < 2) { out.replaceChildren(); status.textContent = ""; return; }
    const local = places().map((p) => ({ ...p, n: score(ws, p.title, p.detail, p.words) })).filter((p) => p.n)
      .sort((a, b) => b.n - a.n);
    const parts = local.length ? [group("Screens and settings", local.slice(0, PLACES_SHOWN), Math.max(0, local.length - PLACES_SHOWN))] : [];
    // v0.26: the same box asks Life OS (first for a question, last for a word or two)
    const asked = q.trim();
    const ask = L.askNow && asked.length > 2 ? el("section", { "aria-labelledby": "search-g-ask" }, el("h3", { id: "search-g-ask", text: "Ask Life OS" }),
      el("ul", { class: "list compact", "aria-labelledby": "search-g-ask" }, el("li", {},
        el("button", { type: "button", class: "search-hit search-ask", onclick: () => { dialog.close(); L.askNow(asked); } },
          el("strong", { text: `Ask: “${asked}”` }), el("span", { class: "meta", text: "Life OS answers in Ask" }))))) : null;
    const askFirst = ws.length >= 3 || asked.includes("?");
    const withAsk = (groups) => (ask ? (askFirst ? [ask, ...groups] : [...groups, ask]) : groups);
    out.replaceChildren(...withAsk(parts));
    let data = { groups: [], count: 0 }, note = "";
    try {
      data = await api(`/api/search?q=${encodeURIComponent(q.trim().slice(0, 60))}`, { timeout: 15000 });
    } catch (e) {
      note = " Your own things can't be searched just now (Life OS can't be reached).";
    }
    if (mine !== seq) return; // a newer search has started
    out.replaceChildren(...withAsk([...parts, ...data.groups.map((g) => group(g.label, g.items, g.more))]));
    const total = Math.min(local.length, PLACES_SHOWN) + data.count;
    status.textContent = (total ? `${total} found for “${q.trim()}”.` : `Nothing found for “${q.trim()}”. Try a different word.`) + note;
  }

  function open() {
    if ($("#tabbar").hidden) return; // signed out
    openDialog(dialog, opener);
    input.focus();
    input.select();
    if (input.value.trim()) run(input.value);
  }
  opener.addEventListener("click", open);
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => run(input.value), 250); });
  $("#search-form").addEventListener("submit", (ev) => {  // Enter (or the keyboard's Search key): search now
    ev.preventDefault();
    clearTimeout(timer);
    run(input.value);
  });
  document.addEventListener("keydown", (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.key.toLowerCase() === "k" && !dialog.open) {
      ev.preventDefault();
      open();
    }
  });
})();
