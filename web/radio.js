/* Life OS phone app, v0.22: Radio. The Radio dialog (from Today) starts and controls a show and, on a phone, plays
   the spoken breaks between songs while it's open; Settings has Spotify, news and the shows. Spotify plays the music
   itself; this page only plays the short breaks. Uses window.LifeOS; text goes in with textContent. */
(() => {
  "use strict";
  const { $, el, api, toast, busy, openDialog } = window.LifeOS;
  const quiet = (p) => p.catch(() => null);
  // A silent WAV: playing it on a tap lets this page play the breaks later without another tap.
  const SILENT = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";
  const DAY_SHORT = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
  let info = null, listening = false, timer = 0, played = new Set(), wake = null, playingId = "";

  // ---------- the show that's on ----------
  function statusText(n) {
    if (!n) return "Nothing's on. Choose a programme below.";
    if (n.state === "ended") return n.note || "The programme has finished.";
    const where = n.device ? ` on ${n.device}` : "";
    if (n.state === "break") return `${n.show}${where}: break on now.`;
    const left = Math.max(0, n.every - n.songs);
    const track = n.track ? ` Now playing: ${n.track}.` : "";
    return `${n.show}${where}, until ${n.ends}. Next break in ${left} song${left === 1 ? "" : "s"}.${track}${n.note ? " " + n.note : ""}`;
  }
  function showNow(n) {
    const live = n && n.state !== "ended";
    $("#radio-status").textContent = statusText(n);
    $("#radio-controls").hidden = !live;
    $("#radio-listen").hidden = !(live && n.mode === "phone" && !listening);
    const t = $("#radio-today");
    t.hidden = !live;
    if (live) t.textContent = `On the radio: ${statusText(n)}`;
    if (n && n.break && listening) playBreak(n.break);
    if (!live) stopListening(false);
    schedule(live);
  }
  // v0.27: a failed check waits longer each time (10 s, 20 s ... up to 2 minutes), and coming back to the app only
  // checks when a programme was on (it used to keep checking every 10 seconds when nothing was on)
  let wasLive = false, misses = 0;
  function schedule(live) {
    clearTimeout(timer);
    wasLive = live;
    if (!live || document.hidden && !listening) return;
    const wait = listening && !misses ? 3000 : Math.min(120000, 10000 * 2 ** misses);
    timer = setTimeout(poll, wait);
  }
  async function poll() {
    const r = await quiet(api(`/api/radio/now${listening ? "?listen=1" : ""}`));
    if (r) { misses = 0; showNow(r.now); } else { misses = Math.min(misses + 1, 4); schedule(true); }
  }
  // v0.27: also once a minute at most when coming back to Today, so a programme that started by itself meanwhile shows
  let returnCheck = 0;
  const onToday = () => { const t = document.getElementById("view-today"); return !!t && !t.hidden; };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    if (wasLive || listening) return void poll();
    if (onToday() && Date.now() - returnCheck > 60000) { returnCheck = Date.now(); poll(); }
  });

  async function startListening() {
    listening = true;
    // A tap here also lets the phone's voice speak later without another tap.
    if (window.speechSynthesis) { try { const u = new SpeechSynthesisUtterance(" "); u.volume = 0; speechSynthesis.speak(u); } catch { /* no voice */ } }
    const a = $("#radio-audio");
    a.src = SILENT;
    try { await a.play(); } catch { /* the first break may need a tap */ }
    try { if (navigator.wakeLock && !wake) wake = await navigator.wakeLock.request("screen"); } catch { wake = null; }
  }
  function stopListening(pauseAudio = true) {
    listening = false;
    if (pauseAudio) { try { $("#radio-audio").pause(); } catch { /* nothing playing */ } }
    if (wake) { wake.release().catch(() => {}); wake = null; }
  }
  document.addEventListener("visibilitychange", async () => {
    if (!document.hidden && listening && navigator.wakeLock && !wake) {
      try { wake = await navigator.wakeLock.request("screen"); } catch { wake = null; }
    }
  });

  // The phone's own voice (Android's Google voice through the browser): British English, a Google voice if there is one.
  function bestVoice() {
    const all = window.speechSynthesis ? speechSynthesis.getVoices() : [];
    const gb = all.filter((v) => /^en[-_]GB/i.test(v.lang));
    return gb.find((v) => /google/i.test(v.name) && !/network/i.test(v.name)) || gb.find((v) => /google/i.test(v.name))
      || gb[0] || all.find((v) => /^en/i.test(v.lang)) || null;
  }
  if (window.speechSynthesis) { speechSynthesis.getVoices(); speechSynthesis.onvoiceschanged = () => speechSynthesis.getVoices(); }
  function sayOnPhone(text, finished) {
    // Sentence by sentence: long single utterances get cut off on some phones.
    const parts = text.match(/[^.!?]+[.!?]*/g) || [text];
    const voice = bestVoice();
    let i = 0, over = false;
    const end = (ok) => { if (!over) { over = true; clearTimeout(guard); finished(ok); } };
    const guard = setTimeout(() => end(true), (text.split(/\s+/).length / 2.2 + 8) * 1000);
    const next = () => {
      if (i >= parts.length) return end(true);
      const u = new SpeechSynthesisUtterance(parts[i++].trim());
      if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = "en-GB";
      u.rate = 1;
      u.onend = next;
      u.onerror = (e) => end(e.error === "interrupted" || e.error === "canceled");
      speechSynthesis.speak(u);
    };
    speechSynthesis.cancel();
    next();
  }
  function playBreak(b) {
    if (played.has(b.id) || playingId === b.id) return;
    played.add(b.id);
    playingId = b.id;
    $("#radio-break-text").hidden = false;
    $("#radio-break-text").textContent = b.text;
    const a = $("#radio-audio");
    const done = () => {
      if (playingId !== b.id) return;
      playingId = "";
      api("/api/radio/break-done", { method: "POST", body: { id: b.id } }).then((r) => showNow(r.now)).catch(() => {});
    };
    const clip = () => {
      a.onended = done;
      a.onerror = done;
      a.src = b.url;
      a.play().catch(() => { toast("Tap Play the breaks on this phone to hear the radio breaks.", true); listening = false; done(); });
    };
    if (b.speak && window.speechSynthesis) sayOnPhone(b.text, (ok) => (ok ? done() : clip()));
    else clip();
  }

  function drawShows(ul, shows, withEdit) {
    ul.replaceChildren(...(shows.length ? shows.map((s) => {
      const per = Object.keys(s.before_days || {}).length ? " (or that day's commute)" : "";
      const when = s.mode === "work" ? `${s.before} minutes before work${per}` : s.mode === "work_end" ? "when work finishes"
        : `${s.days.map((d) => DAY_SHORT[d]).join(", ")} at ${s.at}`;
      const meta = `${when}, ${s.length} minutes, ${s.device === "speaker" ? "on the speaker" : s.device === "phone" ? "on the phone" : `on ${s.device_name}`}` +
        `, ${s.person_name}'s Spotify. ${s.start_on === "car" ? "Starts when your phone connects to the car." : s.auto ? (s.next ? `Starts by itself ${s.next}.` : "Starts by itself.") : "Starts when you press Play."}`;
      return el("li", { class: "stack" },
        el("p", {}, el("strong", { text: s.name })),
        el("p", { class: "meta", text: meta }),
        el("span", { class: "btn-row" },
          el("button", { type: "button", class: "btn btn-primary", "aria-label": `Play ${s.name}`, text: "Play",
            onclick: (ev) => busy(ev.currentTarget, () => startShow(s)) }),
          withEdit ? el("button", { type: "button", class: "btn btn-secondary", "aria-label": `Change ${s.name}`, text: "Change",
            onclick: (ev) => editShow(s, ev.currentTarget) }) : null));
    }) : [el("li", { class: "empty", text: "No programmes yet. Add one in Settings, Radio." })]));
  }
  async function startShow(s) {
    if (!info.connected[s.person]) { toast(`${s.person_name}'s Spotify isn't connected yet: Settings, Radio.`, true); return; }
    if (s.device !== "speaker") await startListening();
    const n = await api("/api/radio/start", { method: "POST", body: { show: s.id } });
    toast(`${s.name} is on`);
    showNow(n);
  }

  async function openRadio(opener) {
    info = await api("/api/radio");
    drawShows($("#radio-shows"), info.shows, false);
    $("#radio-break-text").hidden = true;
    showNow(info.now);
    openDialog($("#radio-dialog"), opener);
  }
  $("#today-radio").addEventListener("click", (ev) => busy(ev.currentTarget, () => openRadio(ev.currentTarget)));
  $("#radio-listen").addEventListener("click", async () => { await startListening(); poll(); toast("The breaks will play on this phone"); });
  $("#radio-news-now").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    if (!listening) await startListening();
    showNow(await api("/api/radio/news-now", { method: "POST" }));
  }));
  $("#radio-music-only").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    await api("/api/radio/stop", { method: "POST", body: { pause: false } });
    toast("Music only: no more breaks");
    poll();
  }));
  $("#radio-stop").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    await api("/api/radio/stop", { method: "POST", body: { pause: true } });
    stopListening();
    toast("Radio stopped");
    poll();
  }));
  $("#radio-settings-link").addEventListener("click", () => $("#radio-dialog").close());

  // ---------- Settings, Radio ----------
  async function loadSettings(r) {
    r = r || await quiet(api("/api/radio"));
    if (!r) return;
    info = r;
    const c = r.settings;
    $("#radio-client").value = c.client_id || "";
    $("#radio-topics").value = (c.topics || []).join(", ");
    $("#radio-feeds").value = (c.feeds || []).map((f) => `${f.name} | ${f.url}`).join("\n");
    $("#radio-count").value = c.news_count;
    $("#radio-presenter").checked = !!c.presenter;
    $("#radio-phone-voice").value = c.phone_voice || "phone";
    showCarLinks(r.car_token);
    showHelper();
    $("#radio-redirect").value = r.redirect;
    const mine = r.connected[r.me];
    const others = r.people.filter((p) => p.id !== r.me).map((p) => `${p.name}: ${r.connected[p.id] ? "connected" : "not connected yet"}`);
    $("#radio-connected").textContent = (mine ? "Your Spotify is connected." : "Your Spotify isn't connected yet.") + (others.length ? ` ${others.join("; ")}.` : "");
    $("#radio-connect").hidden = !!mine;
    $("#radio-disconnect").hidden = !mine;
    $("#radio-spotify-steps").open = !c.client_id;
    drawShows($("#radio-set-shows"), r.shows, true);
  }
  $("#radio-copy-redirect").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#radio-redirect").value); toast("Copied"); }
    catch { $("#radio-redirect").select(); toast("Select the address and copy it", true); }
  });
  $("#radio-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const feeds = $("#radio-feeds").value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
      const [a, b] = l.includes("|") ? l.split("|") : ["", l];
      return { name: a.trim(), url: b.trim() };
    });
    busy(ev.submitter, async () => {
      await api("/api/radio/settings", { method: "POST", body: {
        client_id: $("#radio-client").value.trim(), topics: $("#radio-topics").value, feeds,
        news_count: Number($("#radio-count").value) || 3, presenter: $("#radio-presenter").checked,
        phone_voice: $("#radio-phone-voice").value } });
      toast("Radio settings saved");
      loadSettings();
    });
  });
  // v0.25: the Life OS phone app (android/) — downloaded from Life OS's releases, linked with a one-time sign-in code
  function showHelper() {
    const ready = !!(info && info.helper_apk);
    const get = $("#radio-helper-get");
    get.hidden = !ready;
    if (ready) get.href = info.helper_apk;
    $("#radio-helper-link").disabled = !ready;
    if (!ready) $("#radio-helper-status").textContent = "The phone app comes with the next Life OS update.";
  }
  $("#radio-helper-link").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const status = $("#radio-helper-status");
    const r = await api("/api/phones/sign-in-code", { method: "POST", body: { person: (info && info.me) || "" } });
    if (!r.ok) { status.textContent = r.problem || "Couldn't make a sign-in code."; return; }
    const code = new URL(r.link).searchParams.get("join");
    const base = new URL(r.link).origin;
    const fallback = info && info.helper_apk ? new URL(info.helper_apk, location.href).href : "";
    status.textContent = "Opening the Life OS phone app… If nothing opens, download and install it first (step 1).";
    location.href = `intent://setup?url=${encodeURIComponent(base)}&code=${encodeURIComponent(code)}` +
      `#Intent;scheme=lifeos-helper;package=uk.lifeos.helper;` +
      (fallback ? `S.browser_fallback_url=${encodeURIComponent(fallback)};` : "") + "end";
  }));

  function showCarLinks(token) {
    $("#radio-car-links").hidden = !token;
    $("#radio-car-make").textContent = token ? "Make new car links" : "Make the car links";
    if (!token) return;
    const base = (info && info.public_url) || location.origin;
    $("#radio-car-on").value = `${base}/radio/car/${token}?event=connected`;
    $("#radio-car-off").value = `${base}/radio/car/${token}?event=disconnected`;
  }
  $("#radio-car-make").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const r = await api("/api/radio/car-link", { method: "POST" });
    showCarLinks(r.token);
    toast("Car links made");
  }));
  for (const [btn, box] of [["#radio-car-on-copy", "#radio-car-on"], ["#radio-car-off-copy", "#radio-car-off"]]) {
    $(btn).addEventListener("click", async () => {
      try { await navigator.clipboard.writeText($(box).value); toast("Copied"); }
      catch { $(box).select(); toast("Select the link and copy it", true); }
    });
  }
  $("#radio-connect").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const r = await api("/api/radio/spotify/connect", { method: "POST" });
    window.location.href = r.url;
  }));
  $("#radio-disconnect").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    await api("/api/radio/spotify/disconnect", { method: "POST" });
    toast("Spotify disconnected");
    loadSettings();
  }));

  // ---------- one show ----------
  let editing = null;
  function syncMode() {
    const mode = $("#rs-mode").value, work = mode !== "time";
    $("#rs-at-field").hidden = work;
    $("#rs-days-field").hidden = work;
    $("#rs-before-field").hidden = mode !== "work";
    $("#rs-commute-field").hidden = !work;
    $("#rs-fit-row").hidden = !work;
    $("#rs-auto-row").hidden = $("#rs-start-on").value === "car";
  }
  $("#rs-start-on").addEventListener("change", syncMode);
  $("#rs-mode").addEventListener("change", syncMode);
  function editShow(s, opener) {
    editing = s;
    const blank = { id: "", name: "", auto: false, mode: "time", at: "08:00", days: ["mon", "tue", "wed", "thu", "fri"], before: 45,
      length: 45, person: info.me, device: "phone", device_name: "", playlist: "", every: 3, intro: true, shuffle: true,
      parts: ["time", "diary", "weather", "news"] };
    s = s || blank;
    $("#rs-title").textContent = s.id ? `Change ${s.name}` : "New programme";
    $("#rs-id").value = s.id;
    $("#rs-name").value = s.name;
    $("#rs-auto").checked = !!s.auto;
    $("#rs-start-on").value = s.start_on || "time";
    $("#rs-mode").value = s.mode;
    $("#rs-at").value = s.at;
    $("#rs-before").value = s.before;
    $("#rs-fit").checked = !!s.fit;
    $("#rs-this-device-row").hidden = !s.device_id;
    $("#rs-use-playing-note").textContent = s.device_id ? `Keeps to the exact ${s.device_name || "device"} chosen before.` : "";
    $("#rs-this-device").checked = !!s.device_id;
    $("#rs-commute-days").replaceChildren(...info.days.map((d) => el("span", { class: "field" },
      el("label", { for: `rs-commute-${d}`, text: `${DAY_SHORT[d]} minutes` }),
      el("input", { id: `rs-commute-${d}`, type: "number", min: "0", max: "180", inputmode: "numeric", "data-day": d,
        value: (s.before_days || {})[d] ?? "" }))));
    $("#rs-length").value = s.length;
    $("#rs-every").value = s.every;
    $("#rs-device").value = s.device;
    $("#rs-device-name").value = s.device_name || "";
    $("#rs-intro").checked = !!s.intro;
    $("#rs-shuffle").checked = !!s.shuffle;
    $("#rs-playlist").value = "";
    $("#rs-preview-text").textContent = "";
    $("#rs-delete").hidden = !s.id;
    $("#rs-person").replaceChildren(...info.people.map((p) => el("option", { value: p.id, text: p.name, selected: p.id === s.person || null })));
    $("#rs-days").replaceChildren(...info.days.map((d) => el("span", { class: "check-row" },
      el("input", { type: "checkbox", id: `rs-day-${d}`, value: d, checked: s.days.includes(d) || null }),
      el("label", { for: `rs-day-${d}`, text: DAY_SHORT[d] }))));
    $("#rs-parts").replaceChildren(...Object.entries(info.parts).map(([k, label]) => el("span", { class: "check-row" },
      el("input", { type: "checkbox", id: `rs-part-${k}`, value: k, checked: s.parts.includes(k) || null }),
      el("label", { for: `rs-part-${k}`, text: label }))));
    drawPool([], s.playlists || []);
    const pick = $("#rs-playlist-pick");
    pick.replaceChildren(el("option", { value: "", text: "Carry on with what was playing" }));
    if (s.playlist) pick.append(el("option", { value: s.playlist, text: "The saved playlist", selected: true }));
    syncMode();
    openDialog($("#radio-show-dialog"), opener);
    if (info.connected[info.me]) {
      quiet(api("/api/radio/playlists")).then((r) => {
        if (!r) return;
        for (const p of r.playlists) {
          if (p.uri === s.playlist) { pick.querySelector(`option[value="${CSS.escape(p.uri)}"]`).textContent = p.name; continue; }
          pick.append(el("option", { value: p.uri, text: p.name }));
        }
        drawPool(r.playlists, s.playlists || []);
      });
      quiet(api("/api/radio/devices")).then((r) => {
        if (r) $("#rs-device-list").replaceChildren(...r.devices.map((d) => el("option", { value: d.name })));
      });
    }
  }
  function drawPool(playlists, ticked) {
    const box = $("#rs-pool");
    const known = new Set(playlists.map((p) => p.uri));
    const items = [...playlists, ...ticked.filter((u) => !known.has(u)).map((u) => ({ uri: u, name: "A saved playlist" }))];
    $("#rs-pool-field").hidden = !items.length;
    box.replaceChildren(...items.map((p, i) => el("span", { class: "check-row" },
      el("input", { type: "checkbox", id: `rs-pool-${i}`, value: p.uri, checked: ticked.includes(p.uri) || null }),
      el("label", { for: `rs-pool-${i}`, text: p.name }))));
  }
  $("#rs-use-playing").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const r = await api("/api/radio/devices");
    const d = r.devices.find((x) => x.active);
    if (!d) { $("#rs-use-playing-note").textContent = "Nothing is playing. Play a song in Spotify on the phone or speaker, then try again."; return; }
    editing = { ...(editing || {}), device_id: d.id, device_name: d.name };
    $("#rs-device-name").value = d.name;
    $("#rs-device").value = d.type.toLowerCase() === "smartphone" ? "phone" : d.type.toLowerCase() === "speaker" ? "speaker" : "other";
    $("#rs-this-device-row").hidden = false;
    $("#rs-this-device").checked = true;
    $("#rs-use-playing-note").textContent = `This programme will play on ${d.name} (that exact one). Press Save programme.`;
  }));
  $("#radio-new-show").addEventListener("click", (ev) => { if (info) editShow(null, ev.currentTarget); });
  function formShow() {
    return {
      id: $("#rs-id").value, name: $("#rs-name").value.trim(), auto: $("#rs-auto").checked || $("#rs-start-on").value === "car",
      start_on: $("#rs-start-on").value, mode: $("#rs-mode").value,
      at: $("#rs-at").value, before: Number($("#rs-before").value) || 0, length: Number($("#rs-length").value) || 45,
      days: [...$("#rs-days").querySelectorAll("input:checked")].map((i) => i.value),
      person: $("#rs-person").value, device: $("#rs-device").value, device_name: $("#rs-device-name").value.trim(),
      playlist: $("#rs-playlist").value.trim() || $("#rs-playlist-pick").value, every: Number($("#rs-every").value) || 3,
      playlists: [...$("#rs-pool").querySelectorAll("input:checked")].map((i) => i.value),
      parts: [...$("#rs-parts").querySelectorAll("input:checked")].map((i) => i.value),
      fit: $("#rs-fit").checked,
      before_days: Object.fromEntries([...$("#rs-commute-days").querySelectorAll("input")].filter((i) => i.value !== "").map((i) => [i.dataset.day, Number(i.value)])),
      intro: $("#rs-intro").checked, shuffle: $("#rs-shuffle").checked,
      device_id: $("#rs-this-device").checked ? (editing && editing.device_id) || "" : "" };
  }
  $("#rs-form").addEventListener("submit", (ev) => {
    ev.preventDefault();
    busy(ev.submitter, async () => {
      const s = await api("/api/radio/shows", { method: "POST", body: formShow() });
      $("#radio-show-dialog").close();
      toast(`${s.name} saved`);
      loadSettings();
    });
  });
  $("#rs-preview").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const s = await api("/api/radio/shows", { method: "POST", body: formShow() });
    $("#rs-id").value = s.id;
    editing = s;
    $("#rs-delete").hidden = false;
    $("#rs-preview-text").textContent = "Writing the break...";
    const r = await api(`/api/radio/preview?show=${encodeURIComponent(s.id)}`);
    $("#rs-preview-text").textContent = r.text || "Nothing to say yet.";
  }));
  $("#rs-delete").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    if (!editing || !editing.id) return;
    await api(`/api/radio/shows/${encodeURIComponent(editing.id)}`, { method: "DELETE" });
    $("#radio-show-dialog").close();
    toast(`${editing.name} deleted`);
    loadSettings();
  }));

  // On Today, say when a show is on (and keep its breaks playing if this phone is listening).
  function today() {
    quiet(api("/api/radio/now")).then((r) => { if (r) showNow(r.now); });
    // A notification's "Open Radio" link: #today?radio=1
    if (/[?&]radio=1/.test(location.hash)) {
      history.replaceState(null, "", location.pathname + "#today");
      openRadio($("#today-radio")).catch(() => {});
    }
  }
  function settings() { loadSettings(); }
  window.LifeOSRadio = { today, settings };
})();
