// ClipForge review UI ("Prüfliste"). Plain ES module, no build step, works offline.
// API contract: src/clipforge/web/API.md

// ---------------------------------------------------------------- helpers

const $ = (sel, root = document) => root.querySelector(sel);

/** Tiny DOM builder: h("div", {class: "x", onclick: fn}, child, "text"). */
function h(tag, props = {}, ...kids) {
  const el = tag === "svg-icon" ? icon(props.name) : document.createElement(tag);
  if (tag === "svg-icon") return el;
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k in el && !k.startsWith("aria") && !k.startsWith("data") && k !== "list" && k !== "form") {
      try { el[k] = v; } catch { el.setAttribute(k, v); }
    } else el.setAttribute(k, v === true ? "" : v);
  }
  append(el, kids);
  return el;
}
/** replaceChildren that skips null/false (native one would print "null"). */
function rc(el, ...kids) { if (!el) return el; el.replaceChildren(); return append(el, kids); }
function append(el, kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
function icon(name, cls) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("aria-hidden", "true");
  if (cls) svg.setAttribute("class", cls);
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}
const ico = (name) => icon(name);

function fmtTime(t) {
  if (t === null || t === undefined || isNaN(t)) return "–";
  t = Math.max(0, t);
  const hh = Math.floor(t / 3600), mm = Math.floor((t % 3600) / 60), ss = Math.floor(t % 60);
  const p = (n) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${mm}:${p(ss)}`;
}
function fmtPrecise(t) {
  const whole = Math.floor(t);
  const tenth = Math.floor((t - whole) * 10 + 1e-6);
  return `${fmtTime(whole)}.${tenth}`;
}
const fmtSec = (s) => `${(Math.round(s * 10) / 10).toLocaleString("de-CH")} s`;
function fmtDuration(s) {
  if (!s) return "–";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
function fmtDate(iso) {
  try {
    const d = new Date(iso);
    const today = new Date();
    const time = d.toLocaleTimeString("de-CH", { hour: "2-digit", minute: "2-digit" });
    if (d.toDateString() === today.toDateString()) return `Heute, ${time}`;
    const y = new Date(today); y.setDate(y.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return `Gestern, ${time}`;
    return `${d.toLocaleDateString("de-CH", { day: "numeric", month: "short", year: "numeric" })}, ${time}`;
  } catch { return iso; }
}
const fmtFormat = (f) => f.replace("x", ":");
function slug(s) {
  return (s || "clip").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48) || "clip";
}
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const round3 = (v) => Math.round(v * 1000) / 1000;
const isTyping = (el) => el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));

function scoreClass(s) { return s >= 80 ? "high" : s >= 60 ? "mid" : "low"; }
function scoreRing(score, small) {
  const s = Math.round(score ?? 0);
  return h("div", {
    class: `score ${small ? "sm" : ""} ${scoreClass(s)}`, style: { "--p": s },
    role: "img", "aria-label": `KI-Score ${s} von 100`, title: `KI-Score ${s} von 100`,
  }, h("span", { text: s }));
}

const REVIEW_LABEL = { proposed: "Offen", needs_review: "Bitte prüfen", accepted: "Angenommen", rejected: "Abgelehnt" };
const STYLE_LABEL = { default: "Standard", clean: "Clean", pop: "Pop", minimal: "Minimal" };
const LAYOUT_LABEL = {
  auto: "Automatisch", crop: "Zuschneiden auf Gesicht", blur: "Unscharfer Hintergrund", black: "Schwarzer Rand",
  split: "Geteilt (2 Personen)", facecam: "Facecam oben",
};
const FORMAT_LABEL = { "9x16": "9:16 Hochformat", "4x5": "4:5", "1x1": "1:1 Quadrat", "16x9": "16:9 Quer" };
const PART_LABEL = {
  hook: "Einstieg", payoff: "Pointe", standalone: "Verständlich allein", emotion: "Emotion", captions: "Untertitel",
  framing: "Bildausschnitt", audio: "Ton", flow: "Fluss", length: "Länge", faces: "Gesichter", boundaries: "Schnitt",
  pace_length: "Tempo und Länge", audio_visual: "Bild und Ton", trend: "Trend",
};
const partLabel = (k) => PART_LABEL[k] || (k.charAt(0).toUpperCase() + k.slice(1).replace(/_/g, " "));

const needsCheck = (c) => c.review === "needs_review" || c.quality?.status === "needs_review";
const isPending = (c) => c.review === "proposed" || c.review === "needs_review";

// ---------------------------------------------------------------- API

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function api(method, path, body) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Keine Verbindung zum ClipForge-Server. Läuft «clipforge ui» noch?", 0);
  }
  let data = null;
  const text = await res.text();
  if (text) { try { data = JSON.parse(text); } catch { data = null; } }
  if (!res.ok) {
    let msg = data?.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg || JSON.stringify(d)).join(" · ");
    if (!msg) msg = res.status === 404 ? "Nicht gefunden." : `Unerwarteter Fehler (${res.status}).`;
    throw new ApiError(String(msg), res.status);
  }
  return data;
}

// ---------------------------------------------------------------- toasts

function toast(message, { type = "ok", action = null, timeout = 3800 } = {}) {
  const box = $("#toasts");
  const el = h("div", { class: `toast ${type}`, role: type === "err" ? "alert" : "status" },
    ico(type === "err" ? "alert" : "check"),
    h("span", { class: "grow", text: message }),
    action && h("button", { type: "button", text: action.label, onclick: () => { action.fn(); close(); } }),
  );
  function close() {
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 220);
  }
  box.append(el);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(close, type === "err" ? Math.max(timeout, 6500) : timeout);
}
const toastErr = (e) => toast(e?.message || String(e), { type: "err" });

// ---------------------------------------------------------------- state

const S = {
  options: null,          // GET /api/options
  page: null,             // "jobs" | "review"
  job: null,
  jobId: null,
  sel: null,              // selected clip id
  filter: "all",
  titleEdit: false,
  trim: null,             // trim editor state
  playerKey: null,
  pop: null,              // open popover element
  el: {},
};

let autoplay = true;
try { autoplay = localStorage.getItem("cf.autoplay") !== "0"; } catch { /* storage blocked */ }

async function loadOptions() {
  if (S.options) return S.options;
  try { S.options = await api("GET", "/api/options"); }
  catch { S.options = { styles: ["default"], formats: ["9x16"], layouts: ["auto"], min_s: 20, max_s: 60 }; }
  S.options.defaults = { style: "default", formats: ["9x16"], captions: true, hook: true, layout: "auto", platforms: [], ...(S.options.defaults || {}) };
  S.options.platforms = S.options.platforms || [];
  return S.options;
}

// ---------------------------------------------------------------- task watcher (one at a time)

const Task = {
  id: null, data: null, timer: null, onUpdate: null, onDone: null, hideTimer: null,
  start(id, kind) {
    this.stop();
    this.id = id;
    this.data = { task_id: id, kind, state: "queued", step: null, log: [], started: Date.now() / 1000 };
    this.notify();
    this.poll();
  },
  async poll() {
    if (!this.id) return;
    try {
      const t = await api("GET", `/api/tasks/${encodeURIComponent(this.id)}`);
      if (t.task_id !== this.id && this.id) { /* stale */ }
      this.data = t;
      this.notify();
      if (t.state === "done" || t.state === "failed") {
        const cb = this.onDone; this.timer = null;
        cb && cb(t);
        return;
      }
    } catch (e) {
      if (e.status === 404) { this.data = { ...this.data, state: "failed", error: "Die Aufgabe ist nicht mehr bekannt (Server neu gestartet?)." }; this.notify(); return; }
    }
    this.timer = setTimeout(() => this.poll(), 1300);
  },
  notify() { this.onUpdate && this.onUpdate(this.data); },
  stop() { clearTimeout(this.timer); this.timer = null; this.id = null; this.data = null; },
  get active() { return this.data && (this.data.state === "queued" || this.data.state === "running"); },
};

function humanStep(step, kind) {
  if (!step) return kind === "run" ? "Wird vorbereitet …" : "Wartet auf den Start …";
  const parts = step.split(":");
  const clipName = (id) => {
    const c = S.job?.clips?.find((x) => x.clip_id === id);
    return c ? `«${c.title}»` : id;
  };
  const map = {
    ingest: "Video wird geladen", download: "Video wird heruntergeladen", probe: "Video wird untersucht",
    audio: "Ton wird vorbereitet", transcribe: "Sprache wird erkannt (Whisper)", signals: "Lachen und Reaktionen werden gesucht",
    select: "KI sucht die besten Momente", boundaries: "Schnittpunkte werden gesetzt", titles: "Titel werden geschrieben",
    track: "Gesichter werden verfolgt", reframe: "Bildausschnitt wird berechnet", subs: "Eingebrannte Untertitel werden geprüft",
    captions: "Untertitel werden erstellt", render: "Clips werden gerendert", qc: "Qualität wird geprüft",
    critic: "KI-Kritiker schaut die Clips an", quality: "Verbesserungsrunde", score: "Noten werden berechnet",
    export: "Export-Ordner wird erstellt", sections: "Abschnitte werden geladen",
  };
  const base = map[parts[0]] || step;
  if (parts.length >= 2) {
    if (parts[0] === "render") return `Clip ${clipName(parts[1])} wird gerendert${parts[2] ? ` (${fmtFormat(parts[2])})` : ""}`;
    if (parts[0] === "captions") return `Untertitel für ${clipName(parts[1])}`;
    return `${base} – ${parts.slice(1).join(" ")}`;
  }
  return base;
}

/** The progress card used on both pages. */
function taskPanel(t, { title, onClose, doneText, doneAction }) {
  const running = t.state === "queued" || t.state === "running";
  const elapsed = Math.max(0, Math.round(((t.ended || Date.now() / 1000) - (t.started || Date.now() / 1000))));
  const head = h("div", { class: "task-head" },
    running ? h("div", { class: "task-icon run" }, h("div", { class: "spinner" }))
      : h("div", { class: `task-icon ${t.state === "done" ? "ok" : "bad"}` }, ico(t.state === "done" ? "check" : "alert")),
    h("div", { class: "grow" },
      h("div", { class: "task-title", text: running ? title : t.state === "done" ? doneText : "Das hat leider nicht geklappt" }),
      h("div", { class: "task-step", text: running ? humanStep(t.step, t.kind) : t.state === "done" ? "Alles fertig." : (t.error || "Unbekannter Fehler") }),
    ),
    h("span", { class: "task-time", text: `${Math.floor(elapsed / 60)}:${String(elapsed % 60).padStart(2, "0")}` }),
    t.state === "done" && doneAction,
    !running && onClose && h("button", { class: "icon-btn sm", type: "button", "aria-label": "Schliessen", onclick: onClose }, ico("x")),
  );
  const prog = h("div", { class: `progress ${t.state === "done" ? "done" : t.state === "failed" ? "failed" : ""}` }, h("i"));
  const logLines = (t.log || []).slice(-60);
  const det = h("details", { class: "notes", style: { marginTop: "10px" } },
    h("summary", {}, ico("chevron"), `Protokoll (${(t.log || []).length} Zeilen)`),
    h("div", { class: "log", text: logLines.join("\n") || "Noch keine Einträge." }),
  );
  if (Task._logOpen) det.open = true;
  det.addEventListener("toggle", () => { Task._logOpen = det.open; });
  const card = h("div", { class: "task", "aria-live": "polite" }, head, prog, det);
  queueMicrotask(() => { const l = $(".log", card); if (l) l.scrollTop = l.scrollHeight; });
  return card;
}

// ---------------------------------------------------------------- router

function parseHash() {
  const p = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  if (p[0] === "job" && p[1]) return { page: "review", jobId: p[1], clipId: p[2] || null };
  return { page: "jobs" };
}

async function route() {
  closePop();
  const r = parseHash();
  if (r.page === "review") {
    if (S.page === "review" && S.jobId === r.jobId && S.job) {
      if (r.clipId && r.clipId !== S.sel) select(r.clipId, { fromHash: true });
      return;
    }
    await showReview(r.jobId, r.clipId);
  } else {
    await showJobs();
  }
}
window.addEventListener("hashchange", route);

function setTopbar(...kids) {
  const slot = $("#topbar-slot");
  rc(slot, );
  append(slot, kids);
}

// ================================================================ JOBS PAGE

async function showJobs() {
  S.page = "jobs"; S.job = null; S.jobId = null; S.trim = null; S.playerKey = null;
  document.title = "ClipForge – Prüfliste";
  setTopbar();
  const app = $("#app");
  const listBox = h("div", { class: "jobs", "aria-busy": "true" },
    [0, 1, 2, 3].map(() => h("div", { class: "card job-card" },
      h("div", { class: "job-thumb skel" }),
      h("div", { class: "job-body" },
        h("div", { class: "skel", style: { height: "16px", width: "85%" } }),
        h("div", { class: "skel", style: { height: "12px", width: "55%" } }),
        h("div", { class: "skel", style: { height: "22px", width: "40%", marginTop: "auto" } })))));
  const taskSlot = h("div", { style: { marginTop: "14px" } });
  const page = h("div", { class: "page" },
    await newJobForm(taskSlot),
    h("div", { class: "page-head" },
      h("div", {}, h("h1", { text: "Deine Videos" }), h("p", { text: "Wähle ein Video, um die Clip-Vorschläge zu prüfen." })),
      h("button", { class: "btn ghost sm", type: "button", onclick: () => loadJobList(listBox) }, ico("refresh"), "Aktualisieren"),
    ),
    listBox,
  );
  rc(app, page);
  loadJobList(listBox);

  // Resume a running "run" task (e.g. after reload).
  Task.onUpdate = (t) => renderRunTask(taskSlot, t);
  Task.onDone = (t) => {
    renderRunTask(taskSlot, t);
    if (t.state === "done") { toast("Das Video ist fertig verarbeitet."); loadJobList(listBox); }
  };
  if (Task.data && Task.data.kind === "run") renderRunTask(taskSlot, Task.data);
  else {
    try {
      const tasks = await api("GET", "/api/tasks");
      const run = (tasks || []).find((t) => t.kind === "run" && (t.state === "queued" || t.state === "running"));
      if (run && !Task.id) { Task.start(run.task_id, "run"); }
    } catch { /* ignore */ }
  }
}

function renderRunTask(slot, t) {
  if (S.page !== "jobs") return;
  if (!t) { rc(slot, ); return; }
  const done = t.state === "done";
  rc(slot, taskPanel(t, {
    title: "Video wird verarbeitet",
    doneText: "Clips sind bereit",
    doneAction: done && t.job_id ? h("a", { class: "btn primary sm", href: `#/job/${encodeURIComponent(t.job_id)}` }, "Clips prüfen") : null,
    onClose: () => { Task.stop(); rc(slot, ); },
  }));
}

