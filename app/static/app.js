"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p) => `${Math.round((p || 0) * 100)}%`;

const state = { me: null, regOpen: false, books: [], filter: "reading", query: "", view: "library" };

async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: { "X-Requested-With": "dogear" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  if (res.status === 401 && !path.startsWith("/api/login") && !path.startsWith("/api/password")) {
    showAuth();
    throw new Error("Signed out");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed");
  return data;
}

// ------------------------------------------------------------------ time helpers
function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  const units = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]];
  for (const [name, secs] of units) {
    const n = Math.floor(s / secs);
    if (n >= 1) return `${n} ${name}${n > 1 ? "s" : ""} ago`;
  }
  return "just now";
}
const fmtDate = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
const fmtDateTime = (ts) => new Date(ts * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const dayKey = (d) => `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;

// ------------------------------------------------------------------ book helpers
const SPINE_COLORS = ["#b4532a", "#4f6d7a", "#6b5b95", "#4f7a4a", "#8c6b3f", "#9a4a5d", "#3d6b6b", "#7a5230"];
function spineColor(doc) {
  let h = 0;
  for (const c of doc) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return SPINE_COLORS[h % SPINE_COLORS.length];
}
function bookName(b) {
  return b.name || null;
}
function initial(b) {
  const n = bookName(b);
  return n ? n.trim().charAt(0).toUpperCase() : "?";
}

// ------------------------------------------------------------------ auth
let authMode = "login";
function showAuth() {
  $("#app").hidden = true;
  $("#auth").hidden = false;
  renderAuthMode();
}
function renderAuthMode() {
  const isLogin = authMode === "login";
  $("#auth-submit").textContent = isLogin ? "Sign in" : "Create account";
  $("#auth-form").password.autocomplete = isLogin ? "current-password" : "new-password";
  const sw = $("#auth-switch");
  if (isLogin && state.regOpen) sw.innerHTML = `No account? <button class="link" id="to-register">Register</button>`;
  else if (!isLogin) sw.innerHTML = `Have an account? <button class="link" id="to-login">Sign in</button>`;
  else sw.textContent = "";
  $("#to-register")?.addEventListener("click", () => { authMode = "register"; renderAuthMode(); });
  $("#to-login")?.addEventListener("click", () => { authMode = "login"; renderAuthMode(); });
}
$("#auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  $("#auth-error").textContent = "";
  try {
    state.me = await api(authMode === "login" ? "/api/login" : "/api/register", {
      method: "POST",
      body: { username: f.username.value.trim(), password: f.password.value },
    });
    f.password.value = "";
    startApp();
  } catch (err) {
    $("#auth-error").textContent = err.message;
  }
});
$("#logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" }).catch(() => {});
  state.me = null;
  authMode = "login";
  showAuth();
});

// ------------------------------------------------------------------ navigation
function setView(name) {
  state.view = name;
  $$(".topbar nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${name}`));
  if (name === "library") loadBooks();
  if (name === "stats") loadStats();
  if (name === "settings") $("#server-url").textContent = location.origin;
  if (name === "admin") loadAdmin();
  history.replaceState(null, "", `#${name}`);
}
$$(".topbar nav button").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));

function startApp() {
  $("#auth").hidden = true;
  $("#app").hidden = false;
  $("#who").textContent = state.me.username;
  $("#nav-admin").hidden = !state.me.is_admin;
  const wanted = location.hash.slice(1);
  setView(["library", "stats", "settings", "admin"].includes(wanted) && (wanted !== "admin" || state.me.is_admin) ? wanted : "library");
}

// ------------------------------------------------------------------ library
async function loadBooks() {
  state.books = await api("/api/books");
  renderBooks();
}
$("#search").addEventListener("input", (e) => { state.query = e.target.value.toLowerCase(); renderBooks(); });
$$("#filter button").forEach((b) => b.addEventListener("click", () => {
  state.filter = b.dataset.filter;
  $$("#filter button").forEach((x) => x.classList.toggle("active", x === b));
  renderBooks();
}));

