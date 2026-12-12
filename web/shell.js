/* v0.26 app shell: Android-style navigation (Material 3 Expressive patterns).
   - Four tabs (Today, To-do, Lists, Home), a "Search or ask" bar and the person's initial (Settings) at the top.
   - Home is a few tiles; each opens a short list; each item opens its own page. Settings is a short list of pages.
   - A page is one existing part of a screen shown on its own (#page/<id>), with a back arrow. Nothing is moved or
     rebuilt: each part keeps its own code, and its `hidden` stays its own (a part with nothing in it isn't listed).
   app.js calls LifeOSShell.apply() from show(); search.js asks routeFor() where a part of a screen lives.
   DOM built with el()/textContent only. */
(() => {
  "use strict";
  const $ = (sel) => document.querySelector(sel);
  const el = (tag, attrs = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c);
    return node;
  };
  const NS = "http://www.w3.org/2000/svg";
  const ICONS = {
    house: ["M3 11.5 12 4l9 7.5", "M5.5 10v9.5h13V10", "M10 19.5v-5h4v5"],
    family: ["M8 10.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z", "M16.5 11a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z", "M3 19.5c.5-3.3 2.4-5.5 5-5.5s4.5 2.2 5 5.5", "M13.5 15.3c.8-.9 1.8-1.3 3-1.3 2.2 0 3.7 1.8 4 5.5"],
    money: ["M3.5 7.5h17v10h-17z", "M12 15a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z", "M6.5 10.5v2M17.5 12.5v2"],
    plans: ["M4 5.5h16v14H4z", "M4 9.5h16", "M8.5 3.5v4M15.5 3.5v4", "m9 14.5 2 2 4-4"],
    info: ["M5 4.5h10.5l3.5 3.5v11.5H5z", "M15 4.5V8h4", "M8.5 12h7M8.5 15.5h7"],
    chevron: ["m9.5 6 6 6-6 6"],
  };
  function icon(name) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
    for (const d of ICONS[name] || []) { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.append(p); }
    return s;
  }

  // ---------- what goes where ----------
  // An item is the id of a part of a screen (it becomes #page/<id>) or a link somewhere else.
  const HOME_GROUPS = [
    { id: "house", title: "House", icon: "house", blurb: "Bins, cleaning, energy, repairs",
      items: [
        ["leaving-block", "Anything open, on or unlocked before you go"],
        ["bins-block", "Which bins go out, and when"],
        ["clean-block", "Who does which job this week"],
        ["energy-block", "Cheapest hours to run the machines"],
        ["report-block", "Energy used this week"],
        ["seasonal-block", "Jobs for this time of year"],
        ["garden-block", "Frost, watering and this month's jobs"],
        ["broken-block", "Warranty, refunds and repairs"],
        ["status-block", "Lights, heating and devices"],
      ] },
    { id: "family", title: "Family", icon: "family", blurb: "Chores, homework, kit, presents",
      items: [
        ["kids-block", "Tick chores, pay out pocket money"],
        ["study-block", "Reading log, homework and stars"],
        ["routines-block", "Morning and bedtime steps"],
        ["kit-block", "PE, swimming and lunch days"],
        ["gifts-block", "Likes, sizes and present ideas"],
        ["sitter-block", "The sheet for babysitters"],
      ] },
    { id: "money", title: "Money", icon: "money", blurb: "Bills, renewals, meters",
      items: [
        ["sec-money", "Bills, subscriptions and monthly spending"],
        ["sec-renewals", "Insurance, MOT, tax and the cars"],
        ["meters-block", "Gas and electricity readings"],
      ] },
    { id: "plans", title: "Plans", icon: "plans", blurb: "Christmas, guests, date night",
      items: [
        ["xmas-block", "Presents, budgets, cards and dates"],
        ["date-block", "Free evenings and a babysitter"],
        ["guests-block", "Visits and the guest Wi-Fi"],
        ["sheet-block", "The week to print for the fridge"],
        [{ href: "#tasks?sec=projects", title: "Trips, parties and projects" }, "Packing lists, party plans and big jobs"],
      ] },
    { id: "info", title: "Where things are", icon: "info", blurb: "Manual, documents, boxes, contacts",
      items: [
        ["manual-block", "How things in the house work"],
        ["docs-block", "Where each document is kept"],
        ["boxes-block", "What's in each storage box"],
        ["freezer-block", "What's in the freezer"],
        ["contents-block", "Home contents and insurance cover"],
        ["hd-block", "Sizes, models and other details"],
        ["ct-block", "Tradespeople and useful contacts"],
      ] },
  ];
  const SETTINGS_GROUPS = [
    { title: "Life OS", items: [
      ["setup-all", "What's done and what's left to set up"],
      ["ai-block", "Claude or Gemini"],
      ["google", "Each grown-up's Google account"],
      ["bridge", "To-dos added through Gemini and Google Tasks"],
      ["notify", "Which notifications come, and when"],
      ["workhours", "When each grown-up is working"],
    ] },
    { title: "Around the house", items: [
      ["voice", "Speakers, announcements and the Tomorrow message"],
      ["radio-settings", "Programmes, Spotify and the car"],
      ["wall-block", "The kitchen display and the kids' tablet"],
    ] },
    { title: "This phone", items: [
      ["display-block", "Text size, contrast, reading aloud"],
      ["install", "Put Life OS on the home screen"],
      ["account-block", "Who's signed in, and the version"],
    ] },
    { title: "Keeping it safe", items: [
      ["check", "Test every connection"],
      ["backups", "Nightly copies and the spreadsheet copy"],
      ["computer", "Updates, keys and addresses"],
    ] },
  ];
  const TITLES = { "sec-money": "Money", "sec-renewals": "Renewals and cars" };
  const TAB_OF_VIEW = { today: "today", tasks: "tasks", lists: "lists", home: "home", ask: "", settings: "" };

  // ---------- pages ----------
  let ready = false;
  let current = { view: "", mode: "root", page: "", group: "" };
  // Each history entry remembers where it was opened from, so the arrow at the top goes up a level: back, when that's
  // where you came from (as Android's Back would), otherwise straight to the level above.
  window.addEventListener("hashchange", (e) => {
    if (history.state && history.state.lifeosFrom) return;
    let from = "#today";
    try { from = new URL(e.oldURL).hash || "#today"; } catch { /* keep Today */ }
    try { history.replaceState({ lifeosFrom: from }, ""); } catch { /* not allowed: the arrow still goes up */ }
  });

  const feature = (id) => { const n = id && document.getElementById(id); return n && n.classList.contains("feature") ? n : null; };
  function titleOf(id) {
    if (TITLES[id]) return TITLES[id];
    const n = document.getElementById(id);
    const h = n && n.querySelector("h2");
    return h ? h.textContent.trim() : "";
  }
  function pageOf(id) {
    decorate();  // the first screen of a fresh load can be a page
    const n = id && document.getElementById(id);
    const f = n && n.closest(".feature");
    return f ? f.id : "";
  }
  function viewOf(pageId) {
    const n = pageId && document.getElementById(pageId);
    const v = n && n.closest(".view");
    return v ? v.id.replace(/^view-/, "") : "";
  }
  function groupOf(pageId) {
    return HOME_GROUPS.find((g) => g.items.some(([it]) => it === pageId)) || null;
  }
  function parentOf(c) {
    if (c.mode === "group") return "#home";
    if (c.mode === "page") {
      if (viewOf(c.page) === "settings") return "#settings";
      const g = groupOf(c.page);
      return g ? `#home/${g.id}` : "#home";
    }
    return "#today";
  }
  // Where a part of a screen is (Search): its page, or its screen and section
  function routeFor(node) {
    const f = node && node.closest(".feature");
    if (f) return "#page/" + f.id;
    const sec = node && node.closest(".sec");
    if (sec) {
      const name = sec.id.replace(/^sec-/, "");
      return ["lists", "meals"].includes(name) ? `#lists?sec=${name}` : `#tasks?sec=${name}`;
    }
    const v = node && node.closest(".view");
    return v ? "#" + v.id.replace(/^view-/, "") : "#today";
  }

  function row(href, title, sub) {
    return el("li", {}, el("a", { class: "row-link", href },
      el("span", { class: "row-text" }, el("span", { class: "row-title", text: title }), sub ? el("span", { class: "row-sub", text: sub }) : null),
      icon("chevron")));
  }
  function rowsFor(items) {
    return items.map(([it, sub]) => {
      if (typeof it === "object") return row(it.href, it.title, sub);
      const f = feature(it);
      // not in use in this household (yet); a To-do section (Money, Renewals) is only hidden while another shows
      if (!f || (f.hidden && !f.classList.contains("sec"))) return null;
      return row("#page/" + it, titleOf(it), sub);
    }).filter(Boolean);
  }
  function renderTiles() {
    $("#home-tiles").replaceChildren(...HOME_GROUPS.map((g) => el("a", { class: "tile", href: `#home/${g.id}` },
      el("span", { class: "tile-icon" }, icon(g.icon)),
      el("span", { class: "tile-title", text: g.title }),
      el("span", { class: "tile-sub", text: g.blurb }))));
  }
  function renderGroup(gid) {
    const g = HOME_GROUPS.find((x) => x.id === gid);
    const rows = g ? rowsFor(g.items) : [];
    $("#home-group-list").replaceChildren(...(rows.length ? rows
      : [el("li", { class: "empty", text: "Nothing here yet: these appear once they're set up or have something in them." })]));
  }
  function renderSettings() {
    $("#settings-groups").replaceChildren(...SETTINGS_GROUPS.map((g, i) => {
      const id = `settings-group-${i}`;
      return el("section", { class: "row-group", "aria-labelledby": id },
        el("h2", { class: "row-group-title", id, text: g.title }), el("ul", { class: "rows" }, ...rowsFor(g.items)));
    }));
  }

  function decorate() {
    if (ready || !$("#view-home")) return;
    ready = true;
    for (const v of ["home", "settings"]) {
      for (const c of $("#view-" + v).children) {
        if (c.tagName === "SECTION" && c.id && !c.classList.contains("hub-keep")) c.classList.add("feature");
      }
    }
    for (const id of ["sec-money", "sec-renewals"]) { const n = document.getElementById(id); if (n) n.classList.add("feature"); }
    const empty = el("p", { class: "empty-state page-empty", id: "page-empty", role: "status", hidden: true,
      text: "Nothing here yet: this appears once it's set up or has something in it." });
    $("#main").prepend(empty);
    renderTiles();
    renderSettings();
    // A part that appears (or goes) changes the lists it's in
    let pending = 0;
    const refresh = () => {
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(() => {
        if (current.mode === "group") renderGroup(current.group);
        if (current.view === "settings") renderSettings();
        showEmpty();
      });
    };
    const mo = new MutationObserver(refresh);
    document.querySelectorAll(".feature").forEach((f) => mo.observe(f, { attributes: true, attributeFilter: ["hidden"] }));
    $("#page-back").addEventListener("click", () => {
      const up = parentOf(current);
      if (history.state && history.state.lifeosFrom === up) history.back();
      else location.hash = up;
    });
    $("#page-search").addEventListener("click", () => $("#search-open").click());
  }

  let emptyTimer = 0;
  function showEmpty() {
    clearTimeout(emptyTimer);
    const note = $("#page-empty");
    const f = current.mode === "page" ? feature(current.page) : null;
    if (!f || !f.hidden) { note.hidden = true; return; }
    emptyTimer = setTimeout(() => { note.hidden = !(current.mode === "page" && feature(current.page) === f && f.hidden); }, 1200);
  }

  // Called by app.js for every screen change
  function apply(view, opts = {}) {
    decorate();
    const page = opts.page && feature(opts.page) ? opts.page : "";
    const group = !page && opts.group && HOME_GROUPS.some((g) => g.id === opts.group) ? opts.group : "";
    current = { view, page, group, mode: page ? "page" : group ? "group" : "root" };
    const signedIn = view !== "login";
    const barred = current.mode !== "root" || view === "settings" || view === "ask";
    $("#topbar").hidden = !signedIn || barred;
    $("#pagebar").hidden = !signedIn || !barred;
    for (const v of document.querySelectorAll("main > .view")) {
      const mine = v.id === "view-" + view;
      v.classList.toggle("mode-hub", mine && current.mode === "root" && (view === "home" || view === "settings"));
      v.classList.toggle("mode-group", mine && current.mode === "group");
      v.classList.toggle("mode-page", mine && current.mode === "page");
    }
    document.querySelectorAll(".feature.current").forEach((f) => f.classList.remove("current"));
    if (page) feature(page).classList.add("current");
    if (group) renderGroup(group);
    if (view === "settings" && current.mode === "root") renderSettings();
    const title = page ? titleOf(page) : group ? HOME_GROUPS.find((g) => g.id === group).title
      : view === "settings" ? "Settings" : view === "ask" ? "Ask Life OS" : "";
    $("#page-title").textContent = title;
    $("#home-group").hidden = !group;
    const tab = page ? (viewOf(page) === "settings" ? "" : "home") : group ? "home" : TAB_OF_VIEW[view] || "";
    document.querySelectorAll("#tabbar a").forEach((a) => {
      if (a.dataset.tab === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    showEmpty();
    return { title, barred };
  }

  // Before anything is drawn: the person's initial in the top bar and Settings
  function setMe(me) {
    const name = (me && me.name) || "";
    const initial = name ? name.trim().charAt(0).toUpperCase() : "?";
    for (const id of ["me-initial", "settings-initial"]) { const n = document.getElementById(id); if (n) n.textContent = initial; }
    const s = document.getElementById("settings-name");
    if (s) s.textContent = name;
    const a = document.getElementById("me-avatar");
    if (a) a.setAttribute("aria-label", name ? `Settings (signed in as ${name})` : "Settings");
  }

  window.LifeOSShell = { apply, pageOf, viewOf, routeFor, parentOf: () => parentOf(current), setMe, current: () => current };
})();