async function loadJobList(box) {
  box.setAttribute("aria-busy", "true");
  let jobs;
  try { jobs = await api("GET", "/api/jobs"); }
  catch (e) {
    rc(box, h("div", { class: "error-box", style: { gridColumn: "1 / -1" } }, ico("alert"),
      h("div", {}, h("strong", { text: "Die Liste konnte nicht geladen werden." }), h("p", { text: e.message }))));
    box.removeAttribute("aria-busy");
    return;
  }
  box.removeAttribute("aria-busy");
  if (!jobs.length) {
    rc(box, h("div", { class: "card empty", style: { gridColumn: "1 / -1" } },
      h("div", { class: "empty-icon" }, ico("film")),
      h("h3", { text: "Noch keine Videos" }),
      h("p", { text: "Füge oben einen YouTube-Link oder einen Dateipfad ein. ClipForge sucht dann die besten Momente." })));
    return;
  }
  rc(box, ...jobs.map(jobCard));
}

function jobCard(j) {
  const state = {
    done: ["Fertig", "ok"], selected: ["Auswahl bereit", "accent"], running: ["Läuft …", "accent"], failed: ["Fehlgeschlagen", "bad"],
  }[j.state] || [j.state, ""];
  return h("a", { class: "card job-card", href: `#/job/${encodeURIComponent(j.job_id)}`, "aria-label": `${j.title} öffnen` },
    h("div", { class: "job-thumb" }, j.thumb ? h("img", { src: j.thumb, alt: "", loading: "lazy" }) : ico("film")),
    h("div", { class: "job-body" },
      h("div", { class: "job-title", text: j.title || "Ohne Titel" }),
      h("div", { class: "job-source", title: j.source, text: j.source }),
      h("div", { class: "job-meta" },
        h("span", { text: fmtDuration(j.duration_s) }),
        h("span", { text: `${j.clips} ${j.clips === 1 ? "Clip" : "Clips"}` }),
        j.created_at && h("span", { class: "muted", text: fmtDate(j.created_at) })),
      h("div", { class: "job-badges" },
        j.pending > 0 && h("span", { class: "badge warn dot", text: `${j.pending} offen` }),
        j.pending === 0 && j.clips > 0 && h("span", { class: "badge ok" }, ico("check"), "Alles geprüft"),
        h("span", { class: `badge ${state[1]}`, text: state[0] }),
        j.mode === "B" && h("span", { class: "badge", title: "Modus B: zuerst nur Ton, Bild nur für die Clips", text: "Modus B" })),
    ));
}

async function newJobForm(taskSlot) {
  const o = await loadOptions();
  const df = o.defaults;
  const src = h("input", {
    class: "input big", type: "text", id: "nj-src", name: "source", autocomplete: "off", spellcheck: false,
    placeholder: "YouTube-, Twitch- oder TikTok-Link oder Pfad wie C:\\Videos\\folge.mp4", "aria-label": "Link oder Dateipfad",
  });
  const style = h("select", { class: "select", id: "nj-style" },
    o.styles.map((s) => h("option", { value: s, text: STYLE_LABEL[s] || s, selected: s === df.style })));
  const layout = h("select", { class: "select", id: "nj-layout" },
    o.layouts.map((s) => h("option", { value: s, text: LAYOUT_LABEL[s] || s, selected: s === df.layout })));
  const formats = h("div", { class: "chips", role: "group", "aria-label": "Formate" },
    o.formats.map((f) => h("label", { class: "chip" },
      h("input", { type: "checkbox", value: f, checked: df.formats.includes(f) }), FORMAT_LABEL[f] || fmtFormat(f))));
  const platforms = h("div", { class: "chips", role: "group", "aria-label": "Plattformen" },
    (o.platforms || []).map((p) => h("label", { class: "chip", title: `${fmtFormat(p.format)} · bis ${fmtMaxLen(p.max_s)}` },
      h("input", { type: "checkbox", value: p.name, checked: (df.platforms || []).includes(p.name) }), p.label)));
  const captions = h("input", { type: "checkbox", checked: !!df.captions });
  const hook = h("input", { type: "checkbox", checked: !!df.hook });
  const startBtn = h("button", { class: "btn primary lg", type: "submit" }, ico("sparkle"), "Clips finden");

  const opts = h("div", { class: "newjob-opts", id: "nj-opts", hidden: true },
    (o.platforms || []).length ? h("div", { class: "field field-wide" },
      h("span", { class: "field-label", text: "Plattformen" }), platforms,
      h("p", { class: "hint", style: { marginTop: "2px" } }, ico("info"),
        "Die Formate ergeben sich aus den gewählten Plattformen. Untertitel und Hook bleiben in deren Safe Zone (weg von Buttons und Beschriftungen).")) : null,
    h("div", { class: "field" }, h("label", { for: "nj-style", text: "Stil der Untertitel" }), style),
    h("div", { class: "field" }, h("label", { for: "nj-layout", text: "Bildaufteilung" }), layout),
    h("div", { class: "field" }, h("span", { class: "field-label", text: "Formate" }), formats),
    h("div", { class: "field", style: { gap: "10px" } },
      h("label", { class: "switch" }, captions, "Untertitel"),
      h("label", { class: "switch" }, hook, "Hook-Text oben")),
  );
  const toggle = h("button", { class: "disclosure", type: "button", "aria-expanded": "false", "aria-controls": "nj-opts" },
    "Optionen", ico("chevron"));
  const optSummary = h("span", { class: "muted small", style: { marginLeft: "8px" } });
  const updateSummary = () => {
    const names = [...platforms.querySelectorAll("input:checked")].map((i) => platformLabel(i.value));
    optSummary.textContent = names.length ? `Für ${names.join(", ")}` : "";
  };
  platforms.addEventListener("change", updateSummary);
  updateSummary();
  toggle.addEventListener("click", () => {
    const open = toggle.getAttribute("aria-expanded") !== "true";
    toggle.setAttribute("aria-expanded", String(open));
    opts.hidden = !open;
  });

  const form = h("form", { class: "card newjob", novalidate: true },
    h("h2", { text: "Neues Video" }),
    h("p", { class: "lead", text: "Link oder Datei einfügen – ClipForge findet die besten Momente und schneidet sie als Hochformat-Clips." }),
    h("div", { class: "newjob-row" },
      h("div", { class: "input-wrap" }, ico("link"), src),
      startBtn),
    h("div", {}, toggle, optSummary), opts, taskSlot);

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const source = src.value.trim().replace(/^"(.*)"$/, "$1");
    if (!source) { src.focus(); toast("Bitte zuerst einen Link oder Dateipfad einfügen.", { type: "err" }); return; }
    if (Task.active) { toast("Es läuft schon eine Aufgabe. Bitte warte, bis sie fertig ist.", { type: "err" }); return; }
    const fm = [...formats.querySelectorAll("input:checked")].map((i) => i.value);
    const options = {
      style: style.value, formats: fm.length ? fm : ["9x16"], captions: captions.checked, hook: hook.checked, layout: layout.value,
      platforms: [...platforms.querySelectorAll("input:checked")].map((i) => i.value),
    };
    startBtn.disabled = true;
    try {
      const r = await api("POST", "/api/jobs", { source, options });
      Task.start(r.task_id, "run");
      src.value = "";
      toast("Gestartet. Das dauert je nach Länge einige Minuten.");
    } catch (e) { toastErr(e); }
    finally { startBtn.disabled = false; }
  });
  return form;
}