function renderBooks() {
  const all = state.books;
  const reading = all.filter((b) => !b.finished_at);
  let list = state.filter === "reading" ? reading : state.filter === "finished" ? all.filter((b) => b.finished_at) : all;
  if (state.query) {
    list = list.filter((b) => [b.name, b.title, b.authors, b.filename, b.document].some((v) => v && v.toLowerCase().includes(state.query)));
  }
  $("#summary").textContent = all.length
    ? `${all.length} book${all.length > 1 ? "s" : ""} synced · ${reading.length} in progress · ${all.length - reading.length} finished`
    : "";
  $("#books").innerHTML = list.map((b) => {
    const name = bookName(b);
    const done = !!b.finished_at;
    return `<button class="book" data-doc="${esc(b.document)}">
      <div class="spine" style="background:${spineColor(b.document)}">${esc(initial(b))}</div>
      <div class="book-body">
        <div class="book-title ${name ? "" : "unknown"}">${name ? esc(name) : `Untitled · ${esc(b.document.slice(0, 8))}`}</div>
        <div class="book-author">${esc(b.authors || (name ? "" : "No metadata yet"))}</div>
        <div class="bar ${done ? "done" : ""}"><i style="width:${Math.min(100, (b.percentage || 0) * 100)}%"></i></div>
        <div class="book-meta"><span>${done ? "Finished" : pct(b.percentage)}</span><span title="${esc(fmtDateTime(b.timestamp))}">${esc(b.device)} · ${ago(b.timestamp)}</span></div>
      </div></button>`;
  }).join("");
  $$("#books .book").forEach((el) => el.addEventListener("click", () => openBook(el.dataset.doc)));
  const empty = $("#empty");
  empty.hidden = list.length > 0;
  if (!all.length) {
    empty.innerHTML = `Nothing synced yet. Point KOReader's Progress sync at <code>${esc(location.origin)}</code> and open a book.`;
  } else {
    empty.textContent = state.query ? "No books match that search." : "Nothing here.";
  }
}

async function openBook(doc) {
  const b = await api(`/api/books/${encodeURIComponent(doc)}`);
  const name = bookName(b);
  const dlg = $("#book-dialog");
  $("#book-detail").innerHTML = `
    <div class="detail-head">
      <div class="spine" style="background:${spineColor(b.document)}">${esc(initial(b))}</div>
      <div>
        <h2>${name ? esc(name) : "Untitled book"}</h2>
        <div class="muted">${esc(b.authors || "")}</div>
        <div class="bar ${b.finished_at ? "done" : ""}" style="width:220px"><i style="width:${Math.min(100, b.percentage * 100)}%"></i></div>
        <div class="muted small">${pct(b.percentage)} · last on ${esc(b.device)} ${ago(b.timestamp)}</div>
      </div>
    </div>
    <div class="row">
      <input id="label-input" placeholder="Give this book a name" value="${esc(b.label || "")}" aria-label="Custom name">
      <button id="save-label">Save name</button>
    </div>
    <dl class="kv">
      ${b.title ? `<dt>Title</dt><dd>${esc(b.title)}</dd>` : ""}
      ${b.filename ? `<dt>File</dt><dd>${esc(b.filename)}</dd>` : ""}
      <dt>Document ID</dt><dd>${esc(b.document)}</dd>
      <dt>First synced</dt><dd>${fmtDate(b.first_seen)}</dd>
      ${b.finished_at ? `<dt>Finished</dt><dd>${fmtDate(b.finished_at)}</dd>` : ""}
      <dt>Position</dt><dd>${esc(b.progress)}</dd>
    </dl>
    <h3>Reading sessions</h3>
    <ul class="timeline">${b.history.length ? b.history.map((h) => {
      const d = h.to - h.from;
      return `<li><span>${fmtDateTime(h.end)} · ${esc(h.device)}<br><span class="muted small">${pct(h.from)} → ${pct(h.to)}</span></span>
        <span class="delta ${d <= 0 ? "neg" : ""}">${d > 0 ? "+" : ""}${(d * 100).toFixed(1)}%</span></li>`;
    }).join("") : `<li class="muted">No sessions recorded.</li>`}</ul>
    <div class="row">
      <button id="toggle-finished">${b.finished_at ? "Mark as not finished" : "Mark as finished"}</button>
      <button class="danger" id="forget-book" style="margin-left:auto">Remove from sync</button>
    </div>`;
  $("#save-label").onclick = async () => {
    await api(`/api/books/${encodeURIComponent(doc)}`, { method: "PATCH", body: { label: $("#label-input").value } });
    dlg.close(); loadBooks();
  };
  $("#toggle-finished").onclick = async () => {
    await api(`/api/books/${encodeURIComponent(doc)}`, { method: "PATCH", body: { finished: !b.finished_at } });
    dlg.close(); loadBooks();
  };
  $("#forget-book").onclick = async () => {
    if (!confirm("Remove this book's synced position and history from the server? Your devices keep their own copy.")) return;
    await api(`/api/books/${encodeURIComponent(doc)}`, { method: "DELETE" });
    dlg.close(); loadBooks();
  };
  dlg.showModal();
}
$("#book-dialog").addEventListener("click", (e) => { if (e.target.id === "book-dialog") e.target.close(); });

