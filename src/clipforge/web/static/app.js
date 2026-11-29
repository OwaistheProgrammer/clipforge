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
    else if (k === "style" && typeof v === "object") {
      // Custom properties ("--p") need setProperty; Object.assign silently drops them.
      for (const [sk, sv] of Object.entries(v)) {
        if (sv === null || sv === undefined) continue;
        if (sk.startsWith("--")) el.style.setProperty(sk, String(sv)); else el.style[sk] = sv;
      }
    }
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

// ---------------------------------------------------------------- task watcher (one render at a time)

const isOpenState = (s) => s === "queued" || s === "running";
const isEndState = (s) => s === "done" || s === "failed" || s === "cancelled";

const Task = {
  id: null, data: null, timer: null, onUpdate: null, onDone: null, hideTimer: null, _confirm: false,
  start(id, kind) {
    this.stop();
    this.id = id;
    this.data = { task_id: id, kind, state: "queued", step: null, log: [], started: null, created: Date.now() / 1000 };
    this.notify();
    this.poll();
  },
  async poll() {
    if (!this.id) return;
    const id = this.id;
    try {
      const t = await api("GET", `/api/tasks/${encodeURIComponent(id)}`);
      if (this.id !== id) return;          // switched to another task meanwhile
      this.data = t;
      this.notify();
      if (isEndState(t.state)) {
        const cb = this.onDone; this.timer = null; this._confirm = false;
        cb && cb(t);
        return;
      }
    } catch (e) {
      if (this.id !== id) return;
      if (e.status === 404) { this.data = { ...this.data, state: "failed", error: "Die Aufgabe ist nicht mehr bekannt (Server neu gestartet?)." }; this.notify(); return; }
    }
    this.timer = setTimeout(() => this.poll(), this.data?.state === "queued" ? 2000 : 1300);
  },
  notify() { this.onUpdate && this.onUpdate(this.data); },
  stop() { clearTimeout(this.timer); clearTimeout(this.hideTimer); this.timer = null; this.id = null; this.data = null; this._confirm = false; },
  get active() { return !!this.data && isOpenState(this.data.state); },
};

const STEP_LABEL = {
  ingest: "Video wird geladen", download: "Video wird heruntergeladen", probe: "Video wird untersucht",
  audio: "Ton wird vorbereitet", transcribe: "Transkribieren (Whisper)", signals: "Lachen und Reaktionen werden gesucht",
  select: "KI wählt Momente", boundaries: "Schnittpunkte werden gesetzt", titles: "Titel werden geschrieben",
  cliffhanger: "Teaser für den nächsten Teil", fetch_sections: "Abschnitte werden geladen", sections: "Abschnitte werden geladen",
  track: "Gesichter werden verfolgt", reframe: "Bildausschnitt wird berechnet", subs: "Eingebrannte Untertitel werden geprüft",
  captions: "Untertitel werden erstellt", render: "Clips werden gerendert", plate: "Vorschau wird erstellt",
  qc: "Qualität wird geprüft", critic: "KI-Kritiker schaut die Clips an", critic_one: "KI-Kritiker schaut die Clips an",
  quality: "Verbesserungsrunde", score: "Noten werden berechnet", export: "Export-Ordner wird erstellt",
};
// Steps that can take minutes (cancel waits for them).
const SLOW_STEPS = new Set(["select", "titles", "critic", "critic_one", "cliffhanger", "transcribe", "download"]);

function humanStep(step, kind, jobId, state) {
  if (!step) {
    if (state === "queued") return "Wartet in der Warteschlange";
    return kind === "run" ? "Wird vorbereitet …" : "Startet …";
  }
  const parts = String(step).split(":");
  const clipName = (id) => {
    const c = (!jobId || jobId === S.jobId) ? S.job?.clips?.find((x) => x.clip_id === id) : null;
    return c ? `«${c.title}»` : id;
  };
  const base = STEP_LABEL[parts[0]] || step;
  if (parts.length >= 2) {
    if (parts[0] === "render") return `Rendern Clip ${clipName(parts[1])}${parts[2] ? ` (${fmtFormat(parts[2])})` : ""}`;
    if (parts[0] === "captions") return `Untertitel für Clip ${clipName(parts[1])}`;
    if (parts[0] === "critic" && /^r\d+$/.test(parts[1])) return `${base} (Runde ${parts[1].slice(1)})`;
    if (STEP_LABEL[parts[0]] && /^c\d+/.test(parts[1])) return `${base} (Clip ${clipName(parts[1])})`;
    return `${base} – ${parts.slice(1).join(" ")}`;
  }
  return base;
}

/** "3:07" or "1:02:03". */
function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60), ss = sec % 60;
  const p = (n) => String(n).padStart(2, "0");
  return hh ? `${hh}:${p(mm)}:${p(ss)}` : `${mm}:${p(ss)}`;
}

/** Text for a waiting task: where it is and when it starts. */
function waitText(t) {
  const q = Q.data;
  const runningOther = (q?.tasks || []).some((x) => x.state === "running" && x.task_id !== t.task_id);
  if (q?.paused) return "Die Warteschlange ist pausiert. Mit «Fortsetzen» geht es weiter.";
  if (t.position === 1) return runningOther ? "Startet, sobald die laufende Aufgabe fertig ist." : "Startet gleich …";
  if (t.position > 1) return `Vorher ${t.position - 1 === 1 ? "kommt noch 1 Aufgabe" : `kommen noch ${t.position - 1} Aufgaben`}.`;
  return "Wartet auf den Start …";
}

/** The progress card used on the review page (render or run of this job). */
function taskPanel(t, { title, onClose, doneText, doneAction, onCancel, hint }) {
  const running = t.state === "running", queued = t.state === "queued", open = running || queued;
  const now = Date.now() / 1000;
  const elapsed = running || t.ended ? Math.max(0, (t.ended || now) - (t.started || t.ended || now)) : 0;
  let iconBox, titleText, stepText;
  if (queued) {
    iconBox = h("div", { class: "task-icon wait" }, ico("queue"));
    titleText = t.position ? `In der Warteschlange, Platz ${t.position}` : "In der Warteschlange";
    stepText = waitText(t);
  } else if (running) {
    iconBox = h("div", { class: "task-icon run" }, h("div", { class: "spinner" }));
    titleText = title;
    stepText = t.cancel ? "Wird abgebrochen – stoppt nach dem aktuellen Schritt …" : humanStep(t.step, t.kind, t.job_id, t.state);
  } else if (t.state === "cancelled") {
    iconBox = h("div", { class: "task-icon idle" }, ico("stop"));
    titleText = "Abgebrochen";
    stepText = "Bereits fertige Schritte bleiben gespeichert.";
  } else {
    const ok = t.state === "done";
    iconBox = h("div", { class: `task-icon ${ok ? "ok" : "bad"}` }, ico(ok ? "check" : "alert"));
    titleText = ok ? doneText : "Das hat leider nicht geklappt";
    stepText = ok ? "Alles fertig." : (t.error || "Unbekannter Fehler");
  }
  let cancelUi = null;
  if (open && onCancel && !t.cancel) {
    cancelUi = Task._confirm && running
      ? h("span", { class: "task-confirm" },
        h("button", { class: "btn sm danger", type: "button", onclick: () => { Task._confirm = false; onCancel(t); } }, "Ja, abbrechen"),
        h("button", { class: "btn ghost sm", type: "button", onclick: () => { Task._confirm = false; Task.notify(); } }, "Nein"))
      : h("button", {
        class: "btn ghost sm", type: "button", title: queued ? "Aus der Warteschlange nehmen" : "Aufgabe abbrechen",
        onclick: () => { if (running) { Task._confirm = true; Task.notify(); } else onCancel(t); },
      }, ico("x"), "Abbrechen");
  }
  const head = h("div", { class: "task-head" },
    iconBox,
    h("div", { class: "grow" },
      h("div", { class: "task-title", text: titleText }),
      h("div", { class: "task-step", title: stepText, text: stepText }),
    ),
    !queued && h("span", { class: "task-time", text: fmtClock(elapsed) }),
    t.state === "done" && doneAction,
    open && h("button", { class: "btn ghost sm task-qlink", type: "button", onclick: () => openQueue(), title: "Alle Aufgaben ansehen" }, ico("queue"), h("span", { text: "Warteschlange" })),
    cancelUi,
    !open && onClose && h("button", { class: "icon-btn sm", type: "button", "aria-label": "Schliessen", onclick: onClose }, ico("x")),
  );
  const confirmNote = Task._confirm && running && !t.cancel
    ? h("p", { class: "task-note warn" }, ico("info"), cancelNote(t)) : null;
  const cancelNoteEl = running && t.cancel ? h("p", { class: "task-note" }, ico("info"), cancelNote(t)) : null;
  const hintEl = hint && open ? h("p", { class: "task-note" }, ico("info"), hint) : null;
  const prog = h("div", { class: `progress ${queued ? "waiting" : t.state === "done" ? "done" : t.state === "failed" ? "failed" : t.state === "cancelled" ? "stopped" : ""}` }, h("i"));
  const logLines = (t.log || []).slice(-60);
  const det = queued ? null : h("details", { class: "notes", style: { marginTop: "10px" } },
    h("summary", {}, ico("chevron"), `Protokoll (${(t.log || []).length} Zeilen)`),
    h("div", { class: "log", text: logLines.join("\n") || "Noch keine Einträge." }),
  );
  if (det) {
    if (Task._logOpen) det.open = true;
    det.addEventListener("toggle", () => { Task._logOpen = det.open; });
  }
  const card = h("div", { class: `task ${queued ? "is-waiting" : ""}`, "aria-live": "polite" }, head, prog, confirmNote, cancelNoteEl, hintEl, det);
  queueMicrotask(() => { const l = $(".log", card); if (l) l.scrollTop = l.scrollHeight; });
  return card;
}

/** What happens after "Abbrechen" on a running task. */
function cancelNote(t) {
  const base = String(t.step || "").split(":")[0];
  const slow = SLOW_STEPS.has(base);
  return `Die Aufgabe stoppt nach dem aktuellen Schritt${slow ? ` («${STEP_LABEL[base] || base}»). Das kann einige Minuten dauern` : ""}. Fertige Schritte bleiben gespeichert.`;
}

async function cancelTask(t, { quiet = false } = {}) {
  try {
    const r = await api("POST", `/api/tasks/${encodeURIComponent(t.task_id)}/cancel`);
    if (!quiet) {
      toast(r.state === "cancelled" ? "Aus der Warteschlange genommen."
        : "Wird abgebrochen. Die Aufgabe stoppt nach dem aktuellen Schritt.");
    }
    if (Task.id === r.task_id) { Task.data = { ...Task.data, ...r, log: Task.data?.log || [] }; Task.notify(); if (isEndState(r.state)) { clearTimeout(Task.timer); Task.timer = null; Task.onDone && Task.onDone(Task.data); } }
    qKick();
    return r;
  } catch (e) { toastErr(e); qKick(); return null; }
}

// ---------------------------------------------------------------- queue (M14)

const KIND_LABEL = { run: "Neues Video", render: "Neu rendern", plate: "Vorschau" };
const KIND_RUN_TITLE = { run: "Video wird verarbeitet", render: "Clips werden neu gerendert", plate: "Vorschau wird erstellt" };

const Q = {
  data: null, err: null, timer: null, prev: null, busyKey: null, logs: {}, openLogs: new Set(),
  confirm: null, showAllDone: false, structKey: null, polling: false,
};

function qDrawer() { return $("#queue-drawer"); }
function qIsOpen() { return !!qDrawer()?.open; }

function openQueue() {
  const d = qDrawer();
  closePop();
  if (!d.open) { d.showModal(); d.append($("#toasts")); }   // toasts stay visible above the modal
  Q.structKey = null;
  qRender();
  qKick();
}

function qKick() { clearTimeout(Q.timer); Q.timer = setTimeout(qPoll, 60); }

async function qPoll() {
  clearTimeout(Q.timer);
  if (Q.polling) { Q.timer = setTimeout(qPoll, 400); return; }
  Q.polling = true;
  try {
    const data = await api("GET", "/api/queue");
    Q.err = null;
    qOnData(data);
    if (qIsOpen()) await qFetchLogs();
  } catch (e) {
    Q.err = e.message;
    qRender();
  } finally {
    Q.polling = false;
  }
  const tasks = Q.data?.tasks || [];
  const running = tasks.some((t) => t.state === "running");
  const waiting = tasks.some((t) => t.state === "queued");
  let ms = 10000;
  if (qIsOpen() || running) ms = 1500;
  else if (waiting) ms = Q.data?.paused ? 5000 : 2000;
  if (Q.err) ms = 5000;
  if (document.hidden) ms = Math.max(ms, 8000);
  Q.timer = setTimeout(qPoll, ms);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) qKick(); });

function qOnData(data) {
  const before = Q.prev;
  Q.data = data;
  const now = new Map(data.tasks.map((t) => [t.task_id, t]));
  if (before) {
    let reloadJobs = false;
    for (const t of data.tasks) {
      const old = before.get(t.task_id);
      if (!old) continue;
      if (t.kind === "run" && t.job_id && !old.job_id) reloadJobs = true;      // the new job folder exists now
      if (!isOpenState(old.state) || !isEndState(t.state)) continue;
      if (t.kind === "run") {
        reloadJobs = true;
        if (t.state === "done") {
          toast(`Video fertig: ${shortLabel(t)}`, t.job_id ? { action: { label: "Clips prüfen", fn: () => { location.hash = `#/job/${encodeURIComponent(t.job_id)}`; } }, timeout: 9000 } : {});
        } else if (t.state === "failed") {
          toast(`Video konnte nicht verarbeitet werden: ${shortLabel(t)}`, { type: "err", action: { label: "Details", fn: openQueue } });
        }
      } else if (t.kind === "render" && Task.id !== t.task_id && t.job_id !== S.jobId) {
        if (t.state === "done") toast(`Neu gerendert: ${shortLabel(t)}`, { action: { label: "Öffnen", fn: () => { location.hash = `#/job/${encodeURIComponent(t.job_id)}`; } } });
        else if (t.state === "failed") toast(`Rendern fehlgeschlagen: ${shortLabel(t)}`, { type: "err", action: { label: "Details", fn: openQueue } });
      }
    }
    if (reloadJobs && S.page === "jobs" && S.el.jobList) loadJobList(S.el.jobList, { quiet: true });
  }
  Q.prev = now;
  qSyncBusy();
  qAttachTask();
  if (S.page === "review") renderTopArea();
  if (S.page === "editor" && S.ed?.el?.busy) { S.ed.memo.busy = null; edRenderBusy(); edRenderMsg(); }
  qRenderBadge();
  qRenderStrip();
  qRender();
}

/** The running task of a job, from the queue (null: nothing runs there). */
function qRunningOn(jobId) {
  return (Q.data?.tasks || []).find((t) => t.state === "running" && t.job_id === jobId) || null;
}
/** Edits are refused only while a task RUNS on the job. */
function jobBusy(jobId, fallback) {
  if (!Q.data) return !!fallback;
  return !!qRunningOn(jobId);
}

/** When a task starts or stops on the open job, reload it (busy lock, new videos). */
function qSyncBusy() {
  const key = (Q.data?.tasks || []).filter((t) => t.state === "running").map((t) => `${t.task_id}:${t.job_id}`).join(",");
  const old = Q.busyKey;
  Q.busyKey = key;
  if (old === null || old === key) return;
  const touched = (k) => k.split(",").some((x) => x.endsWith(`:${S.jobId}`));
  if (!S.jobId || !(touched(old) || touched(key))) return;
  if (S.page === "review" && S.job) {
    // A render watched by Task refreshes itself when done; only resync the lock here.
    if (S.job.busy !== jobBusy(S.jobId, S.job.busy)) refreshJob();
    else renderTopArea();
  } else if (S.page === "editor" && S.ed?.st) {
    edReload();
  }
}

function shortLabel(t) {
  let s = String((t.kind === "run" && t.job_title) || t.label || "").replace(/^Vorschau:\s*/, "");
  if (!s) s = KIND_LABEL[t.kind] || t.kind;
  if (t.kind === "run" && !/^https?:/i.test(s)) s = s.split(/[\\/]/).pop() || s;   // file: just the name
  return s.length > 70 ? `${s.slice(0, 67)}…` : s;
}

function qCounts() {
  const tasks = Q.data?.tasks || [];
  return {
    running: tasks.filter((t) => t.state === "running").length,
    waiting: tasks.filter((t) => t.state === "queued").length,
    done: tasks.filter((t) => isEndState(t.state)).length,
  };
}

function qRenderBadge() {
  const btn = $("#queue-btn"), badge = $("#queue-badge");
  if (!btn) return;
  const c = qCounts(), n = c.running + c.waiting, paused = !!Q.data?.paused;
  badge.hidden = n === 0 && !paused;
  badge.textContent = n ? String(n) : "";
  badge.classList.toggle("paused", paused);
  btn.classList.toggle("active", c.running > 0);
  btn.classList.toggle("paused", paused);
  const parts = [];
  if (c.running) parts.push("1 läuft");
  if (c.waiting) parts.push(`${c.waiting} ${c.waiting === 1 ? "wartet" : "warten"}`);
  if (paused) parts.push("pausiert");
  const desc = parts.length ? parts.join(", ") : "nichts zu tun";
  btn.title = `Warteschlange: ${desc}`;
  btn.setAttribute("aria-label", `Warteschlange öffnen (${desc})`);
}

/** Small summary on the start page (replaces the old single task card). */
function qRenderStrip() {
  const slot = S.el.jobsQueue;
  if (S.page !== "jobs" || !slot || !slot.isConnected) return;
  const tasks = Q.data?.tasks || [];
  const run = tasks.find((t) => t.state === "running");
  const waiting = tasks.filter((t) => t.state === "queued");
  const paused = !!Q.data?.paused;
  if (!run && !waiting.length) { rc(slot); slot._key = null; return; }
  const key = JSON.stringify([run?.task_id, run?.cancel, run?.kind, run?.label, run?.started, waiting.length, paused]);
  if (slot._key === key && slot.firstChild) {          // same card: only the step text changes
    const st = run && slot.querySelector(`[data-qf="step:${run.task_id}"]`);
    if (st) st.textContent = humanStep(run.step, run.kind, run.job_id, run.state);
    return;
  }
  slot._key = key;
  const more = waiting.length ? `${waiting.length} ${waiting.length === 1 ? "wartet" : "warten"}` : "";
  const openBtn = h("button", { class: "btn sm", type: "button", onclick: openQueue }, ico("queue"), "Warteschlange");
  let card;
  if (run) {
    const since = run.started || Date.now() / 1000;
    card = h("div", { class: "qstrip" },
      h("div", { class: "task-icon run" }, h("div", { class: "spinner" })),
      h("div", { class: "grow" },
        h("div", { class: "qstrip-title" },
          h("span", { class: "badge accent", text: KIND_LABEL[run.kind] || run.kind }),
          h("span", { class: "qstrip-label", title: run.label, text: shortLabel(run) })),
        h("div", { class: "task-step", "data-qf": `step:${run.task_id}`,
          text: run.cancel ? "Wird abgebrochen …" : humanStep(run.step, run.kind, run.job_id, run.state) })),
      h("span", { class: "task-time", "data-since": since, text: fmtClock(Date.now() / 1000 - since) }),
      more && h("span", { class: `badge ${paused ? "warn" : ""}`, text: paused ? `${more} · pausiert` : more }),
      openBtn);
  } else {
    card = h("div", { class: "qstrip" },
      h("div", { class: "task-icon wait" }, ico(paused ? "pause" : "queue")),
      h("div", { class: "grow" },
        h("div", { class: "qstrip-title", text: paused ? `Pausiert – ${more}` : `${more} in der Warteschlange` }),
        h("div", { class: "task-step", text: paused ? "Nichts startet, bis du fortsetzt." : "Startet gleich …" })),
      paused && h("button", { class: "btn sm primary", type: "button", onclick: () => qPause(false) }, ico("play"), "Fortsetzen"),
      openBtn);
  }
  rc(slot, card);
}

