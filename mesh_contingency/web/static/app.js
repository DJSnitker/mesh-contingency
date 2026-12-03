"use strict";
// Reads /api/conversations every few seconds and shows it; sends messages
// with /api/send, marks favorites with /api/favorite and runs the admin buttons with /api/command. Everything
// from the mesh goes in as text (textContent), never as HTML.
const REFRESH_MS = 3000;
const $ = (id) => document.getElementById(id);
let data = null;
let picked = null;
const seen = {}; // conversation id -> time of the newest message seen
let firstLoad = true;
let sending = false;
let starring = false;
let tab = "channels"; // the list showing: "channels" or "contacts"
const CONFIRM_MS = 4000; // how long a button waits for its second click
const RUNNING_MS = 1000; // how often to look again while a command runs
let shownRun = 0; // the id of the run the result panel is for
let closedRun = 0; // the newest run whose result was closed
let actionError = null; // why the last button press didn't start a command
let runningTimer = null;

const STATUS = { sending: "sending…", sent: "sent", delivered: "delivered", "not delivered": "not delivered",
  failed: "not sent" };
const BAD = new Set(["not delivered", "failed"]);
const KINDS = { chat: "companion", repeater: "repeater", room: "room server", sensor: "sensor" };

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function when(t) {
  const d = new Date(t * 1000);
  const today = new Date().toDateString() === d.toDateString();
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return today ? time : `${d.toLocaleDateString([], { month: "short", day: "numeric" })} ${time}`;
}

function ago(t) {
  if (!t) return "never heard";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 90) return "heard just now";
  if (s < 5400) return `heard ${Math.round(s / 60)} min ago`;
  if (s < 129600) return `heard ${Math.round(s / 3600)} h ago`;
  return `heard ${Math.round(s / 86400)} days ago`;
}

function hops(n) {
  if (n === null || n === undefined) return "";
  return n === 0 ? "direct" : `${n} hop${n === 1 ? "" : "s"}`;
}

function contact(id) {
  return data ? data.contacts.find((c) => c.id === id) : undefined;
}

// Every conversation the page can show: channels, direct messages, and a
// contact with no messages yet (an empty conversation, to start one).
function find(id) {
  if (!data || !id) return undefined;
  const found = [...data.channels, ...data.direct].find((c) => c.id === id);
  if (found) return found;
  const c = contact(id);
  return c ? { id: c.id, name: c.name, messages: [] } : undefined;
}

function newest(convo) {
  const m = convo.messages;
  return m.length ? m[m.length - 1].time : 0;
}

function unread(convo) {
  const since = seen[convo.id] || 0;
  return convo.messages.filter((m) => !m.own && m.time > since).length;
}

function button(id, name, sub, count, dim, favorite) {
  const b = el("button", "item" + (id === picked ? " picked" : "") + (dim ? " dim" : ""));
  b.type = "button";
  const label = el("span", "name");
  const title = el("span", "");
  if (favorite) title.append(el("span", "fav", "★"));
  title.append(name);
  label.append(title);
  label.append(el("span", "last", sub));
  b.append(label);
  if (count && id !== picked) b.append(el("span", "badge", String(count)));
  b.addEventListener("click", () => pick(id));
  return b;
}

function convoButton(convo) {
  const last = convo.messages[convo.messages.length - 1];
  const sub = last ? `${last.sender ? last.sender + ": " : ""}${last.text}` : "no messages yet";
  return button(convo.id, convo.name, sub, unread(convo));
}

function drawList() {
  const channels = $("channels");
  channels.replaceChildren(...data.channels.map(convoButton));
  if (!data.channels.length) channels.append(el("p", "none", "No channels on the radio."));
  const direct = $("direct");
  direct.replaceChildren(...data.direct.map(convoButton));
  if (!data.direct.length) direct.append(el("p", "none", "None since the bot started."));
  drawContacts();
  drawTabs();
}

// Unread messages in the conversations a tab lists, but not the one open.
function tabUnread(convos) {
  return convos.filter((c) => c.id !== picked).reduce((n, c) => n + unread(c), 0);
}

function drawTabs() {
  for (const [name, convos] of [["channels", data ? data.channels : []], ["contacts", data ? data.direct : []]]) {
    const on = name === tab;
    $(`tab-${name}`).setAttribute("aria-selected", String(on));
    $(`tab-${name}`).tabIndex = on ? 0 : -1;
    $(`pane-${name}`).hidden = !on;
    const n = tabUnread(convos);
    $(`unread-${name}`).hidden = !n;
    $(`unread-${name}`).textContent = String(n);
  }
}