// ================================================================ REVIEW PAGE

async function showReview(jobId, clipId) {
  S.page = "review"; S.jobId = jobId; S.job = null; S.sel = null; S.trim = null; S.playerKey = null; S.titleEdit = false;
  const app = $("#app");
  setTopbar(h("a", { class: "btn ghost sm", href: "#/" }, ico("back"), "Alle Videos"));
  rc(app, reviewSkeleton());
  loadOptions();
  let job;
  try { job = await api("GET", `/api/jobs/${encodeURIComponent(jobId)}`); }
  catch (e) {
    if (S.jobId !== jobId) return;
    rc(app, h("div", { class: "page" }, h("div", { class: "error-box" }, ico("alert"),
      h("div", {}, h("strong", { text: "Dieses Video konnte nicht geöffnet werden." }), h("p", { text: e.message }),
        h("a", { class: "btn sm", href: "#/", style: { marginTop: "12px" } }, ico("back"), "Zur Übersicht")))));
    return;
  }
  if (S.jobId !== jobId) return;
  S.job = job;
  document.title = `${job.title} – ClipForge`;
  buildReview();
  const first = (clipId && job.clips.find((c) => c.clip_id === clipId)) || job.clips.find(isPending) || job.clips[0];
  if (first) select(first.clip_id, { noScroll: !clipId });
  else renderStage();

  Task.onUpdate = () => renderTopArea();
  Task.onDone = onRenderDone;
  if (!Task.id) {
    try {
      const tasks = await api("GET", "/api/tasks");
      const t = (tasks || []).find((x) => x.job_id === jobId && (x.state === "queued" || x.state === "running"));
      if (t) Task.start(t.task_id, t.kind);
    } catch { /* ignore */ }
  } else renderTopArea();
}

function reviewSkeleton() {
  return h("div", { class: "review", "aria-busy": "true" },
    h("div", { class: "review-top" }, h("div", { class: "card skel", style: { height: "104px" } })),
    h("div", { class: "review-body" },
      h("div", { class: "card", style: { padding: "12px", display: "flex", flexDirection: "column", gap: "10px" } },
        [0, 1, 2, 3, 4, 5].map(() => h("div", { style: { display: "flex", gap: "10px" } },
          h("div", { class: "skel", style: { width: "40px", height: "71px" } }),
          h("div", { style: { flex: 1, display: "flex", flexDirection: "column", gap: "6px" } },
            h("div", { class: "skel", style: { height: "13px" } }), h("div", { class: "skel", style: { height: "11px", width: "50%" } }))))),
      h("div", { class: "card stage-main" },
        h("div", { class: "player skel" }),
        h("div", { style: { display: "flex", flexDirection: "column", gap: "12px" } },
          h("div", { class: "skel", style: { height: "26px", width: "70%" } }),
          h("div", { class: "skel", style: { height: "60px" } }),
          h("div", { class: "skel", style: { height: "44px" } })))));
}

function buildReview() {
  const j = S.job;
  setTopbar(
    h("div", { class: "crumb" },
      h("a", { class: "icon-btn", href: "#/", "aria-label": "Zurück zu allen Videos", title: "Alle Videos" }, ico("back")),
      h("span", { class: "crumb-title", title: j.title, text: j.title }),
      h("span", { class: "crumb-meta", text: `· ${fmtDuration(j.duration_s)} · ${j.mode === "B" ? "Modus B" : "Modus A"}` }),
      (j.options?.platforms || []).length ? h("span", { class: "crumb-platforms", "aria-label": "Plattformen" },
        j.options.platforms.map((n) => h("span", { class: "badge accent", text: platformLabel(n) }))) : null),
  );
  S.el.top = h("div", { class: "review-top" });
  S.el.dirty = h("div");
  S.el.timeline = h("section", { class: "card timeline-wrap", "aria-label": "Zeitleiste des ganzen Videos" });
  S.el.notes = h("div");
  append(S.el.top, [S.el.dirty, S.el.timeline, S.el.notes]);
  S.el.list = h("aside", { class: "card cliplist", "aria-label": "Clips" });
  S.el.stage = h("section", { class: "stage", "aria-label": "Ausgewählter Clip" });
  S.el.playerCol = null; S.el.details = null; S.el.trim = null;
  rc($("#app"), h("div", { class: "review" }, S.el.top, h("div", { class: "review-body" }, S.el.list, S.el.stage)));
  renderTopArea();
  renderTimeline();
  renderNotes();
  renderList();
}

function clipById(id) { return S.job?.clips.find((c) => c.clip_id === id) || null; }
function visibleClips() {
  const f = S.filter, cs = S.job.clips;
  if (f === "pending") return cs.filter(isPending);
  if (f === "accepted") return cs.filter((c) => c.review === "accepted");
  if (f === "rejected") return cs.filter((c) => c.review === "rejected");
  if (f === "check") return cs.filter(needsCheck);
  return cs;
}

function renderAll() {
  if (S.page !== "review" || !S.job) return;
  renderTopArea(); renderTimeline(); renderList(); renderStage();
}

// ---------------------------------------------------------------- top area (dirty bar / render task)

function renderTopArea() {
  if (S.page !== "review" || !S.el.dirty) return;
  const t = Task.data;
  if (t && (t.job_id === S.jobId || (t.kind === "render" && !t.job_id))) {
    rc(S.el.dirty, taskPanel(t, {
      title: t.kind === "run" ? "Video wird verarbeitet" : "Clips werden neu gerendert",
      doneText: "Neu gerendert",
      onClose: () => { Task.stop(); renderTopArea(); },
    }));
    return;
  }
  if (S.job.busy) {
    rc(S.el.dirty, h("div", { class: "dirtybar" }, h("div", { class: "spinner" }),
      h("div", { class: "grow" }, h("strong", { text: "Für dieses Video läuft gerade eine Aufgabe." }),
        h("span", { class: "muted", text: " Du kannst weiter prüfen; neu rendern geht erst danach." })),
      h("button", { class: "btn sm", type: "button", onclick: refreshJob }, ico("refresh"), "Aktualisieren")));
    return;
  }
  if (!S.job.dirty) { rc(S.el.dirty, ); return; }
  const waiting = S.job.clips.filter((c) => !c.rendered && c.review !== "rejected").length;
  const btn = h("button", { class: "btn primary", type: "button", onclick: startRender }, ico("refresh"), "Neu rendern");
  rc(S.el.dirty, h("div", { class: "dirtybar", role: "region", "aria-label": "Nicht gerenderte Änderungen" },
    ico("info"),
    h("div", { class: "grow" },
      h("strong", { text: "Änderungen noch nicht gerendert" }),
      h("span", { class: "muted", text: waiting ? ` – ${waiting} ${waiting === 1 ? "Clip wartet" : "Clips warten"}. Nur geänderte Clips werden neu erstellt.` : " – Nur geänderte Clips werden neu erstellt." }),
      !S.job.options_known && h("div", { class: "muted small", text: "Hinweis: Für dieses ältere Video sind die ursprünglichen Einstellungen unbekannt, es gelten die heutigen Standardwerte." })),
    btn));
}