// ---- queue actions
async function qPause(paused) {
  try {
    const data = await api("POST", "/api/queue/pause", { paused });
    const running = (data.tasks || []).some((t) => t.state === "running");
    toast(paused ? (running ? "Pausiert. Die laufende Aufgabe wird noch fertig." : "Pausiert. Nichts Neues startet.") : "Fortgesetzt.");
    qOnData(data);
  } catch (e) { toastErr(e); }
}
async function qMove(t, to) {
  try { qOnData(await api("POST", `/api/tasks/${encodeURIComponent(t.task_id)}/move`, { to })); }
  catch (e) { toastErr(e); qKick(); }
}
async function qDelete(t) {
  try { await api("DELETE", `/api/tasks/${encodeURIComponent(t.task_id)}`); qKick(); }
  catch (e) { toastErr(e); qKick(); }
}
async function qRetry(t) {
  try { await api("POST", `/api/tasks/${encodeURIComponent(t.task_id)}/retry`); toast("Wieder eingereiht."); qKick(); }
  catch (e) { toastErr(e); qKick(); }
}
async function qClear() {
  try {
    const r = await api("POST", "/api/queue/clear");
    toast(r.removed ? `${r.removed} ${r.removed === 1 ? "Eintrag" : "Einträge"} entfernt.` : "Nichts zu entfernen.");
    qKick();
  } catch (e) { toastErr(e); }
}
async function qFetchLogs() {
  const live = new Set((Q.data?.tasks || []).map((t) => t.task_id));
  for (const id of [...Q.openLogs]) {
    if (!live.has(id)) { Q.openLogs.delete(id); continue; }
    const t = Q.data.tasks.find((x) => x.task_id === id);
    if (Q.logs[id] && isEndState(t.state) && Q.logs[id].final) continue;   // finished: fetched once is enough
    try {
      const full = await api("GET", `/api/tasks/${encodeURIComponent(id)}`);
      Q.logs[id] = { lines: full.log || [], final: isEndState(full.state) };
      qPatchLog(id);
    } catch { /* ignore */ }
  }
}
function qPatchLog(id) {
  const el = document.querySelector(`#queue-body [data-log="${id}"]`);
  if (!el) return;
  const atEnd = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  const lines = Q.logs[id]?.lines;
  el.textContent = lines ? (lines.slice(-200).join("\n") || "Noch keine Einträge.") : "Wird geladen …";
  if (atEnd) el.scrollTop = el.scrollHeight;
}

// ---- drawer
function qOpenHref(t) {
  if (!t.job_id) return null;
  if (t.kind === "plate" && t.clip_id) return `#/job/${encodeURIComponent(t.job_id)}/${encodeURIComponent(t.clip_id)}/edit`;
  return `#/job/${encodeURIComponent(t.job_id)}`;
}

function qLogDetails(t, label) {
  const det = h("details", { class: "notes q-log" },
    h("summary", {}, ico("chevron"), label),
    h("div", { class: "log", "data-log": t.task_id, text: "Wird geladen …" }));
  if (Q.openLogs.has(t.task_id)) det.open = true;
  det.addEventListener("toggle", () => {
    if (det.open) { Q.openLogs.add(t.task_id); qPatchLog(t.task_id); qFetchLogs(); }
    else Q.openLogs.delete(t.task_id);
  });
  return det;
}

function qRunningCard(t) {
  const since = t.started || Date.now() / 1000;
  const last = (t.log || []).slice(-1)[0] || "";
  const confirming = Q.confirm === t.task_id && !t.cancel;
  let actions;
  if (t.cancel) {
    actions = h("p", { class: "task-note" }, h("span", { class: "spinner sm" }), h("span", {}, h("strong", { text: "Wird abgebrochen. " }), cancelNote(t)));
  } else if (confirming) {
    actions = h("div", { class: "q-confirm" },
      h("p", { class: "task-note warn" }, ico("info"), cancelNote(t)),
      h("div", { class: "q-confirm-btns" },
        h("button", { class: "btn sm danger", type: "button", "data-qkey": `yes:${t.task_id}`, onclick: () => { Q.confirm = null; cancelTask(t); } }, "Ja, abbrechen"),
        h("button", { class: "btn ghost sm", type: "button", "data-qkey": `no:${t.task_id}`, onclick: () => { Q.confirm = null; qRender(true); } }, "Weiterlaufen lassen")));
  } else {
    actions = h("div", { class: "q-run-actions" },
      t.job_id && h("a", { class: "btn ghost sm", href: qOpenHref(t), onclick: () => qDrawer().close() }, "Öffnen"),
      h("button", { class: "btn sm", type: "button", "data-qkey": `cancel:${t.task_id}`, onclick: () => { Q.confirm = t.task_id; qRender(true); queueMicrotask(() => $(`#queue-body [data-qkey="no:${t.task_id}"]`)?.focus()); } }, ico("x"), "Abbrechen"));
  }
  return h("div", { class: "q-run" },
    h("div", { class: "q-run-head" },
      h("div", { class: "task-icon run" }, h("div", { class: "spinner" })),
      h("div", { class: "grow" },
        h("div", { class: "q-meta" }, h("span", { class: "badge accent", text: KIND_LABEL[t.kind] || t.kind }),
          t.note && h("span", { class: "badge", text: t.note })),
        h("div", { class: "q-label", title: t.label, text: shortLabel(t) })),
      h("span", { class: "task-time", "data-since": since, text: fmtClock(Date.now() / 1000 - since) })),
    h("div", { class: "q-step", "data-qf": `step:${t.task_id}`, text: t.cancel ? "Wird abgebrochen …" : humanStep(t.step, t.kind, t.job_id, t.state) }),
    h("div", { class: "progress" }, h("i")),
    h("div", { class: "q-last", "data-qf": `last:${t.task_id}`, title: last, text: last || "…" }),
    actions,
    qLogDetails(t, "Ganzes Protokoll"));
}

function qWaitRow(t, i, n) {
  const btn = (name, label, to, disabled) => h("button", {
    class: "icon-btn sm", type: "button", "aria-label": label, title: label, disabled,
    "data-qkey": `${to}:${t.task_id}`, onclick: () => qMove(t, to),
  }, ico(name));
  const sub = t.position === 1 ? (Q.data?.paused ? "Als Nächstes, sobald du fortsetzt." : waitText(t)) : (t.note || (t.kind === "plate" ? "Vorschauen kommen vor anderen Aufgaben." : ""));
  return h("li", { class: "q-row" },
    h("span", { class: "q-pos", "aria-label": `Platz ${t.position}`, text: t.position }),
    h("div", { class: "grow" },
      h("div", { class: "q-meta" }, h("span", { class: "badge", text: KIND_LABEL[t.kind] || t.kind }),
        t.note && t.position === 1 && h("span", { class: "badge", text: t.note })),
      h("div", { class: "q-label", title: t.label, text: shortLabel(t) }),
      sub && h("div", { class: "q-sub", text: sub })),
    h("div", { class: "q-tools" },
      btn("top", "Ganz nach vorne", "top", i === 0),
      btn("up", "Nach vorne", "up", i === 0),
      btn("down", "Nach hinten", "down", i === n - 1),
      h("button", { class: "icon-btn sm q-x", type: "button", "aria-label": "Aus der Warteschlange nehmen", title: "Aus der Warteschlange nehmen",
        "data-qkey": `cancel:${t.task_id}`, onclick: () => cancelTask(t) }, ico("x"))));
}

function qDoneRow(t) {
  const ok = t.state === "done", bad = t.state === "failed";
  const dur = t.started && t.ended ? fmtClock(t.ended - t.started) : null;
  const when = t.ended ? fmtDate(new Date(t.ended * 1000).toISOString()) : "";
  const stateText = ok ? "Fertig" : bad ? "Fehler" : t.started ? "Abgebrochen" : "Abgebrochen, nie gestartet";
  const href = ok || t.kind !== "plate" ? qOpenHref(t) : null;
  return h("li", { class: `q-row done ${t.state}` },
    h("div", { class: `task-icon sm ${ok ? "ok" : bad ? "bad" : "idle"}` }, ico(ok ? "check" : bad ? "alert" : "stop")),
    h("div", { class: "grow" },
      h("div", { class: "q-label", title: t.label, text: shortLabel(t) }),
      h("div", { class: "q-sub" }, [KIND_LABEL[t.kind] || t.kind, stateText, dur, when].filter(Boolean).join(" · ")),
      bad && t.error && h("div", { class: "q-err", text: t.error }),
      (bad || t.state === "cancelled") && (t.log || []).length ? qLogDetails(t, "Protokoll") : null),
    h("div", { class: "q-tools" },
      href && h("a", { class: "btn ghost sm", href, "data-qkey": `open:${t.task_id}`, onclick: () => qDrawer().close() }, "Öffnen"),
      !ok && h("button", { class: "icon-btn sm", type: "button", "aria-label": "Nochmals versuchen", title: "Nochmals versuchen",
        "data-qkey": `retry:${t.task_id}`, onclick: () => qRetry(t) }, ico("refresh")),
      h("button", { class: "icon-btn sm", type: "button", "aria-label": "Aus der Liste entfernen", title: "Aus der Liste entfernen",
        "data-qkey": `del:${t.task_id}`, onclick: () => qDelete(t) }, ico("trash"))));
}

/** Draw the drawer. Volatile text (step, last log line, time) is patched in place to keep clicks and focus. */
function qRender(force) {
  if (!qIsOpen()) return;
  const body = $("#queue-body"), sub = $("#queue-sub");
  const data = Q.data;
  if (!data) {
    if (Q.err) rc(body, h("div", { class: "error-box" }, ico("alert"), h("div", {}, h("strong", { text: "Die Warteschlange konnte nicht geladen werden." }), h("p", { text: Q.err }))));
    else rc(body, h("div", { class: "q-loading" }, h("div", { class: "spinner" }), "Wird geladen …"));
    return;
  }
  const tasks = data.tasks || [];
  const run = tasks.filter((t) => t.state === "running");
  const wait = tasks.filter((t) => t.state === "queued");
  const done = tasks.filter((t) => isEndState(t.state));
  const structKey = JSON.stringify([data.paused, Q.err, Q.confirm, Q.showAllDone,
    tasks.map((t) => [t.task_id, t.state, t.position, t.cancel, t.note, t.label, t.job_title, t.job_id, t.error, t.ended, (t.log || []).length > 0])]);
  if (!force && structKey === Q.structKey) { qPatchVolatile(); return; }
  Q.structKey = structKey;

  const c = qCounts();
  sub.textContent = c.running || c.waiting
    ? [c.running && "1 läuft", c.waiting && `${c.waiting} ${c.waiting === 1 ? "wartet" : "warten"}`].filter(Boolean).join(" · ")
    : "Gerade nichts zu tun.";

  const focusKey = document.activeElement?.closest?.("#queue-body") ? document.activeElement.dataset?.qkey : null;
  const scroll = body.scrollTop;

  const pauseBox = data.paused
    ? h("div", { class: "q-pause on", role: "status" },
      ico("pause"),
      h("div", { class: "grow" }, h("strong", { text: "Pausiert" }),
        h("p", { text: run.length ? "Die laufende Aufgabe wird noch fertig, danach wartet alles." : "Nichts Neues startet, bis du fortsetzt." })),
      h("button", { class: "btn sm primary", type: "button", "data-qkey": "pause", onclick: () => qPause(false) }, ico("play"), "Fortsetzen"))
    : h("div", { class: "q-pause" },
      h("div", { class: "grow" }, h("strong", { text: "Läuft automatisch" }),
        h("p", { text: "Pausieren: Die laufende Aufgabe wird fertig, danach wartet alles." })),
      h("button", { class: "btn sm", type: "button", "data-qkey": "pause", onclick: () => qPause(true) }, ico("pause"), "Pausieren"));

  const sections = [Q.err && h("p", { class: "q-warn" }, ico("alert"), `Keine Verbindung: ${Q.err}`), pauseBox];

  if (!run.length && !wait.length) {
    sections.push(h("div", { class: "q-empty" },
      h("div", { class: "empty-icon" }, ico("queue")),
      h("strong", { text: "Nichts in der Warteschlange" }),
      h("p", { text: "Neue Videos, «Neu rendern» und Vorschauen erscheinen hier. Du kannst mehrere Videos auf einmal einreihen – sie laufen nacheinander." })));
  }
  if (run.length) {
    sections.push(h("section", { class: "q-sec", "aria-label": "Läuft gerade" },
      h("h3", { class: "q-h" }, "Läuft gerade"), run.map(qRunningCard)));
  }
  if (wait.length) {
    sections.push(h("section", { class: "q-sec", "aria-label": "Wartet" },
      h("h3", { class: "q-h" }, `Wartet`, h("span", { class: "q-count", text: wait.length })),
      h("ol", { class: "q-list" }, wait.map((t, i) => qWaitRow(t, i, wait.length)))));
  }
  if (done.length) {
    const shown = Q.showAllDone ? done : done.slice(0, 15);
    sections.push(h("section", { class: "q-sec", "aria-label": "Erledigt" },
      h("div", { class: "q-h-row" },
        h("h3", { class: "q-h" }, "Erledigt", h("span", { class: "q-count", text: done.length })),
        h("button", { class: "btn ghost sm", type: "button", "data-qkey": "clear", onclick: qClear }, ico("trash"), "Erledigte entfernen")),
      h("ul", { class: "q-list" }, shown.map(qDoneRow)),
      done.length > shown.length && h("button", { class: "btn ghost sm q-more", type: "button", "data-qkey": "more", onclick: () => { Q.showAllDone = true; qRender(true); } },
        `Alle ${done.length} anzeigen`)));
  }
  rc(body, ...sections);
  body.scrollTop = scroll;
  for (const id of Q.openLogs) qPatchLog(id);
  if (focusKey) body.querySelector(`[data-qkey="${CSS.escape(focusKey)}"]`)?.focus();
}

function qPatchVolatile() {
  for (const t of (Q.data?.tasks || []).filter((x) => x.state === "running")) {
    const step = document.querySelector(`#queue-body [data-qf="step:${t.task_id}"]`);
    if (step) step.textContent = t.cancel ? "Wird abgebrochen …" : humanStep(t.step, t.kind, t.job_id, t.state);
    const last = document.querySelector(`#queue-body [data-qf="last:${t.task_id}"]`);
    if (last) { const l = (t.log || []).slice(-1)[0] || "…"; last.textContent = l; last.title = l; }
  }
}

// Elapsed times tick every second without a redraw.
setInterval(() => {
  const now = Date.now() / 1000;
  for (const el of document.querySelectorAll("[data-since]")) el.textContent = fmtClock(now - Number(el.dataset.since));
}, 1000);

// ---------------------------------------------------------------- router

function parseHash() {
  const p = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  if (p[0] === "job" && p[1]) return { page: "review", jobId: p[1], clipId: p[2] || null, edit: p[3] === "edit" && !!p[2] };
  if (p[0] === "settings") return { page: "settings" };
  return { page: "jobs" };
}