// ------------------------------------------------------------------ stats
async function loadStats() {
  const [{ sessions, devices }, books] = await Promise.all([api("/api/stats"), api("/api/books")]);
  state.books = books;
  const perDay = new Map();
  for (const s of sessions) {
    const gain = Math.max(0, s.to - s.from);
    const k = dayKey(new Date(s.end * 1000));
    const cur = perDay.get(k) || { gain: 0, n: 0 };
    cur.gain += gain; cur.n += 1;
    perDay.set(k, cur);
  }
  // streak: consecutive days with a session, ending today or yesterday
  let streak = 0;
  const d = new Date();
  if (!perDay.has(dayKey(d))) d.setDate(d.getDate() - 1);
  while (perDay.has(dayKey(d))) { streak++; d.setDate(d.getDate() - 1); }

  const year = new Date().getFullYear();
  const finishedThisYear = books.filter((b) => b.finished_at && new Date(b.finished_at * 1000).getFullYear() === year).length;
  const booksRead = [...perDay.values()].reduce((a, v) => a + v.gain, 0);
  $("#tiles").innerHTML = [
    [finishedThisYear, `finished in ${year}`],
    [books.filter((b) => !b.finished_at).length, "in progress"],
    [`${streak}`, `day streak`],
    [booksRead.toFixed(1), "books' worth read, past year"],
  ].map(([v, l]) => `<div class="tile"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");

  // heatmap: 53 weeks ending this week, columns are weeks (Sun..Sat)
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const start = new Date(today); start.setDate(start.getDate() - 7 * 52 - today.getDay());
  const cells = [];
  for (let day = new Date(start); day <= today; day.setDate(day.getDate() + 1)) {
    const v = perDay.get(dayKey(day));
    const g = v ? v.gain : 0;
    const lvl = !v ? 0 : g < 0.02 ? 1 : g < 0.06 ? 2 : g < 0.15 ? 3 : 4;
    const label = `${day.toLocaleDateString()}: ${v ? `${(g * 100).toFixed(1)}% across ${v.n} session${v.n > 1 ? "s" : ""}` : "no reading"}`;
    cells.push(`<i class="l${lvl}" title="${esc(label)}"></i>`);
  }
  $("#heatmap").innerHTML = cells.join("");

  // 30-day bars
  const bars = [];
  let max = 0.0001;
  const days = [];
  for (let i = 29; i >= 0; i--) {
    const day = new Date(today); day.setDate(day.getDate() - i);
    const g = perDay.get(dayKey(day))?.gain || 0;
    days.push([day, g]); max = Math.max(max, g);
  }
  for (const [day, g] of days) {
    bars.push(`<i class="${g ? "" : "zero"}" style="height:${g ? Math.max(3, (g / max) * 100) : 1}%" title="${esc(day.toLocaleDateString())}: ${(g * 100).toFixed(1)}%"></i>`);
  }
  $("#bars").innerHTML = bars.join("");

  $("#devices").innerHTML = devices.length
    ? devices.map((x) => `<li><span>${esc(x.device)}</span><span>${x.updates} session${x.updates > 1 ? "s" : ""} · ${ago(x.last_seen)}</span></li>`).join("")
    : `<li class="muted">No devices yet.</li>`;
}

// ------------------------------------------------------------------ settings
$("#copy-url").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(location.origin); $("#copy-url").textContent = "Copied"; } catch { /* ignore */ }
  setTimeout(() => ($("#copy-url").textContent = "Copy"), 1500);
});
$("#pw-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, msg = $("#pw-msg");
  msg.className = "error";
  try {
    await api("/api/password", { method: "POST", body: { current: f.current.value, new: f.new.value } });
    f.reset();
    msg.textContent = "Password changed. Log in again in KOReader on your devices.";
    msg.className = "error ok";
  } catch (err) { msg.textContent = err.message; }
});
$("#delete-account").addEventListener("click", async () => {
  if (!confirm("Delete your account and all synced progress? This cannot be undone.")) return;
  await api("/api/account", { method: "DELETE" });
  state.me = null;
  showAuth();
});

// ------------------------------------------------------------------ admin
async function loadAdmin() {
  const data = await api("/api/admin/users");
  $("#reg-toggle").checked = data.registration_open;
  $("#users").innerHTML = data.users.map((u) => `<tr>
    <td>${esc(u.username)}${u.is_admin ? '<span class="badge">admin</span>' : ""}</td>
    <td>${u.books}</td><td>${ago(u.last_sync)}</td><td>${fmtDate(u.created_at)}</td>
    <td>${u.username === state.me.username ? "" : `<button class="link" data-del="${u.id}" data-name="${esc(u.username)}">Delete</button>`}</td></tr>`).join("");
  $$("#users [data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`Delete ${b.dataset.name} and all their sync data?`)) return;
    await api(`/api/admin/users/${b.dataset.del}`, { method: "DELETE" });
    loadAdmin();
  }));
}
$("#reg-toggle").addEventListener("change", async (e) => {
  await api("/api/admin/registration", { method: "POST", body: { open: e.target.checked } });
});
$("#add-user").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  $("#add-user-msg").textContent = "";
  try {
    await api("/api/admin/users", { method: "POST", body: { username: f.username.value.trim(), password: f.password.value } });
    f.reset(); loadAdmin();
  } catch (err) { $("#add-user-msg").textContent = err.message; }
});

// ------------------------------------------------------------------ boot
(async () => {
  const s = await api("/api/session");
  state.regOpen = s.registration_open;
  if (s.user) { state.me = s.user; startApp(); } else showAuth();
})();