async function startRender() {
  if (Task.active) { toast("Es läuft schon eine Aufgabe. Bitte warten.", { type: "err" }); return; }
  try {
    const r = await api("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/render`);
    Task._logOpen = false;
    Task.start(r.task_id, "render");
    Task.data.job_id = S.jobId;
    renderTopArea();
  } catch (e) { toastErr(e); }
}

async function onRenderDone(t) {
  renderTopArea();
  if (t.state === "done") {
    toast("Fertig gerendert. Die neuen Videos sind geladen.");
    await refreshJob();
    clearTimeout(Task.hideTimer);
    Task.hideTimer = setTimeout(() => { if (Task.data?.task_id === t.task_id) { Task.stop(); renderTopArea(); } }, 5000);
  } else {
    toast(t.error || "Das Rendern ist fehlgeschlagen.", { type: "err" });
  }
}

/** Reload the job silently (keeps player when nothing changed). */
async function refreshJob() {
  if (!S.jobId) return;
  try {
    const job = await api("GET", `/api/jobs/${encodeURIComponent(S.jobId)}`);
    if (S.page !== "review" || job.job_id !== S.jobId) return;
    S.job = job;
    if (!clipById(S.sel)) S.sel = job.clips[0]?.clip_id || null;
    renderAll();
  } catch (e) { toastErr(e); }
}

function renderNotes() {
  const w = S.job.warnings || [];
  if (!w.length) { rc(S.el.notes, ); return; }
  rc(S.el.notes, h("details", { class: "notes" },
    h("summary", {}, ico("info"), `${w.length} ${w.length === 1 ? "Hinweis" : "Hinweise"} vom Verarbeiten`),
    h("ul", {}, w.map((x) => h("li", { text: x })))));
}

// ---------------------------------------------------------------- timeline

function renderTimeline() {
  const j = S.job, dur = j.duration_s || Math.max(1, ...j.clips.map((c) => c.end), ...j.moments.map((m) => m.end));
  const pct = (t) => `${clamp((t / dur) * 100, 0, 100)}%`;
  const tl = h("div", { class: "timeline" });

  if (j.heatmap?.length) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "heat");
    svg.setAttribute("viewBox", "0 0 1000 100");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    const max = Math.max(...j.heatmap.map((p) => p.value), 0.0001);
    const pts = j.heatmap.map((p) => [((p.start + p.end) / 2 / dur) * 1000, 100 - (p.value / max) * 92]);
    let d = `M0 100 L0 ${pts[0][1].toFixed(1)} `;
    for (const [x, y] of pts) d += `L${x.toFixed(1)} ${y.toFixed(1)} `;
    d += `L1000 ${pts[pts.length - 1][1].toFixed(1)} L1000 100 Z`;
    const area = document.createElementNS(ns, "path"); area.setAttribute("d", d); area.setAttribute("class", "area");
    const line = document.createElementNS(ns, "path");
    line.setAttribute("d", "M" + pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(" L"));
    line.setAttribute("class", "line");
    svg.append(area, line);
    tl.append(svg);
  }

  for (const m of j.moments) {
    const b = h("button", {
      class: "tl-moment", type: "button", style: { left: pct((m.start + m.end) / 2) },
      "aria-label": `Weiterer Moment: ${m.title}, ${fmtTime(m.start)}, Score ${m.score}`, "aria-haspopup": "dialog",
      title: `${m.title} · ${fmtTime(m.start)}`,
    });
    b.addEventListener("click", (ev) => { ev.stopPropagation(); momentPopover(m, b); });
    tl.append(b);
  }
  for (const c of j.clips) {
    const st = c.review;
    const b = h("button", {
      class: `tl-clip ${st} ${c.clip_id === S.sel ? "selected" : ""}`, type: "button",
      style: { left: pct(c.start), width: `max(5px, ${((c.end - c.start) / dur) * 100}%)` },
      "aria-label": `Clip ${c.title}, ${fmtTime(c.start)}, ${REVIEW_LABEL[st]}`, title: `${c.title} · ${fmtTime(c.start)} · ${REVIEW_LABEL[st]}`,
      onclick: () => select(c.clip_id),
    });
    tl.append(b);
  }

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => h("span", { style: { left: `${f * 100}%` }, text: fmtTime(f * dur) }));
  rc(S.el.timeline, 
    h("div", { class: "timeline-head" },
      h("strong", { style: { color: "var(--text-2)" }, text: "Ganzes Video" }),
      h("span", { class: "grow" }),
      h("div", { class: "legend", "aria-hidden": "true" },
        j.heatmap?.length ? h("span", {}, h("i", { style: { background: "var(--heat-line)" } }), "Meistgesehen") : null,
        h("span", {}, h("i", { style: { background: "var(--ok)" } }), "Angenommen"),
        h("span", {}, h("i", { style: { background: "color-mix(in srgb, var(--accent) 55%, var(--bg-elev))" } }), "Offen"),
        h("span", {}, h("i", { style: { background: "var(--warn-strong)" } }), "Bitte prüfen"),
        h("span", {}, h("i", { style: { background: "var(--text-3)", opacity: .45 } }), "Abgelehnt"),
        j.moments.length ? h("span", {}, h("i", { style: { border: "2px solid var(--text-3)", borderRadius: "50%", background: "var(--bg-elev)" } }), "Weitere Momente") : null)),
    tl,
    h("div", { class: "tl-axis", "aria-hidden": "true" }, ticks));
}

// ---------------------------------------------------------------- popovers

function closePop() {
  if (S.pop) {
    const anchor = S.pop._anchor;
    anchor?.setAttribute?.("aria-expanded", "false");
    anchor?.classList?.remove("active");
    S.pop.remove(); S.pop = null;
    return true;
  }
  return false;
}
function placePop() {
  const el = S.pop; if (!el) return;
  if (!el._anchor.isConnected) { closePop(); return; }
  const r = el._anchor.getBoundingClientRect();
  const pw = el.offsetWidth, ph = el.offsetHeight;
  const vw = document.documentElement.clientWidth;
  const left = clamp(r.left + r.width / 2 - pw / 2, 8, vw - pw - 8);
  let top = r.bottom + 8;
  if (top + ph > window.innerHeight - 8) top = Math.max(8, r.top - ph - 8);
  el.style.left = `${left}px`; el.style.top = `${top}px`;
}
function openPop(el, anchor, { focus } = {}) {
  closePop();
  el._anchor = anchor;
  anchor.setAttribute("aria-expanded", "true");
  document.body.append(el);
  S.pop = el;
  placePop();
  (focus ? $(focus, el) : el.querySelector("button, input"))?.focus();
}
document.addEventListener("mousedown", (ev) => {
  if (S.pop && !S.pop.contains(ev.target) && !S.pop._anchor?.contains(ev.target)) closePop();
});
window.addEventListener("resize", () => closePop());
document.addEventListener("scroll", (ev) => { if (S.pop && !S.pop.contains(ev.target)) placePop(); }, true);

function momentPopover(m, anchor) {
  const add = h("button", { class: "btn primary sm", type: "button" }, ico("plus"), "Als Clip hinzufügen");
  add.addEventListener("click", () => { closePop(); addMoment(m.id); });
  const el = h("div", { class: "popover", role: "dialog", "aria-label": `Moment ${m.title}` },
    h("div", { style: { display: "flex", gap: "10px", alignItems: "flex-start" } },
      scoreRing(m.score, true),
      h("div", { style: { minWidth: 0 } },
        h("h4", { text: m.title }),
        h("div", { class: "muted small tabular", text: `${fmtTime(m.start)} – ${fmtTime(m.end)} · ${fmtSec(m.end - m.start)}` }))),
    m.reason && h("p", { style: { marginTop: "8px" }, text: m.reason }),
    h("div", { class: "row" }, add, h("button", { class: "btn ghost sm", type: "button", text: "Schliessen", onclick: closePop })));
  openPop(el, anchor);
}