async function route() {
  closePop();
  const r = parseHash();
  const gear = $("#settings-btn");
  if (gear) { if (r.page === "settings") gear.setAttribute("aria-current", "page"); else gear.removeAttribute("aria-current"); }
  // Leaving the editor (back button, Esc, link): ask when there are unsaved changes.
  if (S.page === "editor") {
    const same = r.page === "review" && r.edit && r.jobId === S.jobId && r.clipId === S.ed?.clipId;
    if (same) return;
    if (!edConfirmLeave()) { history.replaceState(null, "", edHash()); return; }
    const clipId = S.ed?.clipId;
    edTeardown();
    S.page = null;
    if (r.page === "review" && !r.edit && r.jobId === S.jobId && S.job) {
      S.page = "review";
      document.title = `${S.job.title} – ClipForge`;
      buildReview();
      window.scrollTo(0, 0);
      select(r.clipId || clipId || S.job.clips[0]?.clip_id, { fromHash: !!r.clipId });
      refreshJob();
      return;
    }
  }
  if (r.page === "review" && r.edit) {
    if (!(S.jobId === r.jobId && S.job)) await showReview(r.jobId, r.clipId);
    if (S.jobId !== r.jobId || !S.job || parseHash().clipId !== r.clipId) return;
    await openEditor(r.clipId);
    return;
  }
  if (r.page === "review") {
    if (S.page === "review" && S.jobId === r.jobId && S.job) {
      if (r.clipId && r.clipId !== S.sel) select(r.clipId, { fromHash: true });
      return;
    }
    await showReview(r.jobId, r.clipId);
  } else if (r.page === "settings") {
    await showSettings();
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
  // A finished render watcher has nothing to show here.
  Task.onUpdate = null; Task.onDone = null;
  if (!Task.active) Task.stop();
  const app = $("#app");
  const listBox = h("div", { class: "jobs", "aria-busy": "true" },
    [0, 1, 2, 3].map(() => h("div", { class: "card job-card" },
      h("div", { class: "job-thumb skel" }),
      h("div", { class: "job-body" },
        h("div", { class: "skel", style: { height: "16px", width: "85%" } }),
        h("div", { class: "skel", style: { height: "12px", width: "55%" } }),
        h("div", { class: "skel", style: { height: "22px", width: "40%", marginTop: "auto" } })))));
  const queueSlot = h("div", { class: "jobs-queue" });
  S.el.jobList = listBox;
  S.el.jobsQueue = queueSlot;
  const page = h("div", { class: "page" },
    await newJobForm(queueSlot),
    h("div", { class: "page-head" },
      h("div", {}, h("h1", { text: "Deine Videos" }), h("p", { text: "Wähle ein Video, um die Clip-Vorschläge zu prüfen." })),
      h("button", { class: "btn ghost sm", type: "button", onclick: () => loadJobList(listBox) }, ico("refresh"), "Aktualisieren"),
    ),
    listBox,
  );
  if (S.page !== "jobs") return;
  rc(app, page);
  loadJobList(listBox);
  qRenderStrip();
  qKick();
}

async function loadJobList(box, { quiet = false } = {}) {
  if (!quiet) box.setAttribute("aria-busy", "true");
  let jobs;
  try { jobs = await api("GET", "/api/jobs"); }
  catch (e) {
    if (quiet) return;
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

/** Links / paths from the text box: one per line, quotes removed, no doubles. */
function parseSources(text) {
  const out = [];
  for (const line of String(text || "").split(/\r?\n/)) {
    const v = line.trim().replace(/^"(.*)"$/, "$1").trim();
    if (v && !out.includes(v)) out.push(v);
  }
  return out;
}

async function newJobForm(queueSlot) {
  const o = await loadOptions();
  const df = o.defaults;
  const src = h("textarea", {
    class: "input big src-box", id: "nj-src", name: "source", autocomplete: "off", spellcheck: false, rows: 1,
    placeholder: "YouTube-, Twitch- oder TikTok-Link oder Pfad wie C:\\Videos\\folge.mp4", "aria-label": "Links oder Dateipfade, einer pro Zeile",
    "aria-describedby": "nj-count",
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
  const startLabel = h("span", { text: "Clips finden" });
  const startBtn = h("button", { class: "btn primary lg", type: "submit" }, ico("sparkle"), startLabel);
  const count = h("p", { class: "hint src-count", id: "nj-count" });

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

  // Grow with the lines (max 8), live count of what will be queued.
  const updateCount = () => {
    if (src.isConnected) {
      src.style.height = "auto";
      src.style.height = `${Math.min(src.scrollHeight + 2, 8 * 22 + 30)}px`;
    }
    const n = parseSources(src.value).length;
    startLabel.textContent = n > 1 ? `${n} Videos einreihen` : "Clips finden";
    rc(count, ico("info"), n > 1
      ? h("span", {}, h("strong", { text: `${n} Videos` }), n > 50 ? " – höchstens 50 auf einmal." : " werden nacheinander verarbeitet.")
      : "Mehrere Videos? Ein Link oder Pfad pro Zeile (Shift+Enter für eine neue Zeile).");
    count.classList.toggle("bad", n > 50);
  };
  src.addEventListener("input", updateCount);
  src.addEventListener("keydown", (e) => {
    // Enter sends (like the old one-line box); Shift+Enter makes a new line.
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  queueMicrotask(updateCount);

  const form = h("form", { class: "card newjob", novalidate: true },
    h("h2", { text: "Neues Video" }),
    h("p", { class: "lead", text: "Link oder Datei einfügen – ClipForge findet die besten Momente und schneidet sie als Hochformat-Clips. Läuft schon etwas, kommt das Video in die Warteschlange." }),
    h("div", { class: "newjob-row" },
      h("div", { class: "input-wrap" }, ico("link"), src),
      startBtn),
    count,
    h("div", { class: "newjob-foot" }, h("div", {}, toggle, optSummary), settingsLine()), opts, queueSlot);

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const sources = parseSources(src.value);
    if (!sources.length) { src.focus(); toast("Bitte zuerst einen Link oder Dateipfad einfügen.", { type: "err" }); return; }
    if (sources.length > 50) { src.focus(); toast("Höchstens 50 Videos auf einmal.", { type: "err" }); return; }
    const fm = [...formats.querySelectorAll("input:checked")].map((i) => i.value);
    const options = {
      style: style.value, formats: fm.length ? fm : ["9x16"], captions: captions.checked, hook: hook.checked, layout: layout.value,
      platforms: [...platforms.querySelectorAll("input:checked")].map((i) => i.value),
    };
    startBtn.disabled = true;
    try {
      const r = await api("POST", "/api/jobs", { sources, options });
      const added = (r.task_ids || (r.task_id ? [r.task_id] : [])).length;
      const again = (r.already_queued || []).length;
      src.value = ""; updateCount();
      const busyBefore = qCounts().running + qCounts().waiting > 0;
      let msg;
      if (!added) msg = again === 1 ? "Dieses Video wartet schon in der Warteschlange." : "Diese Videos warten schon in der Warteschlange.";
      else if (added === 1 && !again) msg = busyBefore ? "1 Video eingereiht. Es startet, wenn die Aufgaben davor fertig sind." : "Gestartet. Das dauert je nach Länge einige Minuten.";
      else msg = `${added} ${added === 1 ? "Video" : "Videos"} eingereiht${again ? ` · ${again} ${again === 1 ? "wartete" : "warteten"} schon` : ""}.`;
      toast(msg, { action: { label: "Ansehen", fn: openQueue }, timeout: 5000 });
      qKick();
    } catch (e) { toastErr(e); }
    finally { startBtn.disabled = false; }
  });
  return form;
}

// ================================================================ SETTINGS PAGE (M14b)

/** German names and one-line descriptions (the presets in config/llm.toml carry English labels). */
const PROVIDER_DE = {
  "": ["Standard", "Ollama auf diesem Computer, mit den Werten aus profiles.toml (wie bisher)."],
  ollama: ["Ollama", "Läuft auf diesem Computer. Das Standard-Modell braucht ca. 24 GB RAM."],
  lmstudio: ["LM Studio", "Lokales Programm mit eigenem Server. Dort zuerst ein Modell laden."],
  llamacpp: ["llama.cpp-Server", "Lokaler Server für GGUF-Modelle."],
  vllm: ["vLLM", "Auf diesem Computer oder einem eigenen Server."],
  openai: ["OpenAI", "ChatGPT-Modelle. Kostenpflichtig."],
  openrouter: ["OpenRouter", "Viele Modelle mit einem einzigen Schlüssel."],
  groq: ["Groq", "Sehr schnelle Open-Source-Modelle. Gratis-Stufe."],
  anthropic: ["Claude (Anthropic)", "Sehr gute Auswahl. Kostenpflichtig."],
  gemini: ["Gemini (Google)", "Gute Modelle mit Gratis-Stufe."],
  custom: ["Anderer Server", "Jeder Server, der wie OpenAI antwortet."],
};
const WHISPER_DE = {
  local: ["Lokal", "Whisper auf diesem Computer. Gratis, der Ton bleibt hier."],
  groq: ["Groq Whisper", "Sehr schnell. Gratis-Stufe."],
  openai: ["OpenAI Whisper", "Kostenpflichtig."],
};
const ENCODER_DE = {
  h264_qsv: "Intel Quick Sync", hevc_qsv: "Intel Quick Sync (HEVC)", av1_qsv: "Intel Quick Sync (AV1)",
  h264_nvenc: "NVIDIA NVENC", hevc_nvenc: "NVIDIA NVENC (HEVC)", h264_amf: "AMD AMF", hevc_amf: "AMD AMF (HEVC)",
  h264_mf: "Windows Media Foundation", h264_videotoolbox: "Apple VideoToolbox", libx264: "CPU (x264)",
};
const PROFILE_DE = [["", "Standard"], ["fast", "Schnell"], ["balanced", "Ausgewogen"], ["quality", "Beste Qualität"]];
const STD_PROVIDER = { name: "", kind: "ollama", local: true, key_env: null, key_set: null, model: "", base_url: "" };

const SET = {
  data: null, err: null, loading: false,
  llm: null, saved: null,            // draft / saved {provider, model, base_url}
  tr: "local", profile: "", dataDir: "",
  keys: {},                          // typed (unsaved) key per env name, memory only
  models: {},                        // "provider|base" -> {state, list, msg}
  modelText: false,                  // true: type the model name instead of the list
  test: null, testing: null,         // last result {ok, message, seconds, llm, key} / start time
  busy: {}, genErr: null,
};

const provName = (p) => (PROVIDER_DE[p.name] || [p.label || p.name])[0];
const provDesc = (p) => (PROVIDER_DE[p.name] || [, ""])[1];
function setProv(name) {
  if (!name) return STD_PROVIDER;
  return SET.data?.providers.find((p) => p.name === name) || null;
}
const needsServer = (p) => !!p && (p.name === "custom" || (p.kind === "openai" && p.local));
const needsKey = (p) => !!p && !!p.key_env && !p.local;
/** What a choice means in the end (empty model / address = the provider's default). */
function effLlm(x) {
  const p = setProv(x?.provider || "");
  if (!p || !p.name) return { provider: "" };
  return { provider: p.name, model: x.model || p.model || "", base_url: needsServer(p) ? (x.base_url || p.base_url || "") : "" };
}
const llmKey = (x) => JSON.stringify(effLlm(x));
const llmDirty = () => !!SET.llm && llmKey(SET.llm) !== llmKey(SET.saved);
const trDirty = () => !!SET.data && SET.tr !== SET.data.transcribe.provider;
const genDirty = () => !!SET.data && (SET.profile !== SET.data.profile || SET.dataDir.trim() !== SET.data.data_dir);
const modelsKey = () => `${SET.llm.provider}|${effLlm(SET.llm).base_url}`;

/** Short "which AI" text, e.g. for the start page: "Claude (Anthropic) · Cloud". */
function llmSummary(d) {
  const p = (d.llm.provider && d.providers.find((x) => x.name === d.llm.provider)) || STD_PROVIDER;
  if (!p.name) return { name: "Ollama", where: "lokal" };
  const model = d.llm.model || p.model;
  return { name: provName(p), where: p.local ? "lokal" : "Cloud", model };
}

/** Start page: one quiet line "KI: Ollama (lokal) · Ändern". */
function settingsLine() {
  const el = h("a", { class: "set-line", href: "#/settings", title: "Einstellungen öffnen" }, ico("gear"), h("span", { class: "muted", text: "Einstellungen" }));
  api("GET", "/api/settings").then((d) => {
    const s = llmSummary(d);
    const tr = d.transcribe.provider !== "local" ? (WHISPER_DE[d.transcribe.provider] || [d.transcribe.provider])[0] : null;
    rc(el, ico("gear"),
      h("span", { class: "set-line-text" }, "KI: ", h("strong", { text: s.name }), ` (${s.where})`,
        tr && h("span", {}, " · Ton: ", h("strong", { text: tr }))),
      h("span", { class: "set-line-link", text: "Ändern" }));
    el.setAttribute("aria-label", `KI: ${s.name} (${s.where})${tr ? `, Transkription: ${tr}` : ""}. Einstellungen ändern`);
  }).catch(() => { /* the plain link stays */ });
  return el;
}

function setFromData(d, { keepDrafts = false } = {}) {
  SET.data = d;
  SET.saved = { provider: d.llm.provider || "", model: d.llm.model || "", base_url: d.llm.base_url || "" };
  if (!keepDrafts || !SET.llm) {
    const p = setProv(SET.saved.provider) || STD_PROVIDER;
    SET.llm = { ...SET.saved, model: SET.saved.model || p.model || "", base_url: SET.saved.base_url || p.base_url || "" };
    if (!setProv(SET.llm.provider)) SET.llm = { provider: "", model: "", base_url: "" };
  }
  if (!keepDrafts) { SET.tr = d.transcribe.provider || "local"; SET.profile = d.profile || ""; SET.dataDir = d.data_dir || ""; }
}

async function showSettings() {
  S.page = "settings"; S.job = null; S.jobId = null; S.trim = null; S.playerKey = null;
  document.title = "Einstellungen – ClipForge";
  setTopbar(h("a", { class: "btn ghost sm", href: "#/" }, ico("back"), "Alle Videos"));
  Task.onUpdate = null; Task.onDone = null;
  if (!Task.active) Task.stop();
  SET.err = null; SET.test = null; SET.modelText = false; SET.genErr = null;
  SET.loading = true;
  renderSettings();
  try {
    const d = await api("GET", "/api/settings");
    setFromData(d);
  } catch (e) { SET.err = e.message; }
  SET.loading = false;
  if (S.page !== "settings") return;
  renderSettings();
  window.scrollTo(0, 0);
  $("#app").focus({ preventScroll: true });
  setAutoLoadModels();
  qRenderStrip();
  qKick();
}

/** Rebuild the page from SET (inputs keep their text through SET; focus and caret are put back). */
function renderSettings() {
  if (S.page !== "settings") return;
  const act = document.activeElement;
  const focusId = act && act.id && act.closest?.("#app") ? act.id : null;
  const caret = focusId && typeof act.selectionStart === "number" ? [act.selectionStart, act.selectionEnd] : null;
  const head = h("div", { class: "page-head" },
    h("div", {}, h("h1", { text: "Einstellungen" }),
      h("p", { text: "Welche KI die Clips auswählt, wie der Ton zu Text wird und wo ClipForge arbeitet." })));
  let body;
  if (SET.err) {
    body = h("div", { class: "error-box" }, ico("alert"),
      h("div", {}, h("strong", { text: "Die Einstellungen konnten nicht geladen werden." }), h("p", { text: SET.err }),
        h("button", { class: "btn sm", type: "button", style: { marginTop: "10px" }, onclick: showSettings }, ico("refresh"), "Nochmals versuchen")));
  } else if (!SET.data) {
    body = h("div", { class: "set-grid", "aria-busy": "true" },
      [180, 420, 220].map((ht) => h("div", { class: "card set-card" },
        h("div", { class: "skel", style: { height: "18px", width: "40%" } }),
        h("div", { class: "skel", style: { height: `${ht}px`, marginTop: "14px" } }))));
  } else {
    body = h("div", { class: "set-grid" }, setLlmCard(), setWhisperCard(), setGeneralCard(), setHardwareCard(), setInfoCard());
  }
  rc($("#app"), h("div", { class: "page set-page" }, head, body));
  if (focusId) {
    const el = document.getElementById(focusId);
    if (el) {
      el.focus({ preventScroll: true });
      if (caret && typeof el.setSelectionRange === "function") { try { el.setSelectionRange(caret[0], caret[1]); } catch { /* not a text field */ } }
    }
  }
}

function setCardHead(iconName, title, lead, id) {
  return h("div", { class: "set-card-head" },
    h("div", { class: "set-card-icon", "aria-hidden": "true" }, ico(iconName)),
    h("div", { class: "grow" }, h("h2", { id, text: title }), lead && h("p", { class: "muted", text: lead })));
}

function setBadges(p) {
  const out = [];
  if (!p.name || p.local) out.push(h("span", { class: "badge ok", text: "lokal · gratis" }));
  else if (p.name === "custom") out.push(h("span", { class: "badge", text: "eigener Server" }));
  else out.push(h("span", { class: "badge accent", text: "Cloud · Schlüssel nötig" }));
  if (p.key_env && !p.local) {
    if (p.key_set) out.push(h("span", { class: "badge ok", title: "Schlüssel ist gespeichert" }, ico("check"), "Schlüssel"));
    else if (p.name !== "custom") out.push(h("span", { class: "badge warn", text: "Schlüssel fehlt" }));
  }
  return out;
}

/** One radio card. */
function pickCard({ group, value, checked, title, desc, badges, current, onpick }) {
  const id = `set-${group}-${value || "std"}`;
  const input = h("input", { type: "radio", name: `set-${group}`, id, value, checked });
  input.addEventListener("change", () => { if (input.checked) onpick(value); });
  return h("label", { class: `pick ${checked ? "on" : ""}`, for: id },
    input,
    h("span", { class: "pick-dot", "aria-hidden": "true" }),
    h("span", { class: "pick-body" },
      h("span", { class: "pick-title" }, h("span", { text: title }), current && h("span", { class: "pick-now", text: "aktiv" })),
      desc && h("span", { class: "pick-desc", text: desc }),
      badges?.length ? h("span", { class: "pick-badges" }, badges) : null));
}

// ---- key field (LLM and Whisper share it; one key name can serve both, e.g. GROQ_API_KEY)

function keyField(entry, idBase, { optional = false } = {}) {
  const name = entry.key_env;
  const id = `${idBase}-key`;
  const busy = SET.busy[`key:${name}`];
  const inp = h("input", {
    class: "input", type: "password", id, autocomplete: "new-password", spellcheck: false, value: SET.keys[name] || "",
    placeholder: entry.key_set ? "Neuen Schlüssel einfügen (ersetzt den alten)" : "Schlüssel hier einfügen",
    "aria-describedby": `${id}-state`,
  });
  const saveBtn = h("button", { class: "btn", type: "button", id: `${id}-save`, disabled: busy || !(SET.keys[name] || "").trim() },
    busy ? h("span", { class: "spinner sm" }) : ico("key"), "Schlüssel speichern");
  inp.addEventListener("input", () => { SET.keys[name] = inp.value; saveBtn.disabled = !inp.value.trim(); });
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); if (inp.value.trim()) saveKey(name, inp.value.trim(), id); } });
  saveBtn.addEventListener("click", () => saveKey(name, inp.value.trim(), id));
  const state = entry.key_set
    ? h("span", { class: "set-ok" }, ico("check"), "gespeichert")
    : h("span", { class: optional ? "muted" : "set-warn" }, optional ? "kein Schlüssel" : "fehlt noch");
  return h("div", { class: "field" },
    h("label", { for: id }, optional ? "API-Schlüssel (nur falls dein Server einen braucht)" : "API-Schlüssel", h("span", { class: "set-env", text: name })),
    h("div", { class: "set-row" }, h("div", { class: "grow" }, inp), saveBtn),
    h("div", { class: "set-keystate small", id: `${id}-state` },
      h("span", {}, "Schlüssel: ", state),
      entry.key_url && h("a", { href: entry.key_url, target: "_blank", rel: "noopener noreferrer", class: "set-ext" }, "Schlüssel holen", ico("external")),
      entry.key_set && h("button", { class: "link-btn", type: "button", onclick: () => removeKey(name, id) }, "Entfernen")),
    h("p", { class: "hint" }, ico("info"), "Der Schlüssel kommt in die Datei .env und wird nie wieder angezeigt."));
}

function markKey(name, set) {
  for (const list of [SET.data.providers, SET.data.whisper]) for (const p of list) if (p.key_env === name) p.key_set = set;
}

async function saveKey(name, value, focusId) {
  if (!value) return;
  SET.busy[`key:${name}`] = true; renderSettings();
  try {
    const r = await api("POST", "/api/settings/key", { name, value });
    markKey(name, !!r.key_set);
    SET.keys[name] = "";
    // the list of a provider depends on its key: load again
    for (const k of Object.keys(SET.models)) if (setProv(k.split("|")[0])?.key_env === name) delete SET.models[k];
    toast("Schlüssel gespeichert.");
    SET.busy[`key:${name}`] = false; renderSettings();
    $(`#${focusId}`)?.focus();
    setAutoLoadModels();
  } catch (e) {
    toastErr(e);
    SET.busy[`key:${name}`] = false; renderSettings();
  }
}

async function removeKey(name, focusId) {
  if (!window.confirm(`Schlüssel ${name} aus der Datei .env entfernen?`)) return;
  try {
    const r = await api("POST", "/api/settings/key", { name, value: "" });
    markKey(name, !!r.key_set);
    toast("Schlüssel entfernt.");
    renderSettings();
    $(`#${focusId}`)?.focus();
  } catch (e) { toastErr(e); }
}

// ---- AI for the selection

function setLlmCard() {
  const d = SET.data;
  const cur = SET.llm.provider;
  const locals = [STD_PROVIDER, ...d.providers.filter((p) => p.local)];
  const clouds = d.providers.filter((p) => !p.local);
  const card = (p) => pickCard({
    group: "llm", value: p.name, checked: cur === p.name, title: p.name ? provName(p) : "Standard (Ollama)",
    desc: p.name ? provDesc(p) : PROVIDER_DE[""][1], badges: setBadges(p), current: SET.saved.provider === p.name, onpick: pickLlm,
  });
  const now = llmSummary(d);
  return h("section", { class: "card set-card", "aria-labelledby": "set-llm-h" },
    setCardHead("sparkle", "KI für die Auswahl", "Sie liest das Transkript, wählt die besten Momente und schreibt Titel.", "set-llm-h"),
    h("p", { class: "set-now small" }, "Jetzt gespeichert: ", h("strong", { text: now.name }), ` (${now.where})`,
      now.model ? h("span", { class: "muted", text: ` · ${now.model}` }) : null),
    h("fieldset", { class: "set-picks" },
      h("legend", { class: "q-h", text: "Auf diesem Computer" }),
      h("div", { class: "pick-grid" }, locals.map(card))),
    h("fieldset", { class: "set-picks" },
      h("legend", { class: "q-h", text: "In der Cloud" }),
      h("div", { class: "pick-grid" }, clouds.map(card))),
    setLlmDetail());
}

function pickLlm(name) {
  const p = setProv(name);
  const same = SET.saved.provider === name;
  SET.llm = {
    provider: name,
    model: name ? (same && SET.saved.model) || p.model || "" : "",
    base_url: name ? (same && SET.saved.base_url) || p.base_url || "" : "",
  };
  SET.modelText = false; SET.test = null;
  renderSettings();
  setAutoLoadModels();
}

/** Free list for local providers and for cloud ones with a key (no cost). */
function setAutoLoadModels() {
  if (!SET.data || !SET.llm?.provider) return;
  const p = setProv(SET.llm.provider);
  if (!p || SET.models[modelsKey()]) return;
  if ((p.local || p.key_set) && (!needsServer(p) || effLlm(SET.llm).base_url)) loadModels({ quiet: true });
}

async function loadModels({ quiet = false } = {}) {
  const key = modelsKey();
  const { provider, base_url } = effLlm(SET.llm);
  SET.models[key] = { state: "loading", list: [] };
  renderSettings();
  try {
    const r = await api("GET", `/api/settings/models?provider=${enc(provider)}&base_url=${enc(base_url || "")}`);
    SET.models[key] = { state: "ok", list: [...new Set(r.models || [])] };
    if (!quiet && !SET.models[key].list.length) toast("Keine Modelle gefunden. Du kannst den Namen selbst eintippen.", { type: "err" });
  } catch (e) {
    SET.models[key] = { state: "err", list: [], msg: e.status === 424 || e.status === 422 ? e.message : `Liste nicht erreichbar: ${e.message}` };
  }
  if (S.page !== "settings") return;
  renderSettings();
}

function modelField(p) {
  const m = SET.models[modelsKey()];
  const list = m?.state === "ok" ? m.list : [];
  const loading = m?.state === "loading";
  const useList = list.length > 0 && !SET.modelText;
  let control;
  if (useList) {
    const val = SET.llm.model;
    const opts = [...list];
    if (val && !opts.includes(val)) opts.unshift(val);
    control = h("select", { class: "select", id: "set-model", "aria-describedby": "set-model-hint" },
      !val && h("option", { value: "", text: "Bitte wählen …", selected: true, disabled: true }),
      opts.map((x) => h("option", { value: x, text: x === p.model ? `${x} (Vorschlag)` : x, selected: x === val })),
      h("option", { value: "__other", text: "Anderes Modell eintippen …" }));
    control.addEventListener("change", () => {
      if (control.value === "__other") { SET.modelText = true; renderSettings(); $("#set-model")?.focus(); return; }
      SET.llm.model = control.value; setLlmChanged();
    });
  } else {
    control = h("input", {
      class: "input", id: "set-model", value: SET.llm.model || "", autocomplete: "off", spellcheck: false,
      placeholder: p.model || "Modellname, z. B. aus der Liste des Anbieters", "aria-describedby": "set-model-hint",
    });
    control.addEventListener("input", () => { SET.llm.model = control.value.trim(); setLlmChanged(); });
  }
  const loadBtn = h("button", { class: "btn", type: "button", id: "set-model-load", disabled: loading, onclick: () => loadModels() },
    loading ? h("span", { class: "spinner sm" }) : ico("refresh"), m?.state === "ok" ? "Neu laden" : "Modelle laden");
  let hint;
  if (loading) hint = h("p", { class: "hint", id: "set-model-hint" }, "Liste wird geladen …");
  else if (m?.state === "err") {
    const msg = String(m.msg || "");
    hint = h("p", { class: "hint warn", id: "set-model-hint" }, ico("alert"),
      h("span", {}, h("strong", { text: "Liste nicht erreichbar. " }), "Du kannst den Namen auch selbst eintippen.",
        h("span", { class: "set-test-msg", title: msg, text: msg.length > 180 ? `${msg.slice(0, 180)} …` : msg })));
  }
  else if (m?.state === "ok") {
    hint = h("p", { class: "hint", id: "set-model-hint" }, ico("info"),
      h("span", {}, list.length ? `${list.length} ${list.length === 1 ? "Modell" : "Modelle"} gefunden.` : "Keine Modelle gefunden.",
        useList ? "" : " ",
        !useList && list.length ? h("button", { class: "link-btn", type: "button", onclick: () => { SET.modelText = false; renderSettings(); $("#set-model")?.focus(); } }, "Aus der Liste wählen") : null));
  } else hint = h("p", { class: "hint", id: "set-model-hint" }, ico("info"), p.model ? `Vorschlag: ${p.model}. «Modelle laden» zeigt, was es gibt.` : "«Modelle laden» zeigt, was es gibt, oder Namen eintippen.");
  return h("div", { class: "field" },
    h("label", { for: "set-model", text: "Modell" }),
    h("div", { class: "set-row" }, h("div", { class: "grow" }, control), loadBtn),
    hint);
}

/** Text fields changed: no full rebuild (keeps the caret), only the save state and an old test result. */
function setLlmChanged() {
  const dirty = llmDirty();
  const save = $("#set-llm-save");
  if (save) save.disabled = !!SET.busy.llm || !dirty;
  const badge = $("#set-llm-dirty");
  if (badge) badge.hidden = !dirty;
  if (SET.test && SET.test.key !== llmKey(SET.llm)) { SET.test = null; rc($("#set-test-out")); }
}

function setLlmDetail() {
  const p = setProv(SET.llm.provider) || STD_PROVIDER;
  const parts = [];
  if (!p.name) {
    parts.push(h("p", { class: "hint" }, ico("info"), "Nutzt Ollama auf diesem Computer mit dem Modell aus config/profiles.toml. Gratis, nichts verlässt den Computer."));
  } else {
    if (needsKey(p)) parts.push(keyField(p, "set-llm", { optional: p.name === "custom" }));
    if (needsServer(p)) {
      const srv = h("input", {
        class: "input", id: "set-base", value: SET.llm.base_url || "", autocomplete: "off", spellcheck: false, inputmode: "url",
        placeholder: p.base_url || "http://127.0.0.1:8080/v1", "aria-describedby": "set-base-hint",
      });
      srv.addEventListener("input", () => { SET.llm.base_url = srv.value.trim(); setLlmChanged(); });
      srv.addEventListener("change", () => { renderSettings(); });   // the model list belongs to the address
      parts.push(h("div", { class: "field" },
        h("label", { for: "set-base", text: "Server-Adresse" }), srv,
        h("p", { class: "hint", id: "set-base-hint" }, ico("info"), p.local ? "Wo der Server läuft. Meist passt der Vorschlag." : "Adresse mit http:// oder https://, meistens mit /v1 am Ende.")));
    }
    parts.push(modelField(p));
  }
  // test + save
  const testing = !!SET.testing;
  const testBtn = h("button", { class: "btn", type: "button", id: "set-test", disabled: testing, onclick: testLlm },
    testing ? h("span", { class: "spinner sm" }) : ico("play"), testing ? "Teste …" : "Verbindung testen");
  const dirty = llmDirty();
  const saveBtn = h("button", { class: "btn primary", type: "button", id: "set-llm-save", disabled: !!SET.busy.llm || !dirty, onclick: saveLlm },
    SET.busy.llm ? h("span", { class: "spinner sm" }) : ico("check"), "Speichern");
  const costNote = p.local || !p.name
    ? "Ein kurzer Test. Ein lokales Modell lädt zuerst, das kann eine Minute dauern."
    : "Ein kurzer Test-Aufruf. Bei bezahlten Anbietern kostet er einen Bruchteil eines Rappens.";
  const out = h("div", { id: "set-test-out", "aria-live": "polite" });
  if (testing) {
    out.append(h("div", { class: "set-test run" }, h("span", { class: "spinner sm" }),
      h("span", {}, "Warte auf Antwort … ", h("span", { class: "tabular", "data-since": SET.testing, text: fmtClock(Date.now() / 1000 - SET.testing) }))));
  } else if (SET.test && SET.test.key === llmKey(SET.llm)) {
    const t = SET.test;
    out.append(h("div", { class: `set-test ${t.ok ? "ok" : "bad"}`, role: t.ok ? "status" : "alert" },
      ico(t.ok ? "check" : "alert"),
      h("span", {}, t.ok ? h("strong", { text: "Verbindung OK" }) : h("strong", { text: "Test fehlgeschlagen" }),
        t.ok && t.seconds !== undefined ? ` · ${fmtSec(t.seconds)}` : "",
        t.llm ? h("span", { class: "muted", text: ` · ${t.llm}` }) : null,
        !t.ok || (t.message && t.message !== "OK") ? h("span", { class: "set-test-msg", text: t.message || "" }) : null)));
  }
  return h("div", { class: "set-detail" },
    h("h3", { class: "set-detail-h" }, p.name ? provName(p) : "Standard"),
    parts,
    h("div", { class: "set-actions" },
      testBtn,
      h("span", { class: "grow" }),
      h("span", { class: "badge warn dot", id: "set-llm-dirty", hidden: !dirty, text: "Nicht gespeichert" }),
      saveBtn),
    h("p", { class: "hint" }, ico("info"), costNote),
    out);
}

function llmBody() {
  const e = effLlm(SET.llm);
  if (!e.provider) return {};
  const out = { provider: e.provider, model: SET.llm.model || "" };
  if (needsServer(setProv(e.provider))) out.base_url = SET.llm.base_url || "";
  return out;
}

function llmProblem() {
  const p = setProv(SET.llm.provider);
  if (!p || !p.name) return null;
  if (needsServer(p) && !effLlm(SET.llm).base_url) return ["Bitte die Server-Adresse eintragen.", "#set-base"];
  if (needsServer(p) && !/^https?:\/\/\S+$/.test(effLlm(SET.llm).base_url)) return ["Die Server-Adresse muss mit http:// oder https:// beginnen.", "#set-base"];
  if (!effLlm(SET.llm).model) return ["Bitte ein Modell wählen oder eintippen.", "#set-model"];
  return null;
}

async function testLlm() {
  const bad = llmProblem();
  if (bad) { toast(bad[0], { type: "err" }); $(bad[1])?.focus(); return; }
  const key = llmKey(SET.llm);
  // "Standard" is Ollama; {} would test the saved choice instead.
  const llm = SET.llm.provider ? llmBody() : { provider: "ollama" };
  SET.testing = Date.now() / 1000; SET.test = null;
  renderSettings();
  try {
    const r = await api("POST", "/api/settings/test", { llm });
    SET.test = { ...r, key };
  } catch (e) {
    SET.test = { ok: false, key, message: e.status === 409 ? "Gerade läuft eine Aufgabe. Teste nochmals, sobald sie fertig ist." : e.message };
  }
  SET.testing = null;
  if (S.page !== "settings") { toast(SET.test.ok ? "KI-Test: Verbindung OK" : `KI-Test: ${SET.test.message}`, { type: SET.test.ok ? "ok" : "err" }); return; }
  renderSettings();
}

async function saveLlm() {
  const bad = llmProblem();
  if (bad) { toast(bad[0], { type: "err" }); $(bad[1])?.focus(); return; }
  SET.busy.llm = true; renderSettings();
  try {
    const r = await api("POST", "/api/settings", { llm: llmBody() });
    setFromData(r, { keepDrafts: true });
    const s = llmSummary(r);
    toast(`Gespeichert. Neue Videos nutzen jetzt ${s.name}.`);
  } catch (e) { toastErr(e); }
  SET.busy.llm = false;
  renderSettings();
  $("#set-llm-save")?.disabled ? $("#set-test")?.focus() : $("#set-llm-save")?.focus();
}

// ---- transcription

function setWhisperCard() {
  const d = SET.data;
  const cur = d.whisper.find((w) => w.name === SET.tr) || d.whisper[0];
  const dirty = trDirty();
  const save = h("button", { class: "btn primary", type: "button", id: "set-tr-save", disabled: !!SET.busy.tr || !dirty, onclick: saveTr },
    SET.busy.tr ? h("span", { class: "spinner sm" }) : ico("check"), "Speichern");
  return h("section", { class: "card set-card", "aria-labelledby": "set-tr-h" },
    setCardHead("mic", "Transkription (Whisper)", "Macht aus dem Ton Text mit genauen Wortzeiten.", "set-tr-h"),
    h("fieldset", { class: "set-picks" },
      h("legend", { class: "sr-only", text: "Art der Transkription" }),
      h("div", { class: "pick-grid three" }, d.whisper.map((w) => pickCard({
        group: "tr", value: w.name, checked: SET.tr === w.name, title: (WHISPER_DE[w.name] || [w.label])[0],
        desc: (WHISPER_DE[w.name] || [, ""])[1], current: d.transcribe.provider === w.name,
        badges: w.name === "local" ? [h("span", { class: "badge ok", text: "lokal · gratis" })] : [
          h("span", { class: "badge accent", text: "Cloud · Schlüssel nötig" }),
          w.key_set ? h("span", { class: "badge ok" }, ico("check"), "Schlüssel") : h("span", { class: "badge warn", text: "Schlüssel fehlt" })],
        onpick: (v) => { SET.tr = v; renderSettings(); },
      })))),
    h("p", { class: "hint", style: { alignItems: "flex-start" } }, ico("info"),
      "Cloud ist schneller auf schwachen Computern, dafür wird der Ton hochgeladen. Klappt die Cloud nicht, macht es die lokale Transkription."),
    cur.key_env ? h("div", { class: "set-detail" }, keyField(cur, "set-tr"),
      !cur.key_set && h("p", { class: "hint warn" }, ico("alert"), "Ohne Schlüssel nimmt ClipForge die lokale Transkription.")) : null,
    h("div", { class: "set-actions" }, h("span", { class: "grow" }),
      h("span", { class: "badge warn dot", hidden: !dirty, text: "Nicht gespeichert" }), save));
}

async function saveTr() {
  SET.busy.tr = true; renderSettings();
  try {
    const r = await api("POST", "/api/settings", { transcribe: { provider: SET.tr } });
    setFromData(r, { keepDrafts: true });
    toast(SET.tr === "local" ? "Gespeichert. Die Transkription läuft lokal." : "Gespeichert. Neue Videos nutzen die Cloud-Transkription.");
  } catch (e) { toastErr(e); }
  SET.busy.tr = false;
  renderSettings();
  $("#set-tr-save")?.focus();
}

// ---- general

function setGeneralCard() {
  const d = SET.data;
  const prof = h("select", { class: "select", id: "set-profile", "aria-describedby": "set-profile-hint" },
    PROFILE_DE.map(([v, t]) => h("option", { value: v, text: t, selected: SET.profile === v })));
  prof.addEventListener("change", () => { SET.profile = prof.value; setGenChanged(); });
  const dir = h("input", {
    class: "input", id: "set-datadir", value: SET.dataDir, autocomplete: "off", spellcheck: false,
    placeholder: "Leer = Standard (Ordner data im Projekt)", "aria-describedby": "set-datadir-hint",
    "aria-invalid": SET.genErr ? "true" : null,
  });
  dir.addEventListener("input", () => { SET.dataDir = dir.value; SET.genErr = null; setGenChanged(); });
  dir.addEventListener("keydown", (e) => { if (e.key === "Enter" && genDirty()) { e.preventDefault(); saveGen(); } });
  const dirty = genDirty();
  return h("section", { class: "card set-card", "aria-labelledby": "set-gen-h" },
    setCardHead("sliders", "Allgemein", "Grundwerte für neue Videos.", "set-gen-h"),
    h("div", { class: "set-fields" },
      h("div", { class: "field" },
        h("label", { for: "set-profile", text: "Standard-Profil" }), prof,
        h("p", { class: "hint", id: "set-profile-hint" }, ico("info"), "Schnell = kürzere Wartezeit, Beste Qualität = genauer, dauert länger.")),
      h("div", { class: "field" },
        h("label", { for: "set-datadir", text: "Datenordner" }), dir,
        h("p", { class: "hint", id: "set-datadir-hint" }, ico("info"),
          h("span", { class: "set-path" }, "Jetzt in Gebrauch: ", h("code", { text: d.data_dir_running }))),
        SET.genErr && h("p", { class: "hint warn", role: "alert" }, ico("alert"), SET.genErr))),
    d.restart_needed && h("div", { class: "set-note warn", role: "status" }, ico("alert"),
      h("span", {}, "Neuer Datenordner gilt nach einem Neustart von «clipforge ui».")),
    h("div", { class: "set-actions" }, h("span", { class: "grow" }),
      h("span", { class: "badge warn dot", id: "set-gen-dirty", hidden: !dirty, text: "Nicht gespeichert" }),
      h("button", { class: "btn primary", type: "button", id: "set-gen-save", disabled: !!SET.busy.gen || !dirty, onclick: saveGen },
        SET.busy.gen ? h("span", { class: "spinner sm" }) : ico("check"), "Speichern")));
}

function setGenChanged() {
  const dirty = genDirty();
  const b = $("#set-gen-save"); if (b) b.disabled = !!SET.busy.gen || !dirty;
  const badge = $("#set-gen-dirty"); if (badge) badge.hidden = !dirty;
}

async function saveGen() {
  SET.busy.gen = true; SET.genErr = null; renderSettings();
  try {
    const r = await api("POST", "/api/settings", { profile: SET.profile, data_dir: SET.dataDir.trim() });
    setFromData(r, { keepDrafts: true });
    SET.dataDir = r.data_dir || "";
    toast(r.restart_needed ? "Gespeichert. Der neue Datenordner gilt nach einem Neustart." : "Gespeichert.");
  } catch (e) {
    if (e.status === 422) SET.genErr = e.message; else toastErr(e);
  }
  SET.busy.gen = false;
  renderSettings();
  (SET.genErr ? $("#set-datadir") : $("#set-gen-save"))?.focus();
}

// ---- computer

function setHardwareCard() {
  const d = SET.data, hw = d.hardware || {};
  const encs = (hw.encoders || []).map((e) => ENCODER_DE[e] || e);
  // FFmpeg lists what it was built with; keep only what this computer can likely use.
  const fast = (hw.encoders || []).filter((e) => e !== "libx264" && !/_amf$/.test(e) && (hw.nvidia || !/_nvenc$/.test(e)));
  const ov = (hw.openvino || []).map((x) => ({ CPU: "CPU", GPU: "Grafik (GPU)", NPU: "NPU" }[x.split(".")[0]] || x));
  const fact = (label, value, state, title) => h("div", { class: `fact ${state || ""}`, title: title || null },
    h("span", { class: "fact-label", text: label }),
    h("span", { class: "fact-value" }, state === "ok" ? ico("check") : state === "bad" ? ico("alert") : null, h("span", { text: value })));
  const tips = d.advice || [];
  return h("section", { class: "card set-card", "aria-labelledby": "set-hw-h" },
    setCardHead("cpu", "Computer", "Was ClipForge auf diesem Computer gefunden hat.", "set-hw-h"),
    h("div", { class: "facts" },
      fact("Prozessor", `${hw.cpu_cores ?? "?"} Kerne`),
      fact("Arbeitsspeicher", `${(hw.ram_gb ?? 0).toLocaleString("de-CH", { maximumFractionDigits: 1 })} GB`, hw.ram_gb < 24 ? "warn" : null),
      fact("FFmpeg", hw.ffmpeg ? "bereit" : "fehlt", hw.ffmpeg ? "ok" : "bad"),
      fact("Video-Beschleunigung", fast.length ? fast.map((e) => ENCODER_DE[e] || e).join(", ") : (encs.length ? "nur CPU" : "keine"), fast.length ? "ok" : null, encs.join(", ")),
      fact("Whisper-Beschleuniger", ov.length ? ov.join(" · ") : "keine", ov.some((x) => x !== "CPU") ? "ok" : null),
      fact("NVIDIA", hw.nvidia ? "gefunden" : "keine"),
      hw.fonts_extra !== undefined && fact("Schriften", hw.fonts_extra ? `${hw.fonts_extra} Schriftsysteme` : "nur Grundschrift", hw.fonts_extra ? "ok" : null)),
    tips.length
      ? h("ul", { class: "set-tips" }, tips.map((t) => h("li", {}, ico("alert"), h("span", { text: t }))))
      : h("p", { class: "hint" }, ico("check"), "Alles bereit. Keine Tipps für diesen Computer."));
}

function setInfoCard() {
  const d = SET.data;
  return h("section", { class: "set-info small", "aria-label": "Hinweise" },
    h("p", {}, ico("info"), h("span", { text: "Bereits fertige Videos behalten die KI, mit der sie gemacht wurden. Neue Einstellungen gelten für neue Aufgaben." })),
    h("p", {}, ico("info"), h("span", {}, "Einstellungen liegen in ", h("code", { text: d.local_file }),
      d.local_exists ? "" : " (noch nicht angelegt)", ". Schlüssel liegen in der Datei ", h("code", { text: ".env" }), " und werden nie wieder angezeigt.")));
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
  if (!(Task.id && Task.data?.job_id === jobId)) {
    try {
      const tasks = await api("GET", "/api/tasks");
      if (S.jobId !== jobId) return;
      const t = (tasks || []).find((x) => x.job_id === jobId && (x.kind === "render" || x.kind === "run") && isOpenState(x.state));
      if (t && !(Task.active && Task.id === t.task_id)) Task.start(t.task_id, t.kind);
      else renderTopArea();
    } catch { /* ignore */ }
  } else renderTopArea();
  qKick();
}

/** A render/run of the open job appeared in the queue (other tab, CLI): show its progress here. */
function qAttachTask() {
  if (S.page !== "review" || !S.jobId || (Task.active && Task.data?.job_id === S.jobId)) return;
  const t = (Q.data?.tasks || []).find((x) => x.job_id === S.jobId && (x.kind === "render" || x.kind === "run") && isOpenState(x.state));
  if (!t || Task.id === t.task_id) return;
  Task._logOpen = false;
  Task.onUpdate = () => renderTopArea();
  Task.onDone = onRenderDone;
  Task.start(t.task_id, t.kind);
  Task.data.job_id = S.jobId;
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
    // Same card as before: patch the changing text only (keeps clicks and focus on the buttons).
    const key = JSON.stringify([t.task_id, t.state, t.position, t.cancel, Task._confirm, Q.data?.paused, t.error, !!qRunningOn(S.jobId)]);
    const card = S.el.dirty.firstElementChild;
    if (S.el.dirty._key === key && card?.classList.contains("task")) {
      const stepEl = $(".task-step", card);
      if (stepEl && t.state === "running" && !t.cancel) stepEl.textContent = humanStep(t.step, t.kind, t.job_id, t.state);
      if (stepEl && t.state === "queued") stepEl.textContent = waitText(t);
      const tm = $(".task-time", card);
      if (tm && t.started) tm.textContent = fmtClock((t.ended || Date.now() / 1000) - t.started);
      const log = $(".log", card), sum = $(".notes summary", card);
      if (log) {
        const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
        log.textContent = (t.log || []).slice(-60).join("\n") || "Noch keine Einträge.";
        if (atEnd) log.scrollTop = log.scrollHeight;
      }
      if (sum) rc(sum, ico("chevron"), `Protokoll (${(t.log || []).length} Zeilen)`);
      return;
    }
    S.el.dirty._key = key;
    rc(S.el.dirty, taskPanel(t, {
      title: KIND_RUN_TITLE[t.kind] || "Läuft …",
      doneText: "Neu gerendert",
      onClose: () => { Task.stop(); renderTopArea(); },
      onCancel: (x) => cancelTask(x),
      hint: t.state === "queued"
        ? "Du kannst weiter prüfen und ändern – was du bis zum Start änderst, wird mitgerendert."
        : t.state === "running" && !t.cancel ? "Während des Renderns kannst du anschauen, aber nichts ändern." : null,
    }));
    return;
  }
  S.el.dirty._key = null;
  const runHere = qRunningOn(S.jobId);
  if (jobBusy(S.jobId, S.job.busy)) {
    const what = runHere ? (KIND_LABEL[runHere.kind] || runHere.kind) : null;
    rc(S.el.dirty, h("div", { class: "dirtybar" }, h("div", { class: "spinner" }),
      h("div", { class: "grow" }, h("strong", { text: what ? `Für dieses Video läuft gerade: ${what}.` : "Für dieses Video läuft gerade eine Aufgabe." }),
        h("span", { class: "muted", text: " Anschauen geht, Änderungen erst danach." })),
      h("button", { class: "btn sm", type: "button", onclick: () => openQueue() }, ico("queue"), "Warteschlange")));
    return;
  }
  if (!S.job.dirty) { rc(S.el.dirty, ); return; }
  const waiting = S.job.clips.filter((c) => !c.rendered && c.review !== "rejected").length;
  const btn = h("button", { class: "btn primary", type: "button", onclick: startRender }, ico("refresh"), "Neu rendern");
  const othersRun = (Q.data?.tasks || []).filter((x) => isOpenState(x.state)).length;
  rc(S.el.dirty, h("div", { class: "dirtybar", role: "region", "aria-label": "Nicht gerenderte Änderungen" },
    ico("info"),
    h("div", { class: "grow" },
      h("strong", { text: "Änderungen noch nicht gerendert" }),
      h("span", { class: "muted", text: waiting ? ` – ${waiting} ${waiting === 1 ? "Clip wartet" : "Clips warten"}. Nur geänderte Clips werden neu erstellt.` : " – Nur geänderte Clips werden neu erstellt." }),
      othersRun ? h("div", { class: "muted small", text: `Es ${othersRun === 1 ? "ist schon 1 Aufgabe" : `sind schon ${othersRun} Aufgaben`} in der Warteschlange – «Neu rendern» reiht sich dahinter ein.` }) : null,
      !S.job.options_known && h("div", { class: "muted small", text: "Hinweis: Für dieses ältere Video sind die ursprünglichen Einstellungen unbekannt, es gelten die heutigen Standardwerte." })),
    btn));
}