function showTab(name) {
  tab = name;
  try { sessionStorage.setItem("tab", name); } catch (e) { /* private window */ }
  drawTabs();
}

// The time of the newest message with a contact, or 0.
function lastMessage(c) {
  const convo = data.direct.find((d) => d.id === c.id);
  return convo ? newest(convo) : 0;
}

const SORTS = {
  heard: (a, b) => (b.heard || 0) - (a.heard || 0),
  messages: (a, b) => lastMessage(b) - lastMessage(a) || (b.heard || 0) - (a.heard || 0),
  name: () => 0,
};

// Favorites first, then by the chosen order, then by name.
function drawContacts() {
  const wanted = $("search").value.trim().toLowerCase();
  const kind = $("kind").value;
  const order = SORTS[$("sort").value] || SORTS.heard;
  const shown = data.contacts
    .filter((c) => kind === "all" || (kind === "favorite" ? c.favorite : c.type === kind))
    .filter((c) => !wanted || c.name.toLowerCase().includes(wanted) || c.key.startsWith(wanted))
    .sort((a, b) => (b.favorite - a.favorite) || order(a, b) || a.name.localeCompare(b.name));
  const total = data.contacts.length;
  $("contact-count").textContent = shown.length === total ? String(total) : `${shown.length} of ${total}`;
  const box = $("contacts");
  box.replaceChildren(...shown.map((c) => {
    const type = c.type && c.type !== "chat" ? `${KINDS[c.type] || c.type} · ` : "";
    return button(c.id, c.name, `${type}${ago(c.heard)}${c.hops !== null ? " · " + hops(c.hops) : ""}`, 0,
      !c.can_message, c.favorite);
  }));
  if (!shown.length) {
    box.append(el("p", "none", wanted || kind !== "all" ? "No contact matches." : "No contacts on the radio."));
  }
}

function drawStar(c) {
  const star = $("star");
  star.hidden = !c;
  if (!c) return;
  star.textContent = c.favorite ? "★ Favorite" : "☆ Favorite";
  star.setAttribute("aria-pressed", String(c.favorite));
  star.title = c.favorite ? "Remove from favorites (kept on the radio)" : "Add to favorites (kept on the radio)";
}

function drawChat() {
  const convo = find(picked);
  const box = $("messages");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.replaceChildren();
  $("chat-title").textContent = convo ? convo.name : "Pick a conversation";
  const c = contact(picked);
  $("chat-info").textContent = c ? [KINDS[c.type] || c.type, ago(c.heard), hops(c.hops), c.key].filter(Boolean)
    .join(" · ") : "";
  $("empty").hidden = Boolean(convo && convo.messages.length);
  drawCompose(convo, c);
  drawStar(c);
  if (!convo) return;
  for (const m of convo.messages) {
    const li = el("li", m.own ? "msg own" : "msg");
    li.append(el("div", "who", m.sender || "(no name)"));
    li.append(el("div", "text", m.text));
    const meta = [when(m.time)];
    if (!m.own && hops(m.hops)) meta.push(hops(m.hops));
    if (m.snr !== null && m.snr !== undefined) meta.push(`SNR ${m.snr}`);
    const line = el("div", "meta", meta.join(" · "));
    if (m.status) {
      line.append(" · ");
      line.append(el("span", BAD.has(m.status) ? "bad" : "", STATUS[m.status] || m.status));
    }
    li.append(line);
    box.append(li);
  }
  seen[convo.id] = newest(convo);
  if (atBottom || box.dataset.for !== picked) box.scrollTop = box.scrollHeight;
  box.dataset.for = picked;
}

// The message box: for a channel, or a contact that's a companion radio.
function drawCompose(convo, c) {
  const isChannel = Boolean(convo && picked.startsWith("ch"));
  const direct = Boolean(convo && picked.startsWith("dm"));
  const can = isChannel || (direct && c && c.can_message);
  $("compose").hidden = !can;
  const note = $("no-compose");
  note.hidden = can || !convo;
  if (!can && convo) {
    note.textContent = c ? `A ${KINDS[c.type] || c.type || "node"} can't be messaged from here.`
      : "This contact isn't on the radio any more, so it can't be messaged.";
  }
  if (!can) return;
  const limit = isChannel ? data.limits.channel : data.limits.direct;
  const input = $("text");
  input.maxLength = limit;
  input.placeholder = isChannel ? `Message ${convo.name} as ${data.node}` : `Message ${convo.name}`;
  $("counter").textContent = `${input.value.length}/${limit}`;
}