async function addMoment(id) {
  try {
    const clip = await api("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/moments/${encodeURIComponent(id)}`);
    S.job.moments = S.job.moments.filter((m) => m.id !== id);
    S.job.clips.push(clip);
    S.job.clips.sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
    S.job.dirty = true;
    if (S.filter !== "all" && S.filter !== "accepted") S.filter = "all";
    select(clip.clip_id);
    renderAll();
    toast("Als Clip hinzugefügt. Er wird beim nächsten Rendern erstellt.");
  } catch (e) { toastErr(e); }
}

// ---------------------------------------------------------------- clip list

function renderList() {
  const j = S.job, cs = j.clips;
  const counts = {
    all: cs.length, pending: cs.filter(isPending).length, accepted: cs.filter((c) => c.review === "accepted").length,
    rejected: cs.filter((c) => c.review === "rejected").length, check: cs.filter(needsCheck).length,
  };
  const chip = (key, label) => h("button", {
    class: "chip", type: "button", "aria-pressed": String(S.filter === key),
    onclick: () => { S.filter = key; renderList(); },
  }, label, h("span", { class: "count", text: counts[key] }));

  const vis = visibleClips();
  const rows = vis.map((c) => {
    const rank = cs.indexOf(c) + 1;
    return h("button", {
      class: `cliprow ${c.review}`, type: "button", "aria-current": String(c.clip_id === S.sel), "data-id": c.clip_id,
      onclick: () => select(c.clip_id),
    },
      h("span", { class: "rt" }, c.thumb ? h("img", { src: c.thumb, alt: "", loading: "lazy" }) : null),
      h("span", { class: "rb" },
        h("span", { class: "rtitle", text: c.title }),
        h("span", { class: "rmeta" },
          h("span", { class: `state-dot ${needsCheck(c) && isPending(c) ? "needs_review" : c.review}`, "aria-hidden": "true" }),
          h("span", { text: needsCheck(c) && isPending(c) ? "Bitte prüfen" : REVIEW_LABEL[c.review] }),
          h("span", { text: "·" }), h("span", { class: "tabular", text: fmtSec(c.duration_s ?? c.end - c.start) }),
          c.series && h("span", { text: `· Teil ${c.series.part}/${c.series.parts}` }),
          !c.rendered && h("span", { title: "Wird beim nächsten Rendern erstellt", text: "· neu" }),
        )),
      scoreRing(c.score, true),
      h("span", { class: "sr-only", text: `Rang ${rank}` }));
  });

  const scroll = h("div", { class: "cliplist-scroll" },
    rows.length ? rows : h("div", { class: "empty", style: { padding: "28px 12px" } },
      h("h3", { text: cs.length ? "Keine Clips in dieser Ansicht" : "Noch keine Clips" }),
      h("p", { class: "small", text: cs.length ? "Wähle oben einen anderen Filter." : "Füge unten oder in der Zeitleiste einen Moment hinzu." })));

  if (j.moments.length) {
    const ms = [...j.moments].sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
    const det = h("details", { open: S.momentsOpen || false },
      h("summary", { class: "listsec", style: { cursor: "pointer", listStyle: "none" } },
        h("span", { text: `Weitere Momente (${ms.length})` }), ico("chevron")),
      ms.map((m) => h("div", { class: "momentrow" },
        scoreRing(m.score, true),
        h("div", { class: "rb" },
          h("div", { class: "rtitle", title: m.title, text: m.title }),
          h("div", { class: "muted small tabular", text: `${fmtTime(m.start)} · ${fmtSec(m.end - m.start)}` })),
        h("button", { class: "icon-btn sm", type: "button", "aria-label": `«${m.title}» als Clip hinzufügen`, title: "Als Clip hinzufügen", onclick: () => addMoment(m.id) }, ico("plus")))));
    det.addEventListener("toggle", () => { S.momentsOpen = det.open; });
    scroll.append(det);
  }

  const prevScroll = S.el.list.querySelector(".cliplist-scroll")?.scrollTop || 0;
  rc(S.el.list, 
    h("div", { class: "cliplist-head" },
      h("div", { class: "cliplist-summary" },
        h("span", {}, h("strong", { text: counts.pending ? `${counts.pending} offen` : "Alles geprüft" }),
          h("span", { text: ` · ${counts.accepted} angenommen` })),
        h("span", { class: "muted", text: `${cs.length} Clips` })),
      h("div", { class: "chips", role: "group", "aria-label": "Filter" },
        chip("all", "Alle"), chip("pending", "Offen"), chip("accepted", "Angenommen"), chip("rejected", "Abgelehnt"),
        counts.check ? chip("check", "Bitte prüfen") : null)),
    scroll);
  scroll.scrollTop = prevScroll;
}

function scrollRowIntoView() {
  const row = S.el.list?.querySelector(`.cliprow[data-id="${CSS.escape(S.sel || "")}"]`);
  const box = row?.closest(".cliplist-scroll");
  if (!row || !box) return;
  // Scroll only the list, never the page.
  const top = row.offsetTop, bottom = top + row.offsetHeight;
  if (top < box.scrollTop) box.scrollTop = top - 6;
  else if (bottom > box.scrollTop + box.clientHeight) box.scrollTop = bottom - box.clientHeight + 6;
}

// ---------------------------------------------------------------- selection + navigation

function select(id, { fromHash = false, noScroll = false } = {}) {
  if (!clipById(id)) return;
  if (S.trim && S.trim.clipId !== id && trimIsDirty()) {
    if (!confirm("Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?")) return;
  }
  closePop();
  const changed = S.sel !== id;
  S.sel = id;
  S.titleEdit = false;
  if (!fromHash) history.replaceState(null, "", `#/job/${encodeURIComponent(S.jobId)}/${encodeURIComponent(id)}`);
  if (changed && S.trim) openTrim(id);
  renderList(); renderTimeline(); renderStage();
  if (!noScroll) scrollRowIntoView();
}

function step(dir) {
  const vis = visibleClips();
  if (!vis.length) return;
  const all = S.job.clips;
  let i = vis.findIndex((c) => c.clip_id === S.sel);
  if (i === -1) {
    const pos = all.findIndex((c) => c.clip_id === S.sel);
    const next = dir > 0 ? vis.find((c) => all.indexOf(c) > pos) : [...vis].reverse().find((c) => all.indexOf(c) < pos);
    if (next) select(next.clip_id);
    return;
  }
  const n = vis[clamp(i + dir, 0, vis.length - 1)];
  if (n && n.clip_id !== S.sel) select(n.clip_id);
}

function nextPendingAfter(id) {
  const vis = visibleClips(), all = S.job.clips;
  const pos = all.findIndex((c) => c.clip_id === id);
  const order = [...all.slice(pos + 1), ...all.slice(0, pos)];
  return order.find((c) => isPending(c) && vis.includes(c)) || null;
}

// ---------------------------------------------------------------- stage

function renderStage() {
  if (S.page !== "review") return;
  const c = clipById(S.sel);
  if (!c) {
    S.playerKey = null; S.el.playerCol = null; S.el.details = null; S.el.trim = null;
    rc(S.el.stage, h("div", { class: "card empty" },
      h("div", { class: "empty-icon" }, ico("film")),
      h("h3", { text: "Noch keine Clips" }),
      h("p", { text: S.job.moments.length ? "In der Zeitleiste oben findest du weitere Momente. Klicke auf einen Punkt, um ihn als Clip hinzuzufügen." : "Für dieses Video wurden keine Momente gefunden." })));
    return;
  }
  if (!S.el.playerCol || !S.el.stage.contains(S.el.playerCol)) {
    S.el.playerCol = h("div", { class: "player-col" });
    S.el.details = h("div", { class: "details" });
    S.el.trimSlot = h("div");
    rc(S.el.stage, h("div", { class: "card stage-main" }, S.el.playerCol, S.el.details), S.el.trimSlot);
    S.playerKey = null;
  }
  renderPlayer(c);
  renderSafeZone();
  renderDetails(c);
  renderTrim();
}

function renderPlayer(c) {
  const key = `${c.clip_id}|${c.video}|${c.thumb}`;
  if (S.playerKey === key) return;
  S.playerKey = key;
  const box = h("div", { class: "player" });
  if (c.video) {
    const v = h("video", {
      src: c.video, poster: c.thumb || undefined, controls: true, preload: "metadata", playsInline: true,
      "aria-label": `Clip-Video: ${c.title}`,
    });
    v.addEventListener("play", () => box.classList.add("playing"));
    v.addEventListener("pause", () => box.classList.remove("playing"));
    v.addEventListener("error", () => {
      if (!v.error) return;
      box.append(h("div", { class: "overlay" }, h("span", { class: "pill" }, ico("alert"), "Video konnte nicht geladen werden")));
    });
    box.append(v);
    if (autoplay && S._userInteracted) v.play().catch(() => {});
  } else {
    append(box, [
      c.thumb ? h("img", { src: c.thumb, alt: "" }) : null,
      h("div", { class: "overlay" }, h("span", { class: "pill" }, ico("refresh"), "Wird beim nächsten Rendern erstellt"))]);
  }
  const ap = h("input", { type: "checkbox", checked: autoplay });
  ap.addEventListener("change", () => {
    autoplay = ap.checked;
    try { localStorage.setItem("cf.autoplay", autoplay ? "1" : "0"); } catch { /* ignore */ }
  });
  const all = S.job.clips, pos = all.findIndex((x) => x.clip_id === c.clip_id);
  S.el.playerBox = box;
  S.el.safeCtl = h("div", { class: "safe-ctl", style: { maxWidth: "calc(var(--ph) * 9 / 16)" } });
  rc(S.el.playerCol, box,
    h("div", { class: "player-bar", style: { maxWidth: "calc(var(--ph) * 9 / 16)" } },
      h("label", { class: "switch", title: "Beim Wechseln automatisch abspielen" }, ap, "Auto-Play"),
      h("span", { class: "grow" }),
      h("span", { class: "clip-nav" },
        h("button", { class: "icon-btn sm", type: "button", "aria-label": "Vorheriger Clip (K)", title: "Vorheriger Clip (K)", onclick: () => step(-1) },
          h("span", { style: { display: "inline-grid", transform: "rotate(180deg)" } }, ico("chevron"))),
        h("span", { class: "tabular", text: `${pos + 1} / ${all.length}` }),
        h("button", { class: "icon-btn sm", type: "button", "aria-label": "Nächster Clip (J)", title: "Nächster Clip (J)", onclick: () => step(1) }, ico("chevron")))),
    S.el.safeCtl);
}

// ---------------------------------------------------------------- platforms + safe zone

function platformList() { return (S.job?.platforms?.length ? S.job.platforms : S.options?.platforms) || []; }
function platformLabel(name) {
  const p = platformList().find((x) => x.name === name) || (S.options?.platforms || []).find((x) => x.name === name);
  return p ? p.label : name;
}
function fmtMaxLen(s) { return s >= 120 ? `${Math.round(s / 60)} min` : `${s} s`; }
const hasZone = (z) => !!z && ["top", "bottom", "left", "right"].some((k) => (z[k] || 0) > 0.0001);

function lsGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function lsSet(k, v) { try { localStorage.setItem(k, v); } catch { /* storage blocked */ } }
let safeOn = lsGet("cf.safezone") === "1";

/** Format of the video in the player (key of clip.videos whose URL is clip.video). */
function shownFormat(c) {
  const e = Object.entries(c.videos || {}).find(([, u]) => u === c.video);
  return e ? e[0] : Object.keys(c.videos || {})[0] || "9x16";
}

/** Safe zone for a format: the job's own (from its platforms) or a preview pick from the presets. */
function zoneFor(fmt) {
  const own = S.job.safe_zones?.[fmt];
  if (own) return { safe: own, labels: own.platforms || [], fromJob: true, choices: [] };
  const choices = platformList().filter((p) => p.format === fmt && hasZone(p.safe));
  if (!choices.length) return null;
  const pick = choices.find((p) => p.name === lsGet(`cf.safezone.${fmt}`)) || choices[0];
  return { safe: pick.safe, labels: [pick.label], fromJob: false, choices, pick: pick.name };
}

function toggleSafe() {
  if (!S.el.safeCtl?.querySelector(".safe-btn")) return;
  safeOn = !safeOn;
  lsSet("cf.safezone", safeOn ? "1" : "0");
  renderSafeZone();
}

function renderSafeZone() {
  const c = clipById(S.sel), box = S.el.playerBox, ctl = S.el.safeCtl;
  if (!c || !box || !ctl) return;
  box.querySelector(".safezone")?.remove();
  const fmt = shownFormat(c);
  const z = zoneFor(fmt);
  if (!z) { rc(ctl); return; }
  const btn = h("button", {
    class: "safe-btn", type: "button", "aria-pressed": String(safeOn),
    title: "Zeigt, welche Bereiche auf der Plattform von Buttons und Text verdeckt werden (S)", onclick: toggleSafe,
  }, "Safe Zone", h("kbd", { text: "S" }));
  let pickBtn = null;
  if (!z.fromJob && z.choices.length) {
    pickBtn = h("button", { class: "safe-pick", type: "button", "aria-haspopup": "menu", "aria-label": `Plattform für die Safe Zone: ${z.labels[0]}` },
      z.labels[0], ico("chevron"));
    pickBtn.addEventListener("click", (ev) => { ev.stopPropagation(); safePicker(fmt, z, pickBtn); });
  }
  rc(ctl, btn, pickBtn);
  if (!safeOn) return;

  const sz = z.safe, pct = (v) => `${(v || 0) * 100}%`;
  const [fw, fh] = fmt.split("x").map(Number);
  const bw = box.clientWidth, bh = box.clientHeight;
  const scale = Math.min(bw / (fw || 9), bh / (fh || 16));
  const w = (fw || 9) * scale, hgt = (fh || 16) * scale;
  const layer = h("div", {
    class: "safezone", "aria-hidden": "true",
    style: { width: `${w}px`, height: `${hgt}px`, left: `${(bw - w) / 2}px`, top: `${(bh - hgt) / 2}px` },
  },
    h("i", { class: "sz-shade", style: { top: 0, left: 0, right: 0, height: pct(sz.top) } }),
    h("i", { class: "sz-shade", style: { bottom: 0, left: 0, right: 0, height: pct(sz.bottom) } }),
    h("i", { class: "sz-shade", style: { top: pct(sz.top), bottom: pct(sz.bottom), left: 0, width: pct(sz.left) } }),
    h("i", { class: "sz-shade", style: { top: pct(sz.top), bottom: pct(sz.bottom), right: 0, width: pct(sz.right) } }),
    h("i", { class: "sz-box", style: { top: pct(sz.top), bottom: pct(sz.bottom), left: pct(sz.left), right: pct(sz.right) } }),
    h("span", { class: "sz-label", style: { top: `calc(${pct(sz.top)} + 6px)`, left: `calc(${pct(sz.left)} + 6px)` } },
      hasZone(sz) ? `Sicherer Bereich · ${z.labels.join(", ")}` : `${z.labels.join(", ")}: nichts verdeckt`));
  box.append(layer);
}

function safePicker(fmt, z, anchor) {
  const el = h("div", { class: "popover safe-menu", role: "menu", "aria-label": "Plattform für die Safe Zone" },
    h("div", { class: "muted small", style: { marginBottom: "6px" }, text: `Safe Zone zeigen für (${fmtFormat(fmt)}):` }),
    z.choices.map((p) => h("button", {
      class: "menu-item", type: "button", role: "menuitemradio", "aria-checked": String(p.name === z.pick),
      onclick: () => {
        lsSet(`cf.safezone.${fmt}`, p.name);
        closePop();
        if (!safeOn) { safeOn = true; lsSet("cf.safezone", "1"); }
        renderSafeZone();
      },
    }, h("span", { class: "grow", text: p.label }), p.name === z.pick ? ico("check") : null)),
    h("p", { class: "small", style: { marginTop: "8px" } }, "Nur zur Ansicht. Damit die Untertitel in der Safe Zone bleiben, die Plattform beim neuen Video wählen."));
  openPop(el, anchor);
}
window.addEventListener("resize", () => { if (safeOn && S.page === "review") renderSafeZone(); });

function currentVideo() { return S.el.playerCol?.querySelector("video") || null; }

function renderDetails(c) {
  const d = S.el.details;
  const pending = isPending(c);

  // Title (inline edit)
  let titleBlock;
  if (S.titleEdit) {
    const inp = h("input", { class: "input", value: c.title, maxLength: 120, "aria-label": "Titel" });
    const save = () => saveTitle(c, inp.value);
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); save(); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); S.titleEdit = false; renderDetails(c); }
    });
    titleBlock = h("div", { class: "title-edit" }, inp,
      h("button", { class: "btn primary", type: "button", onclick: save }, "Speichern"),
      h("button", { class: "btn ghost", type: "button", onclick: () => { S.titleEdit = false; renderDetails(c); } }, "Abbrechen"));
    queueMicrotask(() => { inp.focus(); inp.select(); });
  } else {
    titleBlock = h("div", { class: "title-view" },
      h("h2", { text: c.title }),
      h("button", { class: "icon-btn sm", type: "button", "aria-label": "Titel bearbeiten (T)", title: "Titel bearbeiten (T)", onclick: () => { S.titleEdit = true; renderDetails(c); } }, ico("edit")));
  }

  const badges = h("div", { class: "eyebrow" },
    needsCheck(c) && isPending(c) ? h("span", { class: "badge warn" }, ico("alert"), "Bitte prüfen")
      : h("span", { class: `badge ${c.review === "accepted" ? "ok" : c.review === "rejected" ? "" : "accent"} dot`, text: REVIEW_LABEL[c.review] }),
    c.series && h("span", { class: "badge accent", title: "Teil einer Serie", text: `Teil ${c.series.part}/${c.series.parts}` }),
    c.origin === "user" && h("span", { class: "badge", text: "Von dir hinzugefügt" }),
    c.edited && h("span", { class: "badge", text: "Bearbeitet" }),
    !c.rendered && h("span", { class: "badge warn", text: c.video ? "Änderung noch nicht gerendert" : "Noch nicht gerendert" }));

  const changedTimes = Math.abs(c.start - c.ai_start) > 0.01 || Math.abs(c.end - c.ai_end) > 0.01;
  const times = h("div", { class: "times" },
    changedTimes ? `${fmtPrecise(c.start)} – ${fmtPrecise(c.end)}` : `${fmtTime(c.start)} – ${fmtTime(c.end)}`,
    ` · ${fmtSec(c.duration_s ?? c.end - c.start)}`,
    changedTimes ? h("span", { text: ` · KI-Vorschlag: ${fmtPrecise(c.ai_start)} – ${fmtPrecise(c.ai_end)}` }) : null);

  // Quality
  let quality = null;
  const q = c.quality;
  if (q) {
    const warn = q.status === "needs_review";
    const parts = Object.entries(q.parts || {});
    quality = h("div", { class: `check-box ${warn ? "warn" : ""}` },
      h("div", { class: "check-head" },
        ico(warn ? "alert" : "check"),
        h("span", { class: "grow", text: warn ? "Bitte prüfen" : "Qualitätsprüfung bestanden" }),
        h("span", { class: "tabular", title: "Qualitätsnote", text: `Qualität ${Math.round(q.total)}/100` })),
      q.issues?.length ? h("ul", { class: "issues" }, q.issues.map((x) => h("li", { text: x }))) : null,
      parts.length ? h("div", { class: "parts" }, parts.map(([k, v]) => h("div", { class: "part" },
        h("div", { class: "part-row" }, h("span", { text: partLabel(k) }), h("span", { class: "tabular", text: Math.round(v) })),
        h("div", { class: "part-bar" }, h("i", { style: { width: `${clamp(v, 0, 100)}%` } }))))) : null,
      q.rounds > 1 ? h("div", { class: "muted small", style: { marginTop: "6px" }, text: `${q.rounds} Verbesserungsrunden` }) : null);
  }

  // Actions
  const acc = h("button", { class: "btn accept", type: "button", "aria-pressed": String(c.review === "accepted"), onclick: () => decide(c.clip_id, c.review === "accepted" ? "proposed" : "accepted") },
    ico("check"), c.review === "accepted" ? "Angenommen" : "Annehmen", h("kbd", { text: "A" }));
  const rej = h("button", { class: "btn reject", type: "button", "aria-pressed": String(c.review === "rejected"), onclick: () => decide(c.clip_id, c.review === "rejected" ? "proposed" : "rejected") },
    ico("x"), c.review === "rejected" ? "Abgelehnt" : "Ablehnen", h("kbd", { text: "X" }));
  const sub = h("div", { class: "actions-sub" },
    h("button", { class: "btn sm", type: "button", "aria-expanded": String(!!S.trim), onclick: () => toggleTrim() }, ico("scissors"), S.trim ? "Editor schliessen" : "Zeiten & Text", h("kbd", { text: "E" })),
    !pending && h("button", { class: "btn ghost sm", type: "button", title: "Entscheid zurücknehmen (U)", onclick: () => decide(c.clip_id, "proposed") }, ico("undo"), "Zurücksetzen"),
    c.edited && h("button", { class: "btn ghost sm", type: "button", title: "Zeiten und Titel der KI wiederherstellen", onclick: () => resetClip(c) }, ico("refresh"), "KI-Version wiederherstellen"));

  // Downloads
  let downloads = null;
  const plats = Object.entries(c.platforms || {});
  const platUrls = new Set(plats.map(([, u]) => u));
  const vids = Object.entries(c.videos || {}).filter(([, u]) => !platUrls.has(u));
  if (c.review === "accepted" && (vids.length || plats.length)) {
    const rank = S.job.clips.indexOf(c) + 1;
    const base = `${String(rank).padStart(2, "0")}_${slug(c.title)}`;
    downloads = h("div", { class: "downloads" },
      h("span", { class: "label", text: "Herunterladen:" }),
      plats.map(([n, url]) => h("a", { class: "btn sm", href: url, download: `${base}_${n}.mp4`, title: `Datei für ${platformLabel(n)}` }, ico("download"), platformLabel(n))),
      vids.map(([f, url]) => h("a", { class: "btn sm", href: url, download: `${base}_${f}.mp4` }, ico("download"), fmtFormat(f))),
      !c.rendered && h("span", { class: "hint", text: "(alte Version – bitte zuerst neu rendern)" }));
  } else if (c.review === "accepted") {
    downloads = h("div", { class: "hint" }, ico("info"), "Download erscheint nach dem Rendern.");
  }

  rc(d, 
    h("div", { class: "details-top" },
      h("div", { class: "grow" }, badges, titleBlock, times),
      scoreRing(c.score)),
    h("div", { class: "actions" }, h("div", { class: "decide" }, acc, rej), sub),
    downloads,
    (c.platform_issues || []).length ? h("div", { class: "check-box warn" },
      h("div", { class: "check-head" }, ico("alert"), h("span", { class: "grow", text: "Passt nicht ganz zur Plattform" })),
      h("ul", { class: "issues" }, c.platform_issues.map((x) => h("li", { text: x })))) : null,
    c.reason && h("div", {},
      h("div", { class: "reason-label" }, ico("sparkle"), "Warum die KI diesen Moment gewählt hat"),
      h("p", { class: "reason", text: c.reason })),
    quality,
    c.video && !c.rendered ? h("div", { class: "hint" }, ico("info"), "Das Video zeigt noch die alte Version. Deine Änderungen erscheinen nach «Neu rendern».") : null,
  );
}