async function startRender(ev) {
  const btn = ev?.currentTarget;
  if (btn) btn.disabled = true;
  try {
    const r = await api("POST", `/api/jobs/${encodeURIComponent(S.jobId)}/render`);
    Task._logOpen = false; Task._confirm = false;
    Task.onUpdate = () => renderTopArea();
    Task.onDone = onRenderDone;
    if (!(Task.id === r.task_id && Task.active)) { Task.start(r.task_id, "render"); Task.data.job_id = S.jobId; }
    renderTopArea();
    qKick();
    // Tell where it waits (the card shows it too).
    try {
      const t = await api("GET", `/api/tasks/${encodeURIComponent(r.task_id)}`);
      if (t.state === "queued" && t.position) {
        const runOther = (Q.data?.tasks || []).some((x) => x.state === "running");
        if (runOther || t.position > 1 || Q.data?.paused) toast(`In der Warteschlange, Platz ${t.position}. Du kannst weiter prüfen.`, { action: { label: "Ansehen", fn: openQueue } });
      }
    } catch { /* the card polls anyway */ }
  } catch (e) {
    toastErr(e);
    if (btn?.isConnected) btn.disabled = false;
  }
}

async function onRenderDone(t) {
  renderTopArea();
  qKick();
  clearTimeout(Task.hideTimer);
  if (t.state === "done") {
    toast("Fertig gerendert. Die neuen Videos sind geladen.");
    await refreshJob();
    Task.hideTimer = setTimeout(() => { if (Task.data?.task_id === t.task_id) { Task.stop(); renderTopArea(); } }, 5000);
  } else if (t.state === "cancelled") {
    toast("Rendern abgebrochen. Fertige Clips bleiben erhalten.");
    await refreshJob();
    Task.hideTimer = setTimeout(() => { if (Task.data?.task_id === t.task_id) { Task.stop(); renderTopArea(); } }, 6000);
  } else {
    toast(t.error || "Das Rendern ist fehlgeschlagen.", { type: "err" });
    refreshJob();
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

  const [fw, fh] = fmt.split("x").map(Number);
  const bw = box.clientWidth, bh = box.clientHeight;
  const scale = Math.min(bw / (fw || 9), bh / (fh || 16));
  const w = (fw || 9) * scale, hgt = (fh || 16) * scale;
  box.append(safeLayer(z.safe, z.labels,
    { width: `${w}px`, height: `${hgt}px`, left: `${(bw - w) / 2}px`, top: `${(bh - hgt) / 2}px` }));
}

/** Shaded safe-zone overlay (shared by the review player and the editor). */
function safeLayer(sz, labels, style) {
  const pct = (v) => `${(v || 0) * 100}%`;
  return h("div", { class: "safezone", "aria-hidden": "true", style },
    h("i", { class: "sz-shade", style: { top: 0, left: 0, right: 0, height: pct(sz.top) } }),
    h("i", { class: "sz-shade", style: { bottom: 0, left: 0, right: 0, height: pct(sz.bottom) } }),
    h("i", { class: "sz-shade", style: { top: pct(sz.top), bottom: pct(sz.bottom), left: 0, width: pct(sz.left) } }),
    h("i", { class: "sz-shade", style: { top: pct(sz.top), bottom: pct(sz.bottom), right: 0, width: pct(sz.right) } }),
    h("i", { class: "sz-box", style: { top: pct(sz.top), bottom: pct(sz.bottom), left: pct(sz.left), right: pct(sz.right) } }),
    h("span", { class: "sz-label", style: { top: `calc(${pct(sz.top)} + 6px)`, left: `calc(${pct(sz.left)} + 6px)` } },
      hasZone(sz) ? `Sicherer Bereich · ${labels.join(", ")}` : `${labels.join(", ")}: nichts verdeckt`));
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
        if (S.page === "editor") edRefresh(true); else renderSafeZone();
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
    h("button", { class: "btn sm", type: "button", title: "Untertitel, Bild und Zeiten mit Live-Vorschau bearbeiten (B)", onclick: () => goEditor(c.clip_id) }, ico("sliders"), "Bearbeiten", h("kbd", { text: "B" })),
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
    if (S.page === "editor" && S.ed?.clipId === t.clipId) {
      toast("Zeiten gespeichert. Für die neuen Zeiten «Vorschau erstellen».");
      edReload();
    } else toast("Zeiten gespeichert. Sie gelten ab dem nächsten Rendern.");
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
    if (S.page === "editor" && S.ed) edQueueAss();   // live captions show the fix at once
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

// ================================================================ CLIP EDITOR (M13)
// One clip: clean "plate" video + live captions drawn by libass (JASSUB) in the browser.
// Draft edit lives here; "Speichern" PUTs it. API: "Editor (M13)" and "Templates" in API.md.

const JASSUB_DIR = "/vendor/jassub/";
let jassubLoad = null;
function loadJassub() {
  if (!jassubLoad) jassubLoad = import(JASSUB_DIR + "jassub.es.js").then((m) => m.default).catch((e) => { jassubLoad = null; throw e; });
  return jassubLoad;
}

const ED_TABS = [
  { id: "captions", label: "Untertitel", icon: "sliders" },
  { id: "picture", label: "Bild", icon: "film" },
  { id: "trim", label: "Zeiten & Text", icon: "scissors" },
  { id: "templates", label: "Vorlagen", icon: "layers" },
];
const LAYOUT_HINT = {
  auto: "ClipForge wählt je nach Gesichtern.", crop: "Ausschnitt folgt dem Gesicht.",
  blur: "Ganzes Bild, Rand unscharf.", black: "Ganzes Bild, schwarzer Rand.",
  split: "Zwei Personen übereinander.", facecam: "Gesicht oben, Inhalt unten.",
};
const STYLE_ORDER = ["default", "clean", "pop", "minimal"];
const LAYOUT_SHORT = { crop: "Zuschnitt", blur: "unscharfer Rand", black: "schwarzer Rand", split: "geteilt", facecam: "Facecam" };

const enc = encodeURIComponent;
function emptyEdit() { return { style: null, style_overrides: {}, layout: null, crop_x: null, hook: null, captions: null, cliff_text: null }; }
/** Normalised copy of an edit (stable key order, no undefined). */
function canonEdit(e) {
  const src = e || {}, so = src.style_overrides || {}, out = emptyEdit();
  for (const k of ["style", "layout", "crop_x", "hook", "captions", "cliff_text"]) out[k] = src[k] ?? null;
  for (const k of Object.keys(so).sort()) if (so[k] !== null && so[k] !== undefined) out.style_overrides[k] = so[k];
  return out;
}
const editKey = (e) => JSON.stringify(canonEdit(e));
const edPath = (ed, tail) => `/api/jobs/${enc(ed.jobId)}/clips/${enc(ed.clipId)}/${tail}`;
const edHash = (ed = S.ed) => (ed ? `#/job/${enc(ed.jobId)}/${enc(ed.clipId)}/edit` : location.hash);
const edListHash = (ed = S.ed) => `#/job/${enc(ed.jobId)}/${enc(ed.clipId)}`;
const edDirty = (ed = S.ed) => !!ed?.draft && !!ed.saved && editKey(ed.draft) !== editKey(ed.saved);
function edVal(k) { const ed = S.ed, o = ed.draft.style_overrides[k]; return o !== undefined ? o : ed.eff?.[k]; }
const edStyleName = () => S.ed.draft.style ?? S.ed.st.run.style;
const edLayout = () => S.ed.draft.layout ?? S.ed.st.run.layout;
const edBool = (k) => S.ed.draft[k] ?? S.ed.st.run[k];
const edPicDirty = (ed = S.ed) => ed.draft.layout !== ed.saved.layout || ed.draft.crop_x !== ed.saved.crop_x;
const isTextEntry = (el) => !!el && (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
  || (el.tagName === "INPUT" && !["range", "checkbox", "radio", "color", "button", "submit"].includes(el.type)));

function goEditor(clipId) {
  if (S.trim && trimIsDirty() && !confirm("Die geänderten Zeiten sind noch nicht gespeichert. Verwerfen?")) return;
  S.trim = null;
  location.hash = `#/job/${enc(S.jobId)}/${enc(clipId)}/edit`;
}
function edLeave() { if (S.ed) location.hash = edListHash(); }
function edConfirmLeave() {
  if (!S.ed) return true;
  if (!edDirty() && !trimIsDirty()) return true;
  return confirm("Deine Änderungen an diesem Clip sind noch nicht gespeichert. Trotzdem zur Liste?");
}
window.addEventListener("beforeunload", (e) => {
  if (S.page === "editor" && edDirty()) { e.preventDefault(); e.returnValue = ""; }
});

function edTeardown() {
  const ed = S.ed; if (!ed) return;
  clearTimeout(ed.assTimer); clearTimeout(ed.plateTimer);
  edKillRenderer();
  const v = ed.el.video;
  if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
  const cv = ed.el.cropVideo;
  if (cv) { cv.removeAttribute("src"); cv.load(); }
  closePop();
  S.trim = null; S.el.trim = null;
  S.ed = null;
}

// ---------------------------------------------------------------- open + state

async function openEditor(clipId) {
  const c = clipById(clipId);
  if (!c) { toast("Diesen Clip gibt es nicht mehr.", { type: "err" }); location.hash = `#/job/${enc(S.jobId)}`; return; }
  closePop();
  S.trim = null; S.el.trim = null;
  let tab = lsGet("cf.edtab") || "captions";
  if (!ED_TABS.some((t) => t.id === tab)) tab = "captions";
  const ed = { jobId: S.jobId, clipId, tab, el: {}, hist: [], hi: 0, seq: 0, presets: {}, presetFonts: {}, syncs: [], memo: {} };
  S.ed = ed; S.page = "editor"; S.sel = clipId;
  history.replaceState(null, "", edHash(ed));   // showReview/select may have rewritten it
  window.scrollTo(0, 0);
  document.title = `Bearbeiten: ${c.title} – ClipForge`;
  setTopbar(h("div", { class: "crumb" },
    h("a", { class: "icon-btn", href: edListHash(ed), "aria-label": "Zurück zur Clip-Liste", title: "Zur Liste (Esc)" }, ico("back")),
    h("span", { class: "crumb-title", title: S.job.title, text: S.job.title }),
    h("span", { class: "crumb-meta", text: "· Clip bearbeiten" })));
  rc($("#app"), h("div", { class: "editor", "aria-busy": "true" },
    h("div", { class: "ed-bar" }, h("div", { class: "skel", style: { height: "34px", width: "40%" } })),
    h("div", { class: "ed-grid" },
      h("div", { class: "ed-preview" }, h("div", { class: "ed-screen skel", style: { "--ar": "9 / 16" } })),
      h("div", { class: "card", style: { padding: "18px", display: "flex", flexDirection: "column", gap: "14px" } },
        [70, 100, 100, 60].map((w) => h("div", { class: "skel", style: { height: "44px", width: `${w}%` } }))))));
  let st;
  try { st = await api("GET", edPath(ed, "editor")); }
  catch (e) {
    if (S.ed !== ed) return;
    rc($("#app"), h("div", { class: "page" }, h("div", { class: "error-box" }, ico("alert"),
      h("div", {}, h("strong", { text: "Der Editor konnte nicht geöffnet werden." }), h("p", { text: e.message }),
        h("a", { class: "btn sm", href: edListHash(ed), style: { marginTop: "12px" } }, ico("back"), "Zur Liste")))));
    return;
  }
  if (S.ed !== ed) return;
  edApply(st, true);
  edBuild();
  edLoadPresets();
  edLoadTemplates();
  edResumePlate();
}

function edApply(st, resetDraft) {
  const ed = S.ed;
  ed.st = st; ed.eff = st.style; ed.ass = st.ass; ed.notes = st.notes || [];
  ed.fonts = st.fonts || {}; ed.fallback = st.fallback_font; ed.zone = st.safe_zone || null;
  ed.capY = st.caption_y ?? null; ed.capDef = st.caption_y_default ?? null;
  ed.resolved = st.resolved_layout || null;
  ed.layoutNote = st.layout_note || null;   // why a chosen split/facecam was not possible
  ed.base = st.base || null;   // the clip this editor opened (the server refuses a save after a new plan)
  ed.saved = canonEdit(st.edit);
  ed.assFor = editKey(ed.saved);
  if (resetDraft || !ed.draft) { ed.draft = canonEdit(st.edit); ed.hist = [editKey(ed.draft)]; ed.hi = 0; }
  if (st.clip && S.job) replaceClip(st.clip);
}

/** Reload the editor state from the server, keep the draft (after times, plate, save). */
async function edReload() {
  const ed = S.ed; if (!ed) return;
  try {
    const st = await api("GET", edPath(ed, "editor"));
    if (S.ed !== ed) return;
    edApply(st, false);
    if (edDirty()) edQueueAss();       // the server ASS is for the saved edit, not the draft
    edRenderMedia(); edPushAss(); edRefresh(true);
    if (ed.tab === "trim" && !S.trim) edShowTab("trim");
  } catch (e) { toastErr(e); }
}

// ---------------------------------------------------------------- draft + history

function edSet(mut, { commit = true } = {}) {
  const ed = S.ed; if (!ed) return;
  mut(ed.draft);
  ed.draft = canonEdit(ed.draft);
  if (commit) edCommit();
  edQueueAss();
  edRefresh();
}
function edCommit() {
  const ed = S.ed, k = editKey(ed.draft);
  if (ed.hist[ed.hi] === k) return;
  ed.hist = ed.hist.slice(0, ed.hi + 1);
  ed.hist.push(k);
  if (ed.hist.length > 150) ed.hist.shift();
  ed.hi = ed.hist.length - 1;
  edRenderBar();
}
function edUndo() {
  const ed = S.ed; if (!ed) return;
  if (editKey(ed.draft) !== ed.hist[ed.hi]) edCommit();
  if (ed.hi <= 0) return;
  ed.hi--;
  ed.draft = canonEdit(JSON.parse(ed.hist[ed.hi]));
  edQueueAss(); edRefresh(true);
}
function edRedo() {
  const ed = S.ed; if (!ed || ed.hi >= ed.hist.length - 1) return;
  ed.hi++;
  ed.draft = canonEdit(JSON.parse(ed.hist[ed.hi]));
  edQueueAss(); edRefresh(true);
}
function edResetAll() {
  if (editKey(S.ed.draft) === editKey(emptyEdit())) { toast("Es gelten schon die Standardwerte."); return; }
  edSet((d) => Object.assign(d, emptyEdit()));
  toast("Auf Standard zurückgesetzt. Mit «Speichern» übernehmen.", { action: { label: "Rückgängig", fn: edUndo } });
}

async function edSave() {
  const ed = S.ed; if (!ed || ed.saving) return false;
  if (editKey(ed.draft) !== ed.hist[ed.hi]) edCommit();
  ed.saving = true; edRenderBar();
  const body = canonEdit(ed.draft), key = editKey(body);
  try {
    const st = await api("PUT", edPath(ed, "edit"), ed.base ? { ...body, base: ed.base } : body);
    if (S.ed !== ed) return false;
    const changedMeanwhile = editKey(ed.draft) !== key;
    edApply(st, false);
    if (!changedMeanwhile) { ed.draft = canonEdit(st.edit); ed.hist[ed.hi] = editKey(ed.draft); }
    else edQueueAss();
    ed.saving = false;
    edRenderMedia(); edPushAss(); edRefresh(true);
    ed.justSaved = true;
    toast(st.plate_fresh || !st.plate ? "Gespeichert. Der Clip wird beim nächsten «Neu rendern» erstellt."
      : "Gespeichert. Für das neue Bild «Vorschau erstellen».");
    return true;
  } catch (e) {
    if (S.ed !== ed) return false;
    ed.saving = false; edRenderBar();
    toast(e.status === 409 ? `${e.message} Bitte kurz warten und nochmals speichern.` : e.message, { type: "err" });
    return false;
  }
}

// ---------------------------------------------------------------- live ASS

function edQueueAss() {
  const ed = S.ed; if (!ed) return;
  if (ed.assBusy) { ed.assAgain = true; return; }   // one request at a time: the newest draft goes after it
  if (ed.assTimer) return;
  // Throttle: at most one request per 120 ms, always with the newest draft.
  ed.assTimer = setTimeout(() => { ed.assTimer = null; edFetchAss(); }, 120);
}
async function edFetchAss() {
  const ed = S.ed; if (!ed) return;
  ed.assBusy = true;
  try { await edFetchAssOnce(ed); }
  finally {
    ed.assBusy = false;
    if (ed.assAgain && S.ed === ed) { ed.assAgain = false; edQueueAss(); }
  }
}
async function edFetchAssOnce(ed) {
  const seq = ++ed.seq;
  const forKey = editKey(ed.draft);
  try {
    const r = await api("POST", edPath(ed, "ass"), { edit: canonEdit(ed.draft) });
    if (S.ed !== ed || seq !== ed.seq) return;
    ed.ass = r.ass; ed.assFor = forKey;
    if ("caption_y" in r) ed.capY = r.caption_y;
    if ("caption_y_default" in r) ed.capDef = r.caption_y_default; ed.eff = r.style || ed.eff; ed.notes = r.notes || [];
    if (r.fonts) ed.fonts = r.fonts;
    if (r.fallback_font) ed.fallback = r.fallback_font;
    if ("safe_zone" in r) ed.zone = r.safe_zone || null;
    ed.assErr = null;
    edPushAss(); edRefresh();
  } catch (e) {
    if (S.ed !== ed || seq !== ed.seq) return;
    ed.assErr = e.message; edRenderUnder();
  }
}

async function edMakeRenderer() {
  const ed = S.ed, v = ed?.el.video; if (!v) return;
  let JASSUB;
  try { JASSUB = await loadJassub(); }
  catch { if (S.ed === ed) { ed.subErr = true; edRenderUnder(); } return; }
  if (S.ed !== ed || ed.el.video !== v) return;
  edKillRenderer();
  try {
    ed.renderer = new JASSUB({
      video: v, subContent: ed.ass || "[Script Info]\n",
      workerUrl: JASSUB_DIR + "jassub-worker.js", wasmUrl: JASSUB_DIR + "jassub-worker.wasm",
      modernWasmUrl: JASSUB_DIR + "jassub-worker-modern.wasm",
      availableFonts: { ...ed.fonts, "liberation sans": JASSUB_DIR + "default.woff2" },
      fallbackFont: ed.fallback || "liberation sans",
    });
    ed.rFonts = JSON.stringify(ed.fonts);
    ed.subErr = false;
  } catch { ed.subErr = true; }
  edRenderUnder();
}
function edKillRenderer() {
  const ed = S.ed;
  if (ed?.renderer) { try { ed.renderer.destroy(); } catch { /* already gone */ } ed.renderer = null; }
}
function edPushAss() {
  const ed = S.ed; if (!ed?.renderer) return;
  if (JSON.stringify(ed.fonts) !== ed.rFonts) { edMakeRenderer(); return; }   // new font → new renderer
  try { ed.renderer.setTrack(ed.ass); ed.renderer.resize(); } catch { /* renderer busy */ }
}

// ---------------------------------------------------------------- layout

function edBuild() {
  const ed = S.ed, st = ed.st, el = ed.el;
  ed.syncs = []; ed.memo = {};
  // Toolbar
  el.undo = h("button", { class: "icon-btn", type: "button", "aria-label": "Rückgängig (Ctrl+Z)", title: "Rückgängig (Ctrl+Z)", onclick: edUndo }, ico("undo"));
  el.redo = h("button", { class: "icon-btn", type: "button", "aria-label": "Wiederholen (Ctrl+Y)", title: "Wiederholen (Ctrl+Y)", onclick: edRedo }, ico("redo"));
  el.reset = h("button", { class: "btn ghost sm", type: "button", title: "Alle Einstellungen dieses Clips auf die Standardwerte setzen", onclick: edResetAll, "aria-label": "Zurücksetzen auf Standard" }, ico("refresh"), h("span", { class: "ed-reset-label", text: "Zurücksetzen" }));
  el.status = h("span", { class: "ed-status", role: "status", "aria-live": "polite" });
  el.save = h("button", { class: "btn primary", type: "button", onclick: edSave }, ico("check"), "Speichern");
  el.barTitle = h("div", { class: "ed-title" });
  el.bar = h("div", { class: "ed-bar" },
    h("a", { class: "btn ghost sm ed-back", href: edListHash(ed), title: "Zurück zur Clip-Liste (Esc)" }, ico("back"), "Zur Liste"),
    el.barTitle,
    h("div", { class: "ed-actions" }, h("span", { class: "ed-hist" }, el.undo, el.redo), el.reset, el.status, el.save));

  // Preview
  el.media = h("div", { class: "ed-media" });
  el.safe = h("div", { class: "ed-safe" });
  el.guides = h("div", { class: "ed-guides", "aria-hidden": "true" });
  el.cap = edCapHandle();
  el.msg = h("div", { class: "ed-msg-slot" });
  el.screen = h("div", { class: "ed-screen", style: { "--ar": `${st.width} / ${st.height}` } }, el.media, el.safe, el.guides, el.cap, el.msg);
  el.transport = edTransport();
  el.under = h("div", { class: "ed-under" });
  el.preview = h("div", { class: "ed-preview" }, el.screen, el.transport, el.under);

  // Side: tabs + panels
  el.busy = h("div");
  el.tabBtns = {}; el.panels = {};
  const tablist = h("div", { class: "ed-tabs", role: "tablist", "aria-label": "Bereiche" },
    ED_TABS.map((t, i) => {
      const b = h("button", {
        class: "ed-tab", type: "button", role: "tab", id: `ed-tab-${t.id}`, "aria-controls": `ed-panel-${t.id}`,
        onclick: () => edShowTab(t.id),
      }, ico(t.icon), h("span", { text: t.label }));
      b.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        e.preventDefault(); e.stopPropagation();
        const n = ED_TABS[(i + (e.key === "ArrowRight" ? 1 : ED_TABS.length - 1)) % ED_TABS.length];
        edShowTab(n.id); el.tabBtns[n.id].focus();
      });
      el.tabBtns[t.id] = b;
      return b;
    }));
  el.panelWrap = h("div", { class: "ed-panels" });
  rc($("#app"), h("div", { class: "editor" }, el.bar,
    h("div", { class: "ed-grid" }, el.preview,
      h("div", { class: "ed-side" }, el.busy, h("div", { class: "card ed-card" }, tablist, el.panelWrap)))));
  edRenderMedia();
  edShowTab(ed.tab);
  edRefresh(true);
}