function pick(id) {
  if (id !== picked) {
    $("text").value = "";
    $("send-error").hidden = true;
  }
  picked = id;
  try { sessionStorage.setItem("picked", id); } catch (e) { /* private window */ }
  $("messages").dataset.for = "";
  document.querySelector(".layout").classList.add("open");
  drawList();
  drawChat();
}

function signedOut() {
  $("status").textContent = "Signed out: the bot restarted. Run mesh-contingency-console again.";
  $("status").className = "status bad";
  $("compose").hidden = true;
}

async function load() {
  const res = await fetch("/api/conversations", { cache: "no-store" });
  if (res.status === 403) {
    signedOut();
    return false;
  }
  if (!res.ok) throw new Error(res.statusText);
  data = await res.json();
  $("node").textContent = data.node;
  $("status").replaceChildren(el("span", "updated", "Updated "), new Date().toLocaleTimeString());
  $("status").className = "status";
  if (firstLoad) {
    [...data.channels, ...data.direct].forEach((c) => { seen[c.id] = newest(c); });
    try { picked = sessionStorage.getItem("picked"); } catch (e) { picked = null; }
    if (!find(picked)) picked = data.channels.length ? data.channels[0].id : null;
    let saved = null;
    try { saved = sessionStorage.getItem("tab"); } catch (e) { /* private window */ }
    tab = saved === "channels" || saved === "contacts" ? saved : (picked && picked.startsWith("dm") ? "contacts"
      : "channels");
    firstLoad = false;
  }
  drawList();
  drawChat();
  drawActions();
  return true;
}

// The admin buttons, and the latest command's reply.
const LABELS = { advert: "advert", status: "status", testalert: "test alert", wx: "weather" };
const RUN_STATUS = { running: "running…", done: "", failed: "failed" };

function drawActions() {
  const actions = data.actions || { available: [], runs: [] };
  $("admin").hidden = !actions.available.length;
  for (const b of document.querySelectorAll(".action")) {
    b.hidden = !actions.available.includes(b.dataset.command);
    if (b.hidden && b.id === "wx-open") showWx(false);
    b.classList.toggle("running", actions.runs.some((r) => r.command === b.dataset.command && r.status === "running"));
  }
  const run = actions.runs[0];
  if (actionError) {
    showResult(actionError.title, [actionError.text], true);
  } else if (run && run.id > closedRun) {
    shownRun = run.id;
    const state = RUN_STATUS[run.status];
    const what = run.text ? `${LABELS[run.command] || run.command} for ${run.text}` : LABELS[run.command] || run.command;
    showResult(`${what} · ${when(run.time)}${state ? ` · ${state}` : ""}`,
      run.status === "running" ? [] : run.messages, run.status === "failed");
  } else {
    $("result").hidden = true;
  }
  if (actions.runs.some((r) => r.status === "running") && !runningTimer) {
    runningTimer = setTimeout(async () => {
      runningTimer = null;
      try { await load(); } catch (e) { /* the regular refresh says so */ }
    }, RUNNING_MS);
  }
}

function showResult(title, lines, bad) {
  $("result-title").textContent = title;
  $("result-lines").replaceChildren(...lines.map((line) => el("li", null, line)));
  $("result").classList.toggle("bad", bad);
  $("result").hidden = false;
}

// The weather form: wx for a place typed into it.
function showWx(open) {
  $("wx-form").hidden = !open;
  $("wx-open").setAttribute("aria-expanded", String(open));
  if (open) $("wx-place").focus();
}

async function runCommand(button, text = "") {
  const command = button.dataset.command;
  if (button.dataset.confirm && !button.classList.contains("confirming")) {
    button.classList.add("confirming");
    button.dataset.label = button.textContent;
    button.textContent = button.dataset.confirm;
    setTimeout(() => {
      if (!button.classList.contains("confirming")) return;
      button.classList.remove("confirming");
      button.textContent = button.dataset.label;
    }, CONFIRM_MS);
    return;
  }
  if (button.classList.contains("confirming")) {
    button.classList.remove("confirming");
    button.textContent = button.dataset.label;
  }
  button.disabled = true;
  actionError = null;
  try {
    const res = await fetch("/api/command", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command, text }),
    });
    if (res.status === 403) {
      signedOut();
      return;
    }
    const answer = await res.json().catch(() => ({}));
    if (!res.ok) actionError = { title: LABELS[command] || command, text: answer.error || "Couldn't run it." };
    await load();
    return res.ok;
  } catch (e) {
    actionError = { title: LABELS[command] || command, text: "Can't reach the bot. Is it running?" };
    showResult(actionError.title, [actionError.text], true);
  } finally {
    button.disabled = false;
  }
}