// ---------------------------------------------------------------- clip changes

function replaceClip(updated) {
  const i = S.job.clips.findIndex((c) => c.clip_id === updated.clip_id);
  if (i >= 0) S.job.clips[i] = updated;
  if (S.job.clips.some((c) => !c.rendered)) S.job.dirty = true;
}

async function patchClip(clip, body, optimistic) {
  const before = structuredClone(clip);
  if (optimistic) { optimistic(clip); renderAll(); }
  try {
    const updated = await api("PATCH", `/api/jobs/${encodeURIComponent(S.jobId)}/clips/${encodeURIComponent(clip.clip_id)}`, body);
    replaceClip(updated);
    renderAll();
    return updated;
  } catch (e) {
    replaceClip(before);
    renderAll();
    throw e;
  }
}

async function decide(id, review, { advance = true, quiet = false } = {}) {
  const c = clipById(id);
  if (!c) return;
  const prev = c.review;
  if (prev === review) return;
  const nxt = advance && review !== "proposed" ? nextPendingAfter(id) : null;
  try {
    const p = patchClip(c, { review }, (x) => { x.review = review; });
    if (nxt) select(nxt.clip_id);
    await p;
    if (!quiet) {
      const label = { accepted: "Angenommen", rejected: "Abgelehnt", proposed: "Entscheid zurückgenommen" }[review];
      toast(`${label}: «${c.title}»`, {
        action: review !== "proposed" ? { label: "Rückgängig", fn: () => { decide(id, prev === "needs_review" ? "proposed" : prev, { advance: false, quiet: true }); select(id); } } : null,
      });
      if (!S.job.clips.some(isPending) && review !== "proposed") {
        setTimeout(() => toast(S.job.dirty ? "Alle Clips geprüft. Jetzt noch «Neu rendern»." : "Alle Clips geprüft. Die angenommenen Clips kannst du jetzt herunterladen."), 400);
      }
    }
  } catch (e) {
    toastErr(e);
    select(id);
  }
}

async function saveTitle(c, value) {
  const title = value.trim();
  S.titleEdit = false;
  if (!title || title === c.title) { renderDetails(clipById(c.clip_id)); return; }
  try {
    await patchClip(c, { title }, (x) => { x.title = title; x.edited = true; x.rendered = false; });
    toast("Titel gespeichert.");
  } catch (e) { toastErr(e); }
}

async function resetClip(c) {
  try {
    await patchClip(c, { reset: true });
    if (S.trim && S.trim.clipId === c.clip_id) openTrim(c.clip_id);
    toast("KI-Version wiederhergestellt.");
  } catch (e) { toastErr(e); }
}

// ================================================================ TRIM EDITOR

const PAD = 20;     // seconds of transcript before/after the clip
const NUDGE = 0.5;