function edShowTab(id) {
  const ed = S.ed, el = ed.el;
  ed.tab = id; lsSet("cf.edtab", id);
  for (const t of ED_TABS) {
    el.tabBtns[t.id].setAttribute("aria-selected", String(t.id === id));
    el.tabBtns[t.id].tabIndex = t.id === id ? 0 : -1;
  }
  if (!el.panels[id]) {
    const builder = { captions: edCaptionsPanel, picture: edPicturePanel, trim: edTrimPanel, templates: edTemplatesPanel }[id];
    el.panels[id] = h("div", { class: "ed-panel", role: "tabpanel", id: `ed-panel-${id}`, "aria-labelledby": `ed-tab-${id}`, tabindex: 0 }, builder());
    el.panelWrap.append(el.panels[id]);
  }
  for (const [k, p] of Object.entries(el.panels)) p.hidden = k !== id;
  if (id === "trim" && !S.trim) { S.el.trimSlot = el.trimSlot; openTrim(ed.clipId); }
  if (id === "picture") edLoadCropFrame();
  edRefresh(true);
}

/** Update everything that depends on the draft. force: also rebuild memoised parts. */
function edRefresh(force) {
  const ed = S.ed; if (!ed || !ed.el.bar) return;
  if (force) ed.memo = {};
  edRenderBar();
  for (const f of ed.syncs) f();
  edRenderCap(); edRenderGuides(); edRenderSafe(); edRenderUnder(); edRenderMsg(); edRenderBusy();
}

