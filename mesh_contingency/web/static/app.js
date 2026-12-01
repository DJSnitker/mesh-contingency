"use strict";
// Reads /api/conversations every few seconds and shows it. Everything from
// the mesh goes in as text (textContent), never as HTML.
const REFRESH_MS = 3000;
const $ = (id) => document.getElementById(id);
let data = null;
let picked = null;
const seen = {}; // conversation id -> time of the newest message seen
let firstLoad = true;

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

function conversations() {
  return data ? [...data.channels, ...data.direct] : [];
}

function newest(convo) {
  const m = convo.messages;
  return m.length ? m[m.length - 1].time : 0;
}

function unread(convo) {
  const since = seen[convo.id] || 0;
  return convo.messages.filter((m) => !m.own && m.time > since).length;
}

function item(convo) {
  const button = el("button");
  button.type = "button";
  if (convo.id === picked) button.className = "picked";
  const label = el("span", "name");
  label.append(el("span", "", convo.name));
  const last = convo.messages[convo.messages.length - 1];
  label.append(el("span", "last", last ? `${last.sender ? last.sender + ": " : ""}${last.text}` : "no messages yet"));
  button.append(label);
  const count = unread(convo);
  if (count && convo.id !== picked) button.append(el("span", "badge", String(count)));
  button.addEventListener("click", () => pick(convo.id));
  return button;
}

function drawList() {
  const list = $("list");
  list.replaceChildren();
  list.append(el("h2", "", "Channels"));
  if (!data.channels.length) list.append(el("p", "none", "No channels on the radio."));
  data.channels.forEach((c) => list.append(item(c)));
  list.append(el("h2", "", "Direct messages"));
  if (!data.direct.length) list.append(el("p", "none", "None since the bot started."));
  data.direct.forEach((c) => list.append(item(c)));
}

function drawChat() {
  const convo = conversations().find((c) => c.id === picked);
  const box = $("messages");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.replaceChildren();
  $("chat-title").textContent = convo ? convo.name : "Pick a conversation";
  $("empty").hidden = Boolean(convo && convo.messages.length);
  if (!convo) return;
  for (const m of convo.messages) {
    const li = el("li", m.own ? "msg own" : "msg");
    li.append(el("div", "who", m.sender || "(no name)"));
    li.append(el("div", "text", m.text));
    const meta = [when(m.time)];
    if (m.hops !== null && m.hops !== undefined) meta.push(m.hops === 0 ? "direct" : `${m.hops} hop${m.hops === 1 ? "" : "s"}`);
    if (m.snr !== null && m.snr !== undefined) meta.push(`SNR ${m.snr}`);
    li.append(el("div", "meta", meta.join(" · ")));
    box.append(li);
  }
  seen[convo.id] = newest(convo);
  if (atBottom || box.dataset.for !== picked) box.scrollTop = box.scrollHeight;
  box.dataset.for = picked;
}

function pick(id) {
  picked = id;
  try { sessionStorage.setItem("picked", id); } catch (e) { /* private window */ }
  $("messages").dataset.for = "";
  document.querySelector(".layout").classList.add("open");
  drawList();
  drawChat();
}

async function refresh() {
  try {
    const res = await fetch("/api/conversations", { cache: "no-store" });
    if (res.status === 403) {
      $("status").textContent = "Signed out: the bot restarted. Run mesh-contingency-console again.";
      $("status").className = "status bad";
      return;
    }
    if (!res.ok) throw new Error(res.statusText);
    data = await res.json();
    $("node").textContent = data.node;
    $("status").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    $("status").className = "status";
    if (firstLoad) {
      conversations().forEach((c) => { seen[c.id] = newest(c); });
      try { picked = sessionStorage.getItem("picked"); } catch (e) { picked = null; }
      if (!conversations().some((c) => c.id === picked)) picked = data.channels.length ? data.channels[0].id : null;
      firstLoad = false;
    }
    drawList();
    drawChat();
  } catch (e) {
    $("status").textContent = "Can't reach the bot. Is it running?";
    $("status").className = "status bad";
  }
  setTimeout(refresh, REFRESH_MS);
}

$("back").addEventListener("click", () => document.querySelector(".layout").classList.remove("open"));
refresh();