function trimIsDirty() {
  const t = S.trim; if (!t) return false;
  const c = clipById(t.clipId); if (!c) return false;
  return Math.abs(t.start - c.start) > 0.001 || Math.abs(t.end - c.end) > 0.001;
}

function toggleTrim() {
  if (S.trim) closeTrim();
  else if (S.sel) {
    openTrim(S.sel);
    renderDetails(clipById(S.sel));
    requestAnimationFrame(() => S.el.trim?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  }
}
function closeTrim() {
  if (trimIsDirty() && !confirm("Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?")) return;
  closePop();
  S.trim = null;
  S.el.trim = null;
  rc(S.el.trimSlot, );
  const c = clipById(S.sel); if (c) renderDetails(c);
}

function openTrim(id) {
  const c = clipById(id);
  if (!c) return;
  const dur = S.job.duration_s || c.end + PAD;
  S.trim = {
    clipId: id, start: c.start, end: c.end,
    from: Math.max(0, c.start - PAD), to: Math.min(dur, c.end + PAD),
    words: null, sentences: new Set(), loading: true, error: null,
    preview: null, previewState: "loading", previewMsg: null, previewLoadedFor: null,
  };
  S.el.trim = null;
  renderTrim();
  loadWords();
  loadPreview(S.trim.start, false);
}

async function loadWords() {
  const t = S.trim; if (!t) return;
  t.loading = true; renderTranscript();
  try {
    const r = await api("GET", `/api/jobs/${encodeURIComponent(S.jobId)}/words?start=${t.from.toFixed(2)}&end=${t.to.toFixed(2)}`);
    if (S.trim !== t) return;
    t.words = r.words || [];
    t.sentences = new Set((r.sentences || []).map((x) => round3(x)));
    t.error = null;
  } catch (e) {
    if (S.trim !== t) return;
    t.error = e.message;
  }
  t.loading = false;
  renderTranscript();
}

function extendRange(side) {
  const t = S.trim; if (!t) return;
  const dur = S.job.duration_s || t.to + PAD;
  if (side < 0) t.from = Math.max(0, t.from - PAD); else t.to = Math.min(dur, t.to + PAD);
  loadWords();
}

function renderTrim() {
  const t = S.trim;
  if (!t) { rc(S.el.trimSlot, ); return; }
  if (!S.el.trim || S.el.trim._clip !== t.clipId) {
    const c = clipById(t.clipId);
    S.el.previewBox = h("div", { class: "preview-player" });
    S.el.edges = h("div", { class: "edges" });
    S.el.length = h("div");
    S.el.trimActions = h("div", { class: "trim-actions" });
    S.el.transcript = h("div", { class: "transcript", role: "group", "aria-label": "Transkript – Wort anklicken für Start, Ende oder Korrektur" });
    S.el.trim = h("section", { class: "card trim", "aria-label": "Zeiten und Text bearbeiten" },
      h("div", { class: "trim-head" },
        h("span", { class: "task-icon run", style: { width: "30px", height: "30px", color: "var(--accent-text)" } }, ico("scissors")),
        h("div", { class: "grow" },
          h("h3", { text: "Zeiten und Text bearbeiten" }),
          h("div", { class: "muted small", text: `«${c.title}» – Wort anklicken, um den Start oder das Ende zu setzen oder es zu korrigieren.` })),
        h("button", { class: "icon-btn", type: "button", "aria-label": "Editor schliessen (Esc)", title: "Schliessen (Esc)", onclick: closeTrim }, ico("x"))),
      h("div", { class: "trim-grid" },
        h("div", { class: "preview" }, S.el.previewBox, S.el.edges, S.el.length, S.el.trimActions),
        h("div", { class: "transcript-col" },
          h("div", { class: "transcript-tools" },
            h("span", { class: "grow" }, h("span", { class: "wd in first last", style: { cursor: "default", padding: "0 6px" }, text: "im Clip" }), "  ",
              h("span", { class: "wd fixed", style: { cursor: "default" }, text: "korrigiert" }), "  ",
              h("span", { class: "sent", "aria-hidden": "true" }), "Satzanfang (guter Schnittpunkt)")),
          S.el.transcript)));
    S.el.trim._clip = t.clipId;
    rc(S.el.trimSlot, S.el.trim);
    renderPreviewBox();
  }
  renderEdges();
  renderTranscript();
}

function renderEdges() {
  const t = S.trim; if (!t || !S.el.edges) return;
  const c = clipById(t.clipId);
  const o = S.options || { min_s: 20, max_s: 60 };
  const len = t.end - t.start;
  const bad = len < o.min_s || len > o.max_s;
  const delta = (a, b) => {
    const d = Math.round((a - b) * 10) / 10;
    return Math.abs(d) < 0.05 ? null : h("span", { class: "muted small", text: ` ${d > 0 ? "+" : "−"}${fmtSec(Math.abs(d))}` });
  };
  const edge = (label, which) => {
    const val = t[which];
    return h("div", { class: "edge" },
      h("div", { class: "edge-label", text: label }),
      h("div", { class: `edge-time ${Math.abs(val - c[which]) > 0.001 ? "changed" : ""}` }, fmtPrecise(val), delta(val, c[which])),
      h("div", { class: "nudges" },
        h("button", { class: "btn sm", type: "button", "aria-label": `${label} ${NUDGE} Sekunden früher`, onclick: () => nudge(which, -NUDGE) }, `−${String(NUDGE).replace(".", ",")} s`),
        h("button", { class: "btn sm", type: "button", "aria-label": `${label} ${NUDGE} Sekunden später`, onclick: () => nudge(which, NUDGE) }, `+${String(NUDGE).replace(".", ",")} s`)));
  };
  rc(S.el.edges, edge("Start", "start"), edge("Ende", "end"));

  const fill = clamp((len / o.max_s) * 100, 0, 100);
  rc(S.el.length, h("div", { class: `length ${bad ? "bad" : ""}` },
    h("div", { style: { flex: 1 } },
      h("div", { style: { display: "flex", justifyContent: "space-between", alignItems: "baseline" } },
        h("span", {}, "Länge ", h("strong", { text: fmtSec(len) })),
        h("span", { class: "small", text: bad ? (len < o.min_s ? `Zu kurz – mindestens ${o.min_s} s` : `Zu lang – höchstens ${o.max_s} s`) : `erlaubt ${o.min_s}–${o.max_s} s` })),
      h("div", { class: "lenbar", role: "meter", "aria-valuemin": 0, "aria-valuemax": o.max_s, "aria-valuenow": Math.round(len), "aria-label": "Länge" },
        h("i", { style: { width: `${fill}%` } }),
        h("span", { style: { position: "absolute", left: `${(o.min_s / o.max_s) * 100}%`, top: "-3px", bottom: "-3px", width: "2px", background: "var(--text-3)", borderRadius: "2px" }, title: `Minimum ${o.min_s} s` })))));

  const dirty = trimIsDirty();
  const aiDiff = (Math.abs(t.start - c.ai_start) > 0.001 || Math.abs(t.end - c.ai_end) > 0.001)
    && (Math.abs(c.start - c.ai_start) > 0.001 || Math.abs(c.end - c.ai_end) > 0.001);
  const save = h("button", { class: "btn primary", type: "button", disabled: !dirty || bad, onclick: saveTrim }, ico("check"), "Zeiten speichern");
  rc(S.el.trimActions,
    h("div", { class: "trim-actions-row" },
      h("button", { class: "btn", type: "button", onclick: () => playPreview(), disabled: t.previewState === "none" }, ico("play"), "Vorschau"),
      h("span", { class: "grow" }),
      save),
    (aiDiff || dirty) && h("div", { class: "trim-actions-row secondary" },
      dirty && h("button", { class: "btn ghost sm", type: "button", onclick: () => { t.start = c.start; t.end = c.end; renderEdges(); renderTranscript(); } }, ico("undo"), "Änderung verwerfen"),
      aiDiff && h("button", { class: "btn ghost sm", type: "button", title: `KI-Zeiten: ${fmtPrecise(c.ai_start)} – ${fmtPrecise(c.ai_end)}`, onclick: () => { t.start = c.ai_start; t.end = c.ai_end; renderEdges(); renderTranscript(); } }, ico("sparkle"), "KI-Zeiten einsetzen")));
}

function nudge(which, d) {
  const t = S.trim; if (!t) return;
  const dur = S.job.duration_s || Infinity;
  const v = round3(clamp(t[which] + d, 0, dur));
  if (which === "start" && v >= t.end - 1) return;
  if (which === "end" && v <= t.start + 1) return;
  t[which] = v;
  if (v < t.from + 2 && t.from > 0) extendRange(-1);
  if (v > t.to - 2 && t.to < dur) extendRange(1);
  renderEdges(); renderTranscript();
}

function setEdge(which, w) {
  const t = S.trim; if (!t) return;
  if (which === "start") {
    if (w.start >= t.end - 1) { toast("Der Start muss vor dem Ende liegen.", { type: "err" }); return; }
    t.start = w.start;
  } else {
    if (w.end <= t.start + 1) { toast("Das Ende muss nach dem Start liegen.", { type: "err" }); return; }
    t.end = w.end;
  }
  renderEdges(); renderTranscript();
}

async function saveTrim() {
  const t = S.trim; if (!t) return;
  const c = clipById(t.clipId);
  try {
    const u = await patchClip(c, { start: round3(t.start), end: round3(t.end) });
    if (S.trim === t) { t.start = u.start; t.end = u.end; renderEdges(); renderTranscript(); }
    toast("Zeiten gespeichert. Sie gelten ab dem nächsten Rendern.");
  } catch (e) { toastErr(e); }
}

// ---- transcript

function renderTranscript() {
  const t = S.trim, box = S.el.transcript;
  if (!t || !box) return;
  if (t.error) {
    rc(box, h("div", { class: "error-box" }, ico("alert"), h("div", {},
      h("strong", { text: "Das Transkript konnte nicht geladen werden." }), h("p", { text: t.error }),
      h("button", { class: "btn sm", type: "button", style: { marginTop: "8px" }, onclick: loadWords }, "Nochmals versuchen"))));
    return;
  }
  if (!t.words) {
    rc(box, ...[90, 100, 80, 95, 60].map((w) => h("div", { class: "skel", style: { height: "14px", width: `${w}%`, margin: "10px 0" } })));
    return;
  }
  if (!t.words.length) {
    rc(box, h("p", { class: "muted", text: "In diesem Bereich wurde nichts gesprochen." }));
    return;
  }
  const prevScroll = box.scrollTop;
  const first = !box.querySelector(".wd");
  const frag = document.createDocumentFragment();
  const dur = S.job.duration_s || Infinity;
  if (t.from > 0) frag.append(h("button", { class: "btn ghost sm more", type: "button", onclick: () => extendRange(-1), disabled: t.loading }, `Früheren Text laden (${PAD} s)`));
  let firstIn = -1, lastIn = -1;
  t.words.forEach((w, i) => { if (w.start >= t.start - 0.01 && w.end <= t.end + 0.01) { if (firstIn < 0) firstIn = i; lastIn = i; } });
  let prevEnd = null;
  t.words.forEach((w, i) => {
    if (prevEnd !== null && w.start - prevEnd >= 1.5) frag.append(h("span", { class: "gap", "aria-hidden": "true", text: `· ${Math.round(w.start - prevEnd)} s Pause ·` }));
    if (t.sentences.has(round3(w.start)) && i > 0) frag.append(h("span", { class: "sent", "aria-hidden": "true" }));
    const inside = i >= firstIn && i <= lastIn && firstIn >= 0;
    const removed = w.w === "" && w.orig;
    const cls = ["wd", inside && "in", i === firstIn && "first", i === lastIn && "last", w.orig !== null && w.orig !== undefined && "fixed", removed && "removed"].filter(Boolean).join(" ");
    const b = h("button", {
      class: cls, type: "button", "data-i": i,
      title: `${fmtPrecise(w.start)}${w.orig ? ` · vorher: «${w.orig}»` : ""}`,
      "aria-label": `${removed ? w.orig + " (entfernt)" : w.w}, ${fmtPrecise(w.start)}${inside ? ", im Clip" : ""}${w.orig ? ", korrigiert" : ""}`,
      "aria-haspopup": "dialog",
      text: removed ? w.orig : w.w,
    });
    b.addEventListener("click", () => wordPopover(i, b));
    frag.append(b, "​");
    prevEnd = w.end;
  });
  if (t.to < dur) frag.append(h("button", { class: "btn ghost sm more", type: "button", onclick: () => extendRange(1), disabled: t.loading }, `Späteren Text laden (${PAD} s)`));
  rc(box, frag);
  if (first) {
    const fw = box.querySelector(".wd.first");
    if (fw) box.scrollTop = Math.max(0, fw.offsetTop - 60);
  } else box.scrollTop = prevScroll;
}

function wordPopover(i, anchor) {
  const t = S.trim; const w = t.words[i];
  anchor.classList.add("active");
  const shown = w.w === "" && w.orig ? "" : w.w;
  const inp = h("input", { class: "input", value: shown, "aria-label": "Richtige Schreibweise", placeholder: "leer = aus Untertiteln entfernen" });
  const form = h("form", {}, inp, h("button", { class: "btn primary sm", type: "submit" }, "Korrigieren"));
  form.addEventListener("submit", (e) => { e.preventDefault(); fixWord(i, inp.value.trim()); });
  inp.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closePop(); anchor.focus(); } });
  const el = h("div", { class: "popover wordpop", role: "dialog", "aria-label": `Wort «${w.w || w.orig}»` },
    h("div", { class: "word", text: shown || "(entfernt)" }),
    h("div", { class: "orig tabular" }, fmtPrecise(w.start), w.orig ? ` · Original: «${w.orig}»` : ""),
    h("div", { class: "grid2" },
      h("button", { class: "btn sm", type: "button", onclick: () => { closePop(); setEdge("start", w); anchor.focus(); } }, "Start hier"),
      h("button", { class: "btn sm", type: "button", onclick: () => { closePop(); setEdge("end", w); anchor.focus(); } }, "Ende hier"),
      h("button", { class: "btn ghost sm", type: "button", style: { gridColumn: "span 2" }, disabled: t.previewState === "none", onclick: () => { closePop(); playPreview(w.start, true); } }, ico("play"), "Ab hier anhören")),
    form,
    w.orig ? h("button", { class: "btn ghost sm", type: "button", style: { marginTop: "6px", width: "100%" }, onclick: () => fixWord(i, w.orig) }, ico("undo"), "Original wiederherstellen") : null);
  openPop(el, anchor, { focus: ".grid2 button" });
}