function edRenderBar() {
  const ed = S.ed, el = ed?.el; if (!el?.bar) return;
  const c = clipById(ed.clipId) || ed.st.clip, dirty = edDirty();
  el.undo.disabled = ed.hi <= 0 && editKey(ed.draft) === ed.hist[0];
  el.redo.disabled = ed.hi >= ed.hist.length - 1;
  el.save.disabled = !!ed.saving || !dirty;
  el.reset.disabled = editKey(ed.draft) === editKey(emptyEdit());
  const key = `${c.title}|${c.start}|${c.end}|${dirty}|${ed.saving}|${c.rendered}`;
  if (ed.memo.bar === key) return;
  ed.memo.bar = key;
  rc(el.barTitle, h("h1", { title: c.title, text: c.title }),
    h("div", { class: "muted small tabular" }, `${fmtTime(c.start)} – ${fmtTime(c.end)} · ${fmtSec(c.duration_s ?? c.end - c.start)} · ${FORMAT_LABEL[ed.st.format] || fmtFormat(ed.st.format)}`));
  if (ed.saving) rc(el.status, h("span", { class: "spinner sm" }), "Wird gespeichert …");
  else if (dirty) rc(el.status, h("i", { class: "ed-dot warn" }), "Nicht gespeichert");
  else if (!c.rendered) rc(el.status, h("i", { class: "ed-dot ok" }), h("span", {}, "Gespeichert", h("span", { class: "ed-status-sub", text: " · wartet auf «Neu rendern»" })));
  else rc(el.status, h("i", { class: "ed-dot ok" }), "Gespeichert");
}

function edRenderBusy() {
  const ed = S.ed;
  // Saving is refused only while a task RUNS on this job (not the editor's own preview).
  const run = Q.data ? qRunningOn(ed.jobId) : null;
  const own = run && run.kind === "plate" && run.task_id === ed.plateTask?.task_id;
  const busy = Q.data ? !!run && !own : (ed.st.busy || (Task.data?.state === "running" && Task.data?.job_id === ed.jobId));
  const after = !busy && ed.justSaved && !edDirty() && !(clipById(ed.clipId) || ed.st.clip).rendered;
  const what = run && !own ? (KIND_LABEL[run.kind] || run.kind) : "";
  const key = `${busy}|${after}|${what}`;
  if (ed.memo.busy === key) return;
  ed.memo.busy = key;
  if (busy) {
    rc(ed.el.busy, h("div", { class: "dirtybar ed-banner" }, h("div", { class: "spinner" }),
      h("div", { class: "grow" }, h("strong", { text: what ? `Für dieses Video läuft gerade: ${what}.` : "Für dieses Video läuft gerade eine Aufgabe." }),
        h("span", { class: "muted", text: " Du kannst weiter einstellen; speichern geht erst danach." })),
      h("button", { class: "btn sm", type: "button", onclick: () => openQueue() }, ico("queue"), "Warteschlange")));
  } else if (after) {
    rc(ed.el.busy, h("div", { class: "ed-banner ed-saved" }, ico("check"),
      h("div", { class: "grow" }, h("strong", { text: "Gespeichert." }),
        h("span", { class: "muted", text: " In der Liste mit «Neu rendern» den fertigen Clip erstellen." })),
      h("a", { class: "btn sm", href: edListHash(ed) }, ico("back"), "Zur Liste")));
  } else rc(ed.el.busy);
}

// ---------------------------------------------------------------- preview media

function edRenderMedia() {
  const ed = S.ed, st = ed.st, el = ed.el;
  const url = st.plate;
  if (url && el.video && el.video.dataset.src === url) return;
  const keepTime = el.video ? el.video.currentTime : null;
  edKillRenderer();
  if (el.video) { el.video.pause(); el.video.removeAttribute("src"); el.video.load(); }
  if (url) {
    const v = h("video", { preload: "auto", playsInline: true, "aria-label": "Vorschau des Clips mit Untertiteln" });
    v.dataset.src = url;
    v.src = url;
    v.muted = lsGet("cf.edmute") === "1";
    v.addEventListener("loadedmetadata", () => {
      const dur = v.duration || 0;
      v.currentTime = keepTime !== null ? Math.min(keepTime, Math.max(0, dur - 0.05)) : Math.min(0.6, dur / 2);
      edSyncTransport();
    }, { once: true });
    for (const evt of ["play", "pause", "timeupdate", "durationchange", "volumechange", "ended"]) v.addEventListener(evt, edSyncTransport);
    v.addEventListener("play", () => S.el.previewBox?.querySelector("video")?.pause());
    v.addEventListener("click", edTogglePlay);
    v.addEventListener("error", () => { if (v.error) { ed.videoErr = true; edRenderMsg(); } });
    el.video = v; ed.videoErr = false;
    rc(el.media, v);
    edMakeRenderer();
  } else {
    el.video = null;
    const thumb = st.clip?.thumb;
    rc(el.media, thumb ? h("img", { class: "ed-poster", src: thumb, alt: "" }) : null);
  }
  edSyncTransport();
  ed.memo.msg = null; edRenderMsg();
}

function edTogglePlay() {
  const v = S.ed?.el.video; if (!v) return;
  if (v.paused) { if (v.ended) v.currentTime = 0; v.play().catch(() => {}); } else v.pause();
}

function edTransport() {
  const ed = S.ed, el = ed.el;
  el.playBtn = h("button", { class: "ed-play", type: "button", onclick: edTogglePlay }, ico("play"));
  el.seek = h("input", { class: "range ed-seek", type: "range", min: 0, max: 1, step: 0.01, value: 0, "aria-label": "Position im Clip" });
  el.seek.addEventListener("input", () => { const v = el.video; if (v) v.currentTime = Number(el.seek.value); });
  el.time = h("span", { class: "ed-time tabular" });
  el.mute = h("button", {
    class: "icon-btn sm", type: "button", onclick: () => {
      const v = el.video; if (!v) return;
      v.muted = !v.muted; lsSet("cf.edmute", v.muted ? "1" : "0");
    },
  });
  return h("div", { class: "ed-transport" }, el.playBtn, el.seek, el.time, el.mute);
}
function edSyncTransport() {
  const ed = S.ed; if (!ed?.el.playBtn) return;
  const el = ed.el, v = el.video;
  const dur = v?.duration && isFinite(v.duration) ? v.duration : (ed.st.clip?.duration_s || 0);
  const cur = v ? v.currentTime : 0;
  const playing = v && !v.paused && !v.ended;
  el.playBtn.disabled = !v; el.seek.disabled = !v; el.mute.disabled = !v;
  const want = playing ? "pause" : "play";
  if (el.playBtn.dataset.icon !== want) { rc(el.playBtn, ico(want)); el.playBtn.dataset.icon = want; }
  el.playBtn.setAttribute("aria-label", playing ? "Pause (Leertaste)" : "Abspielen (Leertaste)");
  el.playBtn.title = playing ? "Pause (Leertaste)" : "Abspielen (Leertaste)";
  el.seek.max = String(Math.max(0.1, dur));
  if (document.activeElement !== el.seek) el.seek.value = String(cur);
  el.seek.style.setProperty("--fill", `${dur ? (cur / dur) * 100 : 0}%`);
  el.time.textContent = `${fmtPrecise(cur)} / ${fmtTime(dur)}`;
  const muted = !!v?.muted, mi = muted ? "mute" : "volume";
  if (el.mute.dataset.icon !== mi) { rc(el.mute, ico(mi)); el.mute.dataset.icon = mi; }
  el.mute.setAttribute("aria-label", muted ? "Ton einschalten" : "Ton ausschalten");
  el.mute.title = muted ? "Ton einschalten" : "Ton ausschalten";
}

/** Plate notices: missing, stale, being made, failed. */
function edRenderMsg() {
  const ed = S.ed; if (!ed?.el.msg) return;
  const st = ed.st, t = ed.plateTask;
  const running = t && (t.state === "queued" || t.state === "running");
  const picDirty = edPicDirty();
  const elapsed = t?.state === "running" ? Math.max(0, Math.round(Date.now() / 1000 - (t.started || Date.now() / 1000))) : 0;
  const waitInfo = t?.state === "queued" ? waitText(t) : "";
  const key = [running, t?.state, t?.position, t?.cancel, waitInfo, t?.error, st.plate, st.plate_fresh, picDirty, elapsed, ed.videoErr].join("|");
  if (ed.memo.msg === key) return;
  ed.memo.msg = key;
  const makeBtn = (label, cls = "btn primary") => h("button", { class: cls, type: "button", onclick: edMakePlate }, ico("refresh"), label);
  let node = null;
  const cancelBtn = (label) => h("button", { class: "btn sm ed-msg-cancel", type: "button", onclick: edCancelPlate }, ico("x"), label);
  if (running && t.state === "queued") {
    node = h("div", { class: "ed-msg center", role: "status" },
      h("div", { class: "ed-msg-icon" }, ico("queue")),
      h("strong", { text: t.position ? `In der Warteschlange, Platz ${t.position}` : "In der Warteschlange" }),
      h("span", { class: "small", text: waitInfo }),
      h("span", { class: "ed-msg-btns" },
        h("button", { class: "btn sm", type: "button", onclick: () => openQueue() }, ico("queue"), "Ansehen"),
        cancelBtn("Abbrechen")));
  } else if (running) {
    node = h("div", { class: "ed-msg center", role: "status" },
      h("div", { class: "spinner lg" }),
      h("strong", { text: t.cancel ? "Wird abgebrochen …" : "Vorschau wird erstellt …" }),
      h("span", { class: "small", text: `${edPlateStep(t.step)} · ${elapsed} s` }),
      !t.cancel && cancelBtn("Abbrechen"));
  } else if (t && t.state === "failed") {
    node = h("div", { class: "ed-msg center", role: "alert" }, ico("alert"),
      h("strong", { text: "Die Vorschau konnte nicht erstellt werden." }),
      h("span", { class: "small", text: t.error || "Unbekannter Fehler" }),
      makeBtn("Nochmals versuchen"));
  } else if (!st.plate) {
    node = h("div", { class: "ed-msg center" }, h("div", { class: "ed-msg-icon" }, ico("film")),
      h("strong", { text: "Noch keine Vorschau" }),
      h("span", { class: "small", text: "Einmal erstellen – danach siehst du jede Änderung sofort mit Untertiteln." }),
      makeBtn(edDirty() ? "Speichern und Vorschau erstellen" : "Vorschau erstellen"));
  } else if (ed.videoErr) {
    node = h("div", { class: "ed-msg top" }, ico("alert"),
      h("span", { class: "grow" }, h("strong", { text: "Vorschau lässt sich nicht abspielen." })), makeBtn("Neu erstellen", "btn sm"));
  } else if (!st.plate_fresh) {
    node = h("div", { class: "ed-msg top" }, ico("alert"),
      h("span", { class: "grow" }, h("strong", { text: "Vorschau veraltet" }), h("span", { class: "sub", text: "Bild oder Zeiten wurden geändert." })),
      makeBtn(edDirty() ? "Speichern + erstellen" : "Vorschau erstellen", "btn sm primary"));
  } else if (picDirty) {
    node = h("div", { class: "ed-msg top info" }, ico("info"),
      h("span", { class: "grow" }, h("strong", { text: "Neues Bild noch nicht sichtbar" }), h("span", { class: "sub", text: "Erst speichern, dann neue Vorschau." })),
      makeBtn("Speichern + erstellen", "btn sm primary"));
  }
  rc(ed.el.msg, node);
}