async function refresh() {
  try {
    if (!(await load())) return; // signed out: stop asking
  } catch (e) {
    $("status").textContent = "Can't reach the bot. Is it running?";
    $("status").className = "status bad";
  }
  setTimeout(refresh, REFRESH_MS);
}

async function send(event) {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || sending) return;
  const error = $("send-error");
  sending = true;
  $("send").disabled = true;
  try {
    const res = await fetch("/api/send", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ to: picked, text }),
    });
    if (res.status === 403) {
      signedOut();
      return;
    }
    const answer = await res.json().catch(() => ({}));
    if (!res.ok) {
      error.textContent = answer.error || "Couldn't send it.";
      error.hidden = false;
      return;
    }
    error.hidden = true;
    $("text").value = "";
    $("messages").dataset.for = ""; // scroll to the new message
    await load();
  } catch (e) {
    error.textContent = "Can't reach the bot. Is it running?";
    error.hidden = false;
  } finally {
    sending = false;
    $("send").disabled = false;
    $("text").focus();
  }
}

async function star() {
  const c = contact(picked);
  if (!c || starring) return;
  starring = true;
  $("star").disabled = true;
  const error = $("send-error");
  try {
    const res = await fetch("/api/favorite", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ to: c.id, favorite: !c.favorite }),
    });
    if (res.status === 403) {
      signedOut();
      return;
    }
    const answer = await res.json().catch(() => ({}));
    if (!res.ok) {
      error.textContent = answer.error || "Couldn't change the favorite.";
      error.hidden = false;
      return;
    }
    await load();
  } catch (e) {
    error.textContent = "Can't reach the bot. Is it running?";
    error.hidden = false;
  } finally {
    starring = false;
    $("star").disabled = false;
  }
}

// The contact list's filter and order are kept in this browser.
function remember(id) {
  const box = $(id);
  try {
    const saved = localStorage.getItem(`contacts-${id}`);
    if (saved && [...box.options].some((o) => o.value === saved)) box.value = saved;
  } catch (e) { /* private window */ }
  box.addEventListener("change", () => {
    try { localStorage.setItem(`contacts-${id}`, box.value); } catch (e) { /* private window */ }
    if (data) drawContacts();
  });
}

for (const name of ["channels", "contacts"]) {
  $(`tab-${name}`).addEventListener("click", () => showTab(name));
}
// Left and right arrows move between the tabs, as a tab list should.
$("tab-channels").parentElement.addEventListener("keydown", (e) => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  showTab(tab === "channels" ? "contacts" : "channels");
  $(`tab-${tab}`).focus();
});
remember("kind");
remember("sort");
$("star").addEventListener("click", star);
for (const b of document.querySelectorAll(".action[data-command]:not(#wx-open)")) {
  b.addEventListener("click", () => runCommand(b));
}
$("wx-open").addEventListener("click", () => showWx($("wx-form").hidden));
$("wx-cancel").addEventListener("click", () => showWx(false));
$("wx-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const place = $("wx-place").value.trim();
  if (!place) {
    $("wx-place").focus();
    return;
  }
  $("wx-get").disabled = true;
  try {
    if (await runCommand($("wx-open"), place)) $("wx-place").select();
  } finally {
    $("wx-get").disabled = false;
  }
});
$("wx-form").addEventListener("keydown", (e) => { if (e.key === "Escape") showWx(false); });
$("result-close").addEventListener("click", () => {
  closedRun = shownRun;
  actionError = null;
  $("result").hidden = true;
});
$("compose").addEventListener("submit", send);
$("text").addEventListener("input", () => {
  const limit = $("text").maxLength;
  $("counter").textContent = `${$("text").value.length}/${limit}`;
});
$("search").addEventListener("input", () => { if (data) drawContacts(); });
$("back").addEventListener("click", () => document.querySelector(".layout").classList.remove("open"));
refresh();