async function fixWord(i, value) {
  const t = S.trim; const w = t.words[i];
  const current = w.w;
  if (value === current) { closePop(); return; }
  const original = w.orig ?? w.w;
  closePop();
  const before = { ...w };
  w.w = value;
  w.orig = value === original ? null : original;
  renderTranscript();
  try {
    await api("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/words`, { edits: [{ start: w.start, w: value }] });
    toast(value === original ? "Original wiederhergestellt." : value === "" ? "Wort aus den Untertiteln entfernt." : `Korrigiert: «${value}»`);
    refreshJob();
  } catch (e) {
    Object.assign(w, before);
    renderTranscript();
    toastErr(e);
  }
}

// ---- 16:9 source preview

async function loadPreview(at, thenPlay) {
  const t = S.trim; if (!t) return null;
  try {
    const end = Math.max(t.end, at + 1);
    const p = await api("GET", `/api/jobs/${encodeURIComponent(S.jobId)}/preview?start=${at.toFixed(2)}&end=${end.toFixed(2)}`);
    if (S.trim !== t) return null;
    t.preview = p; t.previewState = "ok"; t.previewMsg = null;
  } catch (e) {
    if (S.trim !== t) return null;
    t.preview = null;
    t.previewState = e.status === 404 ? "none" : "error";
    t.previewMsg = e.message;
  }
  renderPreviewBox(thenPlay ? null : at);
  renderEdges();
  return t.preview;
}

function renderPreviewBox(seekTo) {
  const t = S.trim, box = S.el.previewBox;
  if (!t || !box) return;
  if (t.previewState === "loading") { rc(box, h("div", { class: "overlay" }, h("div", { class: "spinner" }))); return; }
  if (t.previewState !== "ok") {
    rc(box, h("div", { class: "overlay" }, h("p", {},
      h("strong", { text: "Vorschau hier nicht möglich" }),
      t.previewState === "none"
        ? "Bei diesem Video ist an dieser Stelle nur der Ton geladen (Modus B). Deine neuen Zeiten werden trotzdem gespeichert und beim Rendern verwendet."
        : (t.previewMsg || "Das Quellvideo konnte nicht geladen werden."))));
    return;
  }
  let v = box.querySelector("video");
  if (!v || v.dataset.url !== t.preview.url) {
    v = h("video", { controls: true, preload: "auto", playsInline: true, "aria-label": "Vorschau aus dem Originalvideo" });
    v.dataset.url = t.preview.url;
    v.src = t.preview.url;
    v.addEventListener("timeupdate", onPreviewTime);
    rc(box, v);
  }
  if (seekTo !== undefined && seekTo !== null) {
    const go = () => { v.currentTime = Math.max(0, seekTo - (t.preview.offset || 0)); };
    if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
  }
}

function onPreviewTime(ev) {
  const t = S.trim, v = ev.target;
  if (!t || !t.preview) return;
  const src = v.currentTime + (t.preview.offset || 0);
  if (t.stopAt && src >= t.stopAt) { v.pause(); t.stopAt = null; }
  const box = S.el.transcript; if (!box || !t.words) return;
  let idx = -1;
  for (let i = 0; i < t.words.length; i++) { if (t.words[i].start <= src + 0.02) idx = i; else break; }
  const old = box.querySelector(".wd.playing");
  const now = idx >= 0 && src <= t.words[idx].end + 0.6 ? box.querySelector(`.wd[data-i="${idx}"]`) : null;
  if (old !== now) { old?.classList.remove("playing"); now?.classList.add("playing"); }
}

async function playPreview(from, toEnd) {
  const t = S.trim; if (!t) return;
  const start = typeof from === "number" ? from : t.start;
  // Ask again with the start we play from (mode B: another section may hold it).
  const p = await loadPreview(start, true);
  if (!p) return;
  const v = S.el.previewBox.querySelector("video"); if (!v) return;
  t.stopAt = toEnd === true ? t.end : t.end;
  const go = () => {
    v.currentTime = Math.max(0, start - (p.offset || 0));
    v.play().catch(() => {});
  };
  if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
  currentVideo()?.pause();
}

// ================================================================ keyboard

document.addEventListener("pointerdown", () => { S._userInteracted = true; }, { capture: true });

document.addEventListener("keydown", (e) => {
  S._userInteracted = true;
  const help = $("#help-dialog");
  if (help.open) return;
  if (e.key === "Escape") {
    if (closePop()) { e.preventDefault(); return; }
    if (S.titleEdit) { S.titleEdit = false; renderDetails(clipById(S.sel)); return; }
    if (S.trim && !isTyping(e.target)) { closeTrim(); return; }
    return;
  }
  if (isTyping(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "?" || (e.shiftKey && e.code === "Slash")) { e.preventDefault(); openHelp(); return; }
  if (S.page !== "review" || !S.job) return;
  if (S.pop && e.key !== " ") return;
  const c = clipById(S.sel);
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  const onButton = e.target?.tagName === "BUTTON" || e.target?.tagName === "A";
  switch (k) {
    case "j": case "ArrowDown": e.preventDefault(); step(1); break;
    case "k": case "ArrowUp": e.preventDefault(); step(-1); break;
    case "a": if (c) { e.preventDefault(); decide(c.clip_id, "accepted"); } break;
    case "x": case "r": if (c) { e.preventDefault(); decide(c.clip_id, "rejected"); } break;
    case "u": if (c && !isPending(c)) { e.preventDefault(); decide(c.clip_id, "proposed"); } break;
    case "e": if (c) { e.preventDefault(); toggleTrim(); } break;
    case "s": if (c) { e.preventDefault(); toggleSafe(); } break;
    case "t": if (c) { e.preventDefault(); S.titleEdit = true; renderDetails(c); } break;
    case " ": {
      if (onButton) return;   // let Space activate the focused button
      e.preventDefault();
      const pv = S.trim && S.el.previewBox?.querySelector("video");
      const v = pv && !pv.paused ? pv : (S.trim && pv && pv.dataset.active ? pv : currentVideo());
      if (S.trim && pv && (pv === document.activeElement || !currentVideo())) { pv.paused ? playPreview() : pv.pause(); break; }
      if (v) v.paused ? v.play().catch(() => {}) : v.pause();
      break;
    }
    default: break;
  }
});

function openHelp() {
  const d = $("#help-dialog");
  if (!d.open) d.showModal();
}
$("#help-btn").addEventListener("click", openHelp);
$("#help-dialog").addEventListener("click", (e) => {
  if (e.target.closest("[data-close]") || e.target === e.currentTarget) e.currentTarget.close();
});

// ================================================================ start

route();