function edPlateStep(step) {
  const base = String(step || "").split(":")[0];
  return {
    track: "Gesichter werden gesucht", subs: "Bild wird geprüft", reframe: "Ausschnitt wird berechnet",
    plate: "Video wird erstellt",
  }[base] || "Dauert meist nur einige Sekunden";
}

async function edMakePlate() {
  const ed = S.ed; if (!ed) return;
  const t = ed.plateTask;
  if (t && (t.state === "queued" || t.state === "running")) return;
  if (edDirty() && !(await edSave())) return;
  if (S.ed !== ed) return;
  try {
    const r = await api("POST", edPath(ed, "plate"));
    if (S.ed === ed) edWatchPlate(r.task_id);
    qKick();
  } catch (e) {
    toast(e.status === 409 ? `${e.message}. Die Vorschau geht, sobald sie fertig ist.` : e.message, { type: "err" });
  }
}
function edWatchPlate(id, started) {
  const ed = S.ed;
  clearTimeout(ed.plateTimer);
  ed.plateTask = { task_id: id, state: "queued", started: started || Date.now() / 1000 };
  edRenderMsg();
  const tick = async () => {
    if (S.ed !== ed) return;
    try {
      const t = await api("GET", `/api/tasks/${enc(id)}`);
      if (S.ed !== ed) return;
      ed.plateTask = t;
      if (t.state === "done") {
        await edReload();
        if (S.ed !== ed) return;
        ed.plateTask = null; edRenderMsg();
        toast("Vorschau ist bereit.");
        return;
      }
      if (t.state === "failed") { edRenderMsg(); return; }
      if (t.state === "cancelled") {
        ed.plateTask = null; ed.memo.msg = null; edRenderMsg(); edRenderBusy();
        toast("Vorschau abgebrochen.");
        return;
      }
    } catch (e) {
      if (e.status === 404) { ed.plateTask = { ...ed.plateTask, state: "failed", error: "Die Aufgabe ist nicht mehr bekannt (Server neu gestartet?)." }; edRenderMsg(); return; }
    }
    edRenderMsg(); edRenderBusy();
    ed.plateTimer = setTimeout(tick, ed.plateTask?.state === "queued" ? 1500 : 800);
  };
  ed.plateTimer = setTimeout(tick, 400);
}
async function edCancelPlate() {
  const ed = S.ed, t = ed?.plateTask;
  if (!t || !isOpenState(t.state)) return;
  const r = await cancelTask(t, { quiet: true });
  if (!r || S.ed !== ed) return;
  if (r.state === "cancelled") {
    clearTimeout(ed.plateTimer);
    ed.plateTask = null; ed.memo.msg = null; edRenderMsg(); edRenderBusy();
    toast("Vorschau abgebrochen.");
  } else { ed.plateTask = { ...ed.plateTask, ...r }; ed.memo.msg = null; edRenderMsg(); }
}
async function edResumePlate() {
  const ed = S.ed;
  try {
    const tasks = await api("GET", "/api/tasks");
    if (S.ed !== ed) return;
    const t = (tasks || []).find((x) => x.kind === "plate" && x.job_id === ed.jobId && x.clip_id === ed.clipId
      && (x.state === "queued" || x.state === "running"));
    if (t) edWatchPlate(t.task_id, t.started);
  } catch { /* ignore */ }
}

// ---------------------------------------------------------------- caption drag handle

function edCapHandle() {
  const cap = h("div", {
    class: "ed-cap", role: "slider", tabindex: 0, "aria-orientation": "vertical",
    "aria-label": "Höhe der Untertitel. Ziehen oder Pfeiltasten.", title: "Ziehen, um die Untertitel nach oben oder unten zu schieben",
  }, h("span", { class: "ed-cap-grip" }, ico("move"), h("span", { text: "Ziehen" })));
  cap.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const ed = S.ed; if (!ed) return;
    e.preventDefault();
    cap.setPointerCapture(e.pointerId);
    cap.focus({ preventScroll: true });
    const rect = ed.el.screen.getBoundingClientRect();
    const y0 = e.clientY, v0 = edCapY();
    ed.dragging = true; ed.el.screen.classList.add("dragging");
    const move = (ev) => {
      const v = edSnap(v0 + (ev.clientY - y0) / rect.height);
      edSet((d) => { d.style_overrides.position_y = v; }, { commit: false });
    };
    const up = () => {
      cap.removeEventListener("pointermove", move);
      cap.removeEventListener("pointerup", up);
      cap.removeEventListener("pointercancel", up);
      ed.dragging = false; ed.snap = null; ed.el.screen.classList.remove("dragging");
      edCommit(); edRefresh();
    };
    cap.addEventListener("pointermove", move);
    cap.addEventListener("pointerup", up);
    cap.addEventListener("pointercancel", up);
  });
  cap.addEventListener("keydown", (e) => {
    const ed = S.ed; if (!ed) return;
    const [lo, hi] = ed.st.limits || [0.1, 0.95];
    const cur = ed.draft.style_overrides.position_y ?? edCapY();
    const stepV = e.shiftKey ? 0.05 : 0.01;
    let v = null;
    if (e.key === "ArrowUp") v = cur - stepV;
    else if (e.key === "ArrowDown") v = cur + stepV;
    else if (e.key === "Home") v = lo;
    else if (e.key === "End") v = hi;
    if (v === null) return;
    e.preventDefault(); e.stopPropagation();
    edSet((d) => { d.style_overrides.position_y = round3(clamp(v, lo, hi)); });
  });
  return cap;
}

function edSnap(v) {
  const ed = S.ed;
  const [lo, hi] = ed.st.limits || [0.1, 0.95];
  v = clamp(v, lo, hi);
  const targets = [{ v: 0.5, label: "Mitte" }];
  const def = ed.capDef;
  if (typeof def === "number" && Math.abs(def - 0.5) > 0.02) targets.push({ v: def, label: "Standard" });
  ed.snap = null;
  for (const t of targets) if (Math.abs(v - t.v) < 0.013) { v = t.v; ed.snap = t; }
  return ed.snap ? round3(v) : Math.round(v * 200) / 200;   // snapped: exact value, else 0.5 % steps
}

/** Where the handle sits: the draft value while it is ahead of the server, else the centre the ASS really uses (caption_y). */
function edCapY() {
  const ed = S.ed;
  const pending = ed.dragging || ed.assFor !== editKey(ed.draft);
  const own = ed.draft.style_overrides.position_y;
  if (pending && own !== undefined) return own;
  return ed.capY ?? own ?? (Number(edVal("position_y")) || 0.68);
}

function edRenderCap() {
  const ed = S.ed, cap = ed.el.cap; if (!cap) return;
  const on = !!edBool("captions") && !!ed.el.video;
  cap.hidden = !on;
  if (!on) return;
  const [lo, hi] = ed.st.limits || [0.1, 0.95];
  const y = edCapY();
  const fs = Number(edVal("font_size")) || 110;
  const band = clamp((fs * 1.45) / (ed.st.height || 1920), 0.045, 0.3);
  cap.style.top = `${y * 100}%`;
  cap.style.height = `${band * 100}%`;
  cap.setAttribute("aria-valuemin", String(Math.round(lo * 100)));
  cap.setAttribute("aria-valuemax", String(Math.round(hi * 100)));
  cap.setAttribute("aria-valuenow", String(Math.round(y * 100)));
  cap.setAttribute("aria-valuetext", `${Math.round(y * 100)} % von oben`);
}

function edRenderGuides() {
  const ed = S.ed, g = ed.el.guides; if (!g) return;
  const [lo, hi] = ed.st.limits || [0.1, 0.95];
  const snap = ed.dragging ? ed.snap : null;
  const key = `${ed.dragging}|${snap?.label}|${lo}|${hi}`;
  if (ed.memo.guides === key) return;
  ed.memo.guides = key;
  if (!ed.dragging) { rc(g); return; }
  rc(g,
    h("i", { class: "ed-off", style: { top: 0, height: `${lo * 100}%` } }),
    h("i", { class: "ed-off", style: { top: `${hi * 100}%`, bottom: 0 } }),
    h("span", { class: "ed-limit-label", style: { top: `calc(${lo * 100}% + 4px)` }, text: "Bereich für Untertitel" }),
    snap ? h("i", { class: "ed-snap", style: { top: `${snap.v * 100}%` } }, h("span", { text: snap.label })) : null);
}

// ---------------------------------------------------------------- safe zone + notes

function edZone() {
  const ed = S.ed;
  if (ed.zone) return { safe: ed.zone, labels: ed.zone.platforms || [], fromJob: true, choices: [] };
  return zoneFor(ed.st.format);
}
function edToggleSafe() {
  if (!edZone()) return;
  safeOn = !safeOn;
  lsSet("cf.safezone", safeOn ? "1" : "0");
  edRefresh(true);
}
function edRenderSafe() {
  const ed = S.ed, box = ed.el.safe; if (!box) return;
  const z = edZone();
  const key = `${safeOn}|${JSON.stringify(z?.safe)}|${z?.labels}`;
  if (ed.memo.safe === key) return;
  ed.memo.safe = key;
  rc(box, z && safeOn ? safeLayer(z.safe, z.labels, { left: 0, top: 0, width: "100%", height: "100%" }) : null);
}

function edRenderUnder() {
  const ed = S.ed, box = ed?.el.under; if (!box) return;
  const z = edZone();
  const key = [safeOn, z?.labels, z?.pick, ed.notes.join("¦"), ed.assErr, ed.subErr].join("|");
  if (ed.memo.under === key) return;
  ed.memo.under = key;
  let ctl = null;
  if (z) {
    const btn = h("button", {
      class: "safe-btn", type: "button", "aria-pressed": String(safeOn), onclick: edToggleSafe,
      title: "Zeigt, welche Bereiche auf der Plattform von Buttons und Text verdeckt werden (S)",
    }, "Safe Zone", h("kbd", { text: "S" }));
    let pick = null;
    if (!z.fromJob && z.choices.length) {
      pick = h("button", { class: "safe-pick", type: "button", "aria-haspopup": "menu", "aria-label": `Plattform für die Safe Zone: ${z.labels[0]}` }, z.labels[0], ico("chevron"));
      pick.addEventListener("click", (ev) => { ev.stopPropagation(); safePicker(ed.st.format, z, pick); });
    }
    ctl = h("div", { class: "safe-ctl" }, btn, pick,
      h("span", { class: "muted small ed-drag-hint" }, ico("move"), "Untertitel im Bild ziehen"));
  }
  rc(box, ctl,
    ed.subErr ? h("div", { class: "hint warn" }, ico("alert"), "Die Live-Untertitel konnten nicht starten. Bitte die Seite neu laden.") : null,
    ed.assErr ? h("div", { class: "hint warn" }, ico("alert"), ed.assErr) : null,
    ed.notes.map((n) => h("div", { class: "hint" }, ico("info"), n)));
}

// ---------------------------------------------------------------- panel: captions

function edField(label, id, control, out, extra) {
  return h("div", { class: "ed-field" },
    h("div", { class: "ed-field-head" }, h("label", { for: id, text: label }), extra, out), control);
}

function edCaptionsPanel() {
  const ed = S.ed, syncs = ed.syncs;
  const sw = (key, label) => {
    const inp = h("input", { type: "checkbox" });
    inp.addEventListener("change", () => edSet((d) => { d[key] = inp.checked === !!ed.st.run[key] ? null : inp.checked; }));
    syncs.push(() => { inp.checked = !!edBool(key); });
    return h("label", { class: "switch" }, inp, label);
  };
  const slider = (key, label, min, max, step, fmt) => {
    const id = `ed-${key}`;
    const inp = h("input", { type: "range", class: "range", id, min, max, step });
    const out = h("output", { class: "ed-val tabular" });
    out.setAttribute("for", id);
    inp.addEventListener("input", () => edSet((d) => { d.style_overrides[key] = Number(inp.value); }, { commit: false }));
    inp.addEventListener("change", () => edCommit());
    syncs.push(() => {
      // Height: show where the captions really are when the person has not set one.
      const v = key === "position_y" ? Number(ed.draft.style_overrides.position_y ?? edCapY()) : Number(edVal(key));
      if (isNaN(v)) return;
      inp.value = String(v);
      out.textContent = fmt(v);
      inp.style.setProperty("--fill", `${((v - min) / (max - min)) * 100}%`);
      inp.setAttribute("aria-valuetext", fmt(v));
    });
    return [id, inp, out];
  };
  const color = (key, label) => {
    const id = `ed-${key}`;
    const inp = h("input", { type: "color", id });
    const hex = h("span", { class: "ed-hex tabular" });
    inp.addEventListener("input", () => edSet((d) => { d.style_overrides[key] = inp.value.toUpperCase(); }, { commit: false }));
    inp.addEventListener("change", () => edCommit());
    syncs.push(() => { const v = String(edVal(key) || "#000000"); inp.value = v.toLowerCase(); hex.textContent = v.toUpperCase(); });
    return h("label", { class: "ed-color", for: id }, inp, h("span", { class: "ed-color-text" }, h("span", { text: label }), hex));
  };

  // Style tiles
  const tiles = h("div", { class: "ed-tiles", role: "radiogroup", "aria-label": "Stil der Untertitel" });
  ed.renderTiles = () => {
    const cur = edStyleName();
    const rank = (n) => { const i = STYLE_ORDER.indexOf(n); return i < 0 ? 99 : i; };
    const names = [...ed.st.styles].sort((a, b) => rank(a) - rank(b));
    rc(tiles, names.map((name) => {
      const p = ed.presets[name];
      const words = p?.uppercase === false ? ["So", "geht's"] : ["SO", "GEHT'S"];
      const sample = h("span", { class: "ed-tile-sample", "aria-hidden": "true" });
      if (p) {
        sample.style.fontFamily = edFontFamily(p.font);
        sample.style.color = p.primary;
        const ow = p.outline ? Math.max(1, (p.outline / (p.font_size || 110)) * 22 * 2) : 0;
        sample.style.webkitTextStroke = ow ? `${ow.toFixed(1)}px ${p.outline_color}` : "";
        append(sample, [`${words[0]} `, h("span", { style: { color: p.highlight }, text: words[1] })]);
      } else append(sample, [h("span", { class: "skel", style: { display: "inline-block", width: "70%", height: "16px" } })]);
      return h("button", {
        class: "ed-tile", type: "button", role: "radio", "aria-checked": String(name === cur), "data-name": name,
        onclick: () => {
          if (name === edStyleName()) return;
          edSet((d) => {
            d.style = name === ed.st.run.style ? null : name;
            // A new look starts clean; only the chosen height stays.
            const pos = d.style_overrides.position_y;
            d.style_overrides = pos !== undefined ? { position_y: pos } : {};
          });
        },
      }, sample, h("span", { class: "ed-tile-name" }, STYLE_LABEL[name] || name, name === ed.st.run.style ? h("span", { class: "muted", text: " · Lauf" }) : null));
    }));
  };
  syncs.push(() => {
    const cur = edStyleName();
    for (const b of tiles.querySelectorAll(".ed-tile")) b.setAttribute("aria-checked", String(b.dataset.name === cur));
  });
  ed.renderTiles();

  const [lo, hi] = ed.st.limits || [0.1, 0.95];
  const fsz = slider("font_size", "Schriftgrösse", 40, 220, 2, (v) => String(Math.round(v)));
  const pos = slider("position_y", "Höhe", lo, hi, 0.005, (v) => `${Math.round(v * 100)} % von oben`);
  const outl = slider("outline", "Rand", 0, 20, 1, (v) => (v ? String(Math.round(v)) : "kein Rand"));
  const wpl = slider("words_per_line", "Wörter pro Zeile", 1, 8, 1, (v) => `${Math.round(v)} ${Math.round(v) === 1 ? "Wort" : "Wörter"}`);
  const posReset = h("button", {
    class: "link-btn", type: "button", title: "Höhe wie im Stil vorgesehen",
    onclick: () => edSet((d) => { delete d.style_overrides.position_y; }),
  }, "Standard");
  syncs.push(() => { posReset.hidden = ed.draft.style_overrides.position_y === undefined; });

  const upper = h("input", { type: "checkbox" });
  upper.addEventListener("change", () => edSet((d) => { d.style_overrides.uppercase = upper.checked; }));
  syncs.push(() => { upper.checked = !!edVal("uppercase"); });

  const clearOv = h("button", { class: "btn ghost sm", type: "button", onclick: () => edSet((d) => { d.style_overrides = {}; }) }, ico("undo"), "Eigene Anpassungen entfernen");
  syncs.push(() => { clearOv.hidden = !Object.keys(ed.draft.style_overrides).length; });

  const styleSet = h("fieldset", { class: "ed-fieldset" },
    h("legend", { class: "sr-only", text: "Aussehen der Untertitel" }),
    h("div", { class: "ed-section" }, h("div", { class: "ed-section-head" }, h("h3", { text: "Stil" })), tiles),
    h("div", { class: "ed-section" },
      h("div", { class: "ed-section-head" }, h("h3", { text: "Grösse und Platz" })),
      edField("Schriftgrösse", fsz[0], fsz[1], fsz[2]),
      edField("Höhe", pos[0], pos[1], pos[2], posReset),
      edField("Wörter pro Zeile", wpl[0], wpl[1], wpl[2]),
      edField("Rand", outl[0], outl[1], outl[2])),
    h("div", { class: "ed-section" },
      h("div", { class: "ed-section-head" }, h("h3", { text: "Farben" })),
      h("div", { class: "ed-colors" },
        color("primary", "Text"), color("highlight", "Aktuelles Wort"),
        color("keywords_color", "Schlüsselwörter"), color("outline_color", "Rand")),
      h("label", { class: "switch", style: { marginTop: "4px" } }, upper, "Grossbuchstaben")),
    h("div", { class: "ed-row-end" }, clearOv));
  const offHint = h("p", { class: "hint", style: { marginTop: "-4px" } }, ico("info"), "Untertitel sind aus. Schalte sie ein, um den Stil zu ändern.");
  syncs.push(() => { const on = !!edBool("captions"); styleSet.disabled = !on; styleSet.classList.toggle("off", !on); offHint.hidden = on; });

  return h("div", { class: "ed-panel-body" },
    h("div", { class: "ed-section ed-switches" }, sw("captions", "Untertitel zeigen"), sw("hook", "Hook-Text am Anfang")),
    edCliffSection(), offHint, styleSet);
}

/** M12: the teaser card at the end of a story part (only parts that have a next part). */
function edCliffSection() {
  const ed = S.ed, cf = ed.st.cliff;
  if (!cf) return null;
  const on = h("input", { type: "checkbox" });
  const txt = h("input", { class: "input", id: "ed-cliff", maxLength: 60, autocomplete: "off",
    placeholder: cf.auto ? "" : "Eigener Text (leer = nur die zweite Zeile)" });
  const off = cf.mode === "off";   // [series] cliffhanger = "off": only a line of your own shows the card
  const next = h("p", { class: "hint" }, ico("info"), off
    ? `Automatisch aus. Mit eigenem Text erscheint die Karte in den letzten ${String(cf.seconds).replace(".", ",")} s, darunter «${cf.next}».`
    : `Zeigt die letzten ${String(cf.seconds).replace(".", ",")} s, darunter «${cf.next}».`);
  on.addEventListener("change", () => edSet((d) => { d.cliff_text = on.checked ? null : ""; }));
  const toggle = h("label", { class: "switch" }, on, "Karte zeigen");
  txt.addEventListener("input", () => edSet((d) => {
    const v = txt.value.replace(/\s+/g, " ").trim();
    d.cliff_text = v && v !== cf.auto ? v : null;
  }, { commit: false }));
  txt.addEventListener("change", () => edCommit());
  ed.syncs.push(() => {
    const own = ed.draft.cliff_text;
    on.checked = own !== "" && (!!own || !off);
    txt.disabled = own === "";
    toggle.hidden = off;
    if (document.activeElement !== txt) txt.value = own ? own : (cf.auto || "");
  });
  return h("div", { class: "ed-section" },
    h("div", { class: "ed-section-head" }, h("h3", { text: "Cliffhanger am Ende" })),
    toggle,
    h("div", { class: "field" }, h("label", { for: "ed-cliff", text: "Text" }), txt),
    next);
}

const edLoadedFonts = new Set();
function edFontFamily(name) {
  const key = String(name || "").toLowerCase();
  const url = S.ed?.presetFonts?.[key] || S.ed?.fonts?.[key];
  if (url && !edLoadedFonts.has(key) && "FontFace" in window) {
    edLoadedFonts.add(key);
    try {
      const f = new FontFace(`cf-${key}`, `url("${url}")`);
      f.load().then((ff) => document.fonts.add(ff)).catch(() => edLoadedFonts.delete(key));
    } catch { /* bad font */ }
  }
  return url ? `"cf-${key}", var(--font-display)` : "var(--font-display)";
}

async function edLoadPresets() {
  const ed = S.ed;
  await Promise.all(ed.st.styles.map(async (name) => {
    try {
      const r = await api("POST", edPath(ed, "ass"), { edit: { ...canonEdit(ed.draft), style: name, style_overrides: {} } });
      if (S.ed !== ed) return;
      ed.presets[name] = r.style;
      Object.assign(ed.presetFonts, r.fonts || {});
    } catch { /* tile shows the name only */ }
  }));
  if (S.ed === ed) { ed.renderTiles?.(); edRefresh(); }
}

// ---------------------------------------------------------------- panel: picture

function edPicturePanel() {
  const ed = S.ed, syncs = ed.syncs, el = ed.el;
  const cards = h("div", { class: "ed-layouts", role: "radiogroup", "aria-label": "Bildaufteilung" },
    ed.st.layouts.map((name) => {
      const b = h("button", {
        class: "ed-layout", type: "button", role: "radio", "data-name": name,
        onclick: () => edSet((d) => {
          d.layout = name === ed.st.run.layout ? null : name;
          if (!["auto", "crop"].includes(d.layout ?? ed.st.run.layout)) d.crop_x = null;   // no crop: no position
        }),
      },
        h("span", { class: `ed-layout-pic lp-${name}`, "aria-hidden": "true" }, h("i"), h("i")),
        h("span", { class: "ed-layout-text" },
          h("strong", {}, h("span", { class: "ed-layout-name", text: LAYOUT_LABEL[name] || name }),
            name === ed.st.run.layout ? h("span", { class: "muted", text: " · Lauf" }) : null),
          h("span", { class: "muted small", text: LAYOUT_HINT[name] || "" })));
      return b;
    }));
  syncs.push(() => {
    const cur = edLayout();
    for (const b of cards.querySelectorAll(".ed-layout")) {
      b.setAttribute("aria-checked", String(b.dataset.name === cur));
      if (b.dataset.name === "auto") {
        const r = ed.resolved && ed.resolved !== "auto" ? (LAYOUT_SHORT[ed.resolved] || ed.resolved) : null;
        b.querySelector(".ed-layout-name").textContent = r ? `Automatisch (${r})` : "Automatisch";
        b.title = r ? `Für die aktuelle Vorschau hat «Automatisch» ${r} gewählt.` : "";
      }
    }
  });

  // Crop position (only for the crop layout)
  const follow = h("input", { type: "checkbox" });
  follow.addEventListener("change", () => edSet((d) => {
    if (follow.checked) { ed.lastCrop = d.crop_x ?? ed.lastCrop; d.crop_x = null; }
    else d.crop_x = ed.lastCrop ?? 0.5;
  }));
  const cx = h("input", { type: "range", class: "range", id: "ed-crop", min: 0, max: 1, step: 0.01 });
  const cxOut = h("output", { class: "ed-val tabular" });
  cxOut.setAttribute("for", "ed-crop");
  cx.addEventListener("input", () => edSet((d) => { d.crop_x = Number(cx.value); }, { commit: false }));
  cx.addEventListener("change", () => edCommit());
  el.cropFrame = h("div", { class: "crop-frame", "aria-hidden": "true" });
  el.cropWin = h("div", { class: "crop-win" });
  el.cropMsg = h("div", { class: "crop-msg" });
  el.cropFrame.append(el.cropWin, el.cropMsg);
  el.cropFrame.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || ed.draft.crop_x === null || !ed.cropAspect) return;
    e.preventDefault();
    el.cropFrame.setPointerCapture(e.pointerId);
    const rect = el.cropFrame.getBoundingClientRect();
    const ww = edCropWidth();
    const setX = (ev) => {
      const v = clamp((ev.clientX - rect.left) / rect.width, ww / 2, 1 - ww / 2);
      edSet((d) => { d.crop_x = Math.round(v * 100) / 100; }, { commit: false });
    };
    setX(e);
    const up = () => { el.cropFrame.removeEventListener("pointermove", setX); el.cropFrame.removeEventListener("pointerup", up); el.cropFrame.removeEventListener("pointercancel", up); edCommit(); };
    el.cropFrame.addEventListener("pointermove", setX);
    el.cropFrame.addEventListener("pointerup", up);
    el.cropFrame.addEventListener("pointercancel", up);
  });
  const cropSec = h("div", { class: "ed-section" },
    h("div", { class: "ed-section-head" }, h("h3", { text: "Ausschnitt" })),
    h("label", { class: "switch" }, follow, "Automatisch dem Gesicht folgen"),
    el.cropFrame,
    edField("Position links – rechts", "ed-crop", cx, cxOut));
  const autoHint = h("p", { class: "muted small", text: "«Automatisch» hat Zuschneiden gewählt. Eine feste Position gilt, solange es dabei bleibt." });
  cropSec.insertBefore(autoHint, cropSec.children[1]);
  syncs.push(() => {
    const lay = edLayout();
    const show = lay === "crop" || (lay === "auto" && ed.resolved === "crop");
    cropSec.hidden = !show;
    autoHint.hidden = lay !== "auto";
    if (show && !ed.cropLoad) edLoadCropFrame();
    const v = ed.draft.crop_x;
    follow.checked = v === null;
    cx.disabled = v === null;
    cx.value = String(v ?? 0.5);
    cx.style.setProperty("--fill", `${(v ?? 0.5) * 100}%`);
    cxOut.textContent = v === null ? "folgt dem Gesicht" : v < 0.45 ? `${Math.round(v * 100)} % · eher links` : v > 0.55 ? `${Math.round(v * 100)} % · eher rechts` : `${Math.round(v * 100)} % · Mitte`;
    edRenderCropWin();
  });

  const note = h("p", { class: "hint ed-pic-note" });
  syncs.push(() => {
    const dirty = edPicDirty();
    const lay = edLayout();
    const missed = !dirty && ed.layoutNote && ["split", "facecam"].includes(lay) && ed.resolved !== lay;
    note.classList.toggle("warn", dirty || !!missed);
    rc(note, ico(dirty || missed ? "alert" : "info"), dirty
      ? "Noch nicht in der Vorschau: erst «Speichern», dann «Vorschau erstellen»."
      : missed
        ? `«${LAYOUT_LABEL[lay] || lay}» passt bei diesem Clip nicht: ${ed.layoutNote} Die Vorschau zeigt darum «${LAYOUT_SHORT[ed.resolved] || ed.resolved}».`
        : "Bildänderungen brauchen eine neue Vorschau (dauert ein paar Sekunden).");
  });
  return h("div", { class: "ed-panel-body" }, note,
    h("div", { class: "ed-section" }, h("div", { class: "ed-section-head" }, h("h3", { text: "Bildaufteilung" })), cards),
    cropSec);
}

function edCropWidth() {
  const ed = S.ed;
  if (!ed.cropAspect) return 0.32;
  return clamp((ed.st.width / ed.st.height) / ed.cropAspect, 0.05, 1);
}
function edRenderCropWin() {
  const ed = S.ed, el = ed.el; if (!el.cropWin) return;
  const v = ed.draft.crop_x;
  const ww = edCropWidth();
  const c = clamp(v ?? 0.5, ww / 2, 1 - ww / 2);
  el.cropWin.style.width = `${ww * 100}%`;
  el.cropWin.style.left = `${(c - ww / 2) * 100}%`;
  el.cropFrame.classList.toggle("auto", v === null);
  el.cropFrame.classList.toggle("ready", !!ed.cropAspect);
  if (ed.cropAspect) el.cropFrame.style.aspectRatio = String(ed.cropAspect);
}

async function edLoadCropFrame() {
  const ed = S.ed, el = ed.el;
  if (ed.cropLoad || !el.cropFrame) return;
  ed.cropLoad = true;
  rc(el.cropMsg, h("div", { class: "spinner" }));
  const c = ed.st.clip;
  try {
    const at = c.start + Math.min(3, (c.end - c.start) / 3);
    const p = await api("GET", `/api/jobs/${enc(ed.jobId)}/preview?start=${at.toFixed(2)}&end=${Math.min(c.end, at + 2).toFixed(2)}`);
    if (S.ed !== ed) return;
    const v = h("video", { muted: true, preload: "auto", playsInline: true, tabindex: -1 });
    v.muted = true;
    v.addEventListener("loadedmetadata", () => {
      ed.cropAspect = v.videoWidth && v.videoHeight ? v.videoWidth / v.videoHeight : 16 / 9;
      v.currentTime = Math.max(0, at - (p.offset || 0));
      rc(el.cropMsg);
      edRenderCropWin();
    }, { once: true });
    v.addEventListener("error", () => rc(el.cropMsg, h("span", { class: "small", text: "Bild konnte nicht geladen werden." })));
    v.src = p.url;
    el.cropVideo = v;
    el.cropFrame.prepend(v);
  } catch (e) {
    if (S.ed !== ed) return;
    rc(el.cropMsg, h("span", { class: "small", text: e.status === 404 ? "Bild hier nicht verfügbar (nur Ton geladen). Der Regler funktioniert trotzdem." : e.message }));
  }
}

// ---------------------------------------------------------------- panel: trim (reuses the review trim editor)

function edTrimPanel() {
  const ed = S.ed;
  ed.el.trimSlot = h("div", { class: "ed-trim" });
  return h("div", { class: "ed-panel-body" },
    h("p", { class: "hint" }, ico("info"), "Zeiten und Wörter werden sofort gespeichert. Danach braucht es eine neue Vorschau."),
    ed.el.trimSlot);
}

// ---------------------------------------------------------------- panel: templates

async function edLoadTemplates() {
  const ed = S.ed;
  try { S.templates = await api("GET", "/api/templates"); }
  catch { S.templates = S.templates || []; }
  if (S.ed === ed) edRenderTemplates();
}

function edTemplatesPanel() {
  const ed = S.ed;
  ed.el.tplList = h("div", { class: "tpl-list" });
  const name = h("input", { class: "input", id: "ed-tpl-name", maxLength: 60, autocomplete: "off", placeholder: "z. B. Mein Podcast-Look" });
  const warn = h("p", { class: "hint", hidden: true });
  const save = h("button", { class: "btn primary", type: "submit" }, ico("check"), "Als Vorlage speichern");
  const upd = () => {
    const v = name.value.trim().toLowerCase();
    const hit = (S.templates || []).find((t) => t.name.toLowerCase() === v || t.id === slug(v));
    warn.hidden = !hit;
    if (hit) rc(warn, ico("info"), `Ersetzt die bestehende Vorlage «${hit.name}».`);
    save.disabled = !v;
  };
  name.addEventListener("input", upd);
  name.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); name.value = ""; upd(); name.blur(); } });
  const form = h("form", { class: "tpl-form" },
    h("label", { for: "ed-tpl-name", class: "field-label", text: "Name der Vorlage" }),
    h("div", { class: "tpl-form-row" }, name, save), warn,
    h("p", { class: "muted small", text: "Speichert Stil, Farben, Grösse, Höhe, Bildaufteilung, Hook und Untertitel an/aus – nicht den Bildausschnitt." }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = name.value.trim(); if (!n) return;
    const edit = canonEdit(ed.draft); delete edit.crop_x;
    save.disabled = true;
    try {
      await api("POST", "/api/templates", { name: n, edit });
      name.value = ""; upd();
      toast(`Vorlage «${n}» gespeichert.`);
      await edLoadTemplates();
    } catch (err) { toastErr(err); save.disabled = false; }
  });
  upd();
  if (S.templates) queueMicrotask(edRenderTemplates);
  else rc(ed.el.tplList, h("div", { class: "skel", style: { height: "48px" } }));
  return h("div", { class: "ed-panel-body" },
    h("div", { class: "ed-section" }, h("div", { class: "ed-section-head" }, h("h3", { text: "Vorlage anwenden" })), ed.el.tplList),
    h("div", { class: "ed-section" }, h("div", { class: "ed-section-head" }, h("h3", { text: "Aktuellen Look speichern" })), form));
}

function edTplDesc(t) {
  const e = canonEdit(t.edit), bits = [];
  bits.push(e.style ? `Stil ${STYLE_LABEL[e.style] || e.style}` : "Stil vom Lauf");
  if (e.layout) bits.push(LAYOUT_LABEL[e.layout] || e.layout);
  const n = Object.keys(e.style_overrides).length;
  if (n) bits.push(`${n} ${n === 1 ? "Anpassung" : "Anpassungen"}`);
  if (e.captions === false) bits.push("ohne Untertitel");
  if (e.hook === false) bits.push("ohne Hook");
  return bits.join(" · ");
}

function edRenderTemplates() {
  const ed = S.ed, box = ed?.el.tplList; if (!box) return;
  const list = S.templates || [];
  if (!list.length) {
    rc(box, h("div", { class: "tpl-empty" }, ico("layers"),
      h("p", { text: "Noch keine Vorlagen. Speichere unten deinen Look – dann kannst du ihn bei anderen Clips mit einem Klick verwenden." })));
    return;
  }
  rc(box, list.map((t) => {
    if (ed.tplDel === t.id) {
      return h("div", { class: "tpl-row confirm", role: "group", "aria-label": `Vorlage ${t.name} löschen` },
        h("div", { class: "grow" }, h("strong", { text: `«${t.name}» löschen?` }), h("div", { class: "muted small", text: "Das lässt sich nicht rückgängig machen." })),
        h("button", { class: "btn sm danger", type: "button", onclick: () => edDeleteTemplate(t) }, ico("trash"), "Löschen"),
        h("button", { class: "btn ghost sm", type: "button", onclick: () => { ed.tplDel = null; edRenderTemplates(); } }, "Abbrechen"));
    }
    return h("div", { class: "tpl-row" },
      h("div", { class: "grow" }, h("strong", { text: t.name }), h("div", { class: "muted small", text: edTplDesc(t) })),
      h("button", { class: "btn sm", type: "button", onclick: () => edApplyTemplate(t) }, "Anwenden"),
      h("button", {
        class: "icon-btn sm", type: "button", "aria-label": `Vorlage «${t.name}» löschen`, title: "Löschen",
        onclick: () => { ed.tplDel = t.id; edRenderTemplates(); box.querySelector(".tpl-row.confirm .btn")?.focus(); },
      }, ico("trash")));
  }));
}

function edApplyTemplate(t) {
  edSet((d) => {
    const tpl = canonEdit(t.edit), cx = d.crop_x;
    Object.assign(d, tpl);
    d.crop_x = cx;   // the crop position belongs to this clip
  });
  toast(`Vorlage «${t.name}» angewendet. Mit «Speichern» übernehmen.`, { action: { label: "Rückgängig", fn: edUndo } });
}

async function edDeleteTemplate(t) {
  const ed = S.ed;
  try {
    await api("DELETE", `/api/templates/${enc(t.id)}`);
    ed.tplDel = null;
    S.templates = (S.templates || []).filter((x) => x.id !== t.id);
    edRenderTemplates();
    toast(`Vorlage «${t.name}» gelöscht.`);
  } catch (e) { toastErr(e); }
}

// ---------------------------------------------------------------- keyboard (editor)

function edKey(e) {
  const ed = S.ed;
  const text = isTextEntry(e.target);
  const mod = e.ctrlKey || e.metaKey;
  if (mod && !e.altKey) {
    const k = e.key.toLowerCase();
    if (k === "s") { e.preventDefault(); if (ed?.st) edSave(); return; }
    if (text || !ed?.st) return;
    if (k === "z" && !e.shiftKey) { e.preventDefault(); edUndo(); return; }
    if ((k === "z" && e.shiftKey) || k === "y") { e.preventDefault(); edRedo(); return; }
    return;
  }
  if (e.key === "Escape") {
    if (closePop()) { e.preventDefault(); return; }
    if (text) { e.target.blur(); return; }
    e.preventDefault(); edLeave(); return;
  }
  if (text || e.altKey || mod || !ed?.st) return;
  if (S.pop) return;
  if (e.key === "?" || (e.shiftKey && e.code === "Slash")) { e.preventDefault(); openHelp(); return; }
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (k === " ") {
    const t = e.target;
    if (t?.tagName === "BUTTON" || t?.tagName === "A" || t?.type === "checkbox" || t?.type === "radio") return;
    e.preventDefault();
    edTogglePlay();
    return;
  }
  if (k === "s") { e.preventDefault(); edToggleSafe(); }
}

// ================================================================ keyboard

document.addEventListener("pointerdown", () => { S._userInteracted = true; }, { capture: true });

document.addEventListener("keydown", (e) => {
  S._userInteracted = true;
  const help = $("#help-dialog");
  if (help.open || qIsOpen()) return;
  if (S.page === "editor") { edKey(e); return; }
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
    case "b": if (c) { e.preventDefault(); goEditor(c.clip_id); } break;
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

$("#queue-btn").addEventListener("click", openQueue);
$("#queue-drawer").addEventListener("click", (e) => {
  if (e.target.closest("[data-close]") || e.target === e.currentTarget) e.currentTarget.close();
});
$("#queue-drawer").addEventListener("close", () => { Q.confirm = null; document.body.append($("#toasts")); qKick(); });

// ================================================================ start

route();
qPoll();
