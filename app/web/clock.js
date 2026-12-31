import { clockTime, el } from "/dom.js";

const $ = (id) => document.getElementById(id), main = $("main");
const load = (k, none) => JSON.parse(localStorage.getItem(k) ?? JSON.stringify(none)), save = (k, v) => localStorage.setItem(k, JSON.stringify(v));
const phone = localStorage.getItem("phone");
let board = load("board", null), person = null, pin = "", busy = false, sending = false, offline = false, removed = false, note = "", timer;
const now = () => Math.floor(Date.now() / 1000);

async function call(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", headers: { Authorization: `Phone ${phone}`, ...(body && { "Content-Type": "application/json" }) }, body: body && JSON.stringify(body), signal: AbortSignal.timeout(8000) });
  if (r.status === 401) { removed = true; throw new Error("removed"); }
  if (!r.ok) throw new Error(`server ${r.status}`);
  return r.json();
}
function keep(b) {
  // Clock-ins that are still waiting count on this phone's own list.
  for (const w of load("waiting", [])) { const p = b.people.find((x) => x.id === w.person); if (p) p.since = w.kind === "in" ? w.at : null; }
  board = b; save("board", b);
}
async function hide(id, text) {
  const bytes = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const key = await crypto.subtle.importKey("spki", bytes(board.key), { name: "RSA-OAEP", hash: "SHA-256" }, false, ["encrypt"]);
  return btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.encrypt({ name: "RSA-OAEP" }, key, new TextEncoder().encode(`${id}|${text}`)))));
}

async function clock() {
  if (busy) return;
  busy = true; draw();
  const p = person, id = crypto.randomUUID(), punch = { id, person: p.id, kind: p.since ? "out" : "in", at: now(), pin: await hide(id, pin), waited: false };
  let result, at = punch.at;
  try {
    const r = await call("/api/punches", { sent_at: now(), punches: [punch] });
    result = r.results[0].result; at = r.board.now; offline = false; keep(r.board);
  } catch {
    // No answer. Keep it on this phone; the same number makes sure that it counts once if it did arrive.
    save("waiting", [...load("waiting", []), { ...punch, waited: true }]);
    offline = !removed; result = "waiting"; keep(board);
  }
  busy = false; pin = "";
  if (result === "saved" || result === "waiting") { person = null; note = ""; done(p, punch.kind, at, result === "waiting"); }
  else if (result === "unknown") { person = null; }
  else note = result === "locked" ? "Too many wrong PINs. Wait 5 minutes, or ask your supervisor." : "That PIN is wrong. Try again.";
  draw();
}

async function sync() {
  if (sending || busy || !phone) return;
  sending = true;
  try {
    let waiting = load("waiting", []);
    while (waiting.length) {
      const part = waiting.slice(0, 20), r = await call("/api/punches", { sent_at: now(), punches: part }), sent = new Set(r.results.map((x) => x.id));
      waiting = load("waiting", []).filter((w) => !sent.has(w.id)); save("waiting", waiting); keep(r.board);
    }
    keep(await call("/api/board")); offline = false; removed = false;
  } catch (e) { offline = !removed; }
  sending = false;
  if (!busy) draw();
}

function done(p, kind, at, waits) {
  $("done").replaceChildren(el("div", {}, el("strong", {}, kind === "in" ? "Clocked in" : "Clocked out"), el("span", {}, p.name), el("b", {}, clockTime(at, board.zone)), waits && el("p", {}, "Saved on this phone. It will be sent when the internet is back.")));
  $("done").className = kind; $("done").hidden = false;
  clearTimeout(timer); timer = setTimeout(() => ($("done").hidden = true), waits ? 4500 : 2500);
}
$("done").onclick = () => ($("done").hidden = true);

function press(k) {
  if (busy) return;
  note = "";
  pin = k === "back" ? pin.slice(0, -1) : (pin + k).slice(0, 4);
  if (pin.length === 4) clock(); else draw();
}
addEventListener("keydown", (e) => {
  if (!person || e.ctrlKey || e.metaKey) return;
  if (/^\d$/.test(e.key)) press(e.key); else if (e.key === "Backspace") press("back"); else if (e.key === "Escape") { person = null; pin = ""; draw(); }
});

let drawn = "";
function draw() {
  const waiting = load("waiting", []).length;
  const text = removed ? "This phone was removed. Ask your supervisor to set it up again." : (offline ? "No internet. You can still clock in and out." : "") + (waiting ? ` ${waiting} waiting to be sent.` : "");
  $("net").hidden = !text.trim(); if ($("net").textContent !== text) $("net").textContent = text;
  const want = JSON.stringify([board?.people, person?.id, pin.length, busy, note, removed]);
  if (want === drawn) return;
  drawn = want;
  const focus = document.activeElement?.dataset?.key;
  if (!phone || !board) return main.replaceChildren(el("section.empty", {}, el("h1", {}, phone ? "Connect to the internet once" : "This phone is not set up"),
    el("p", {}, phone ? "The list of people has not been loaded yet." : "A supervisor signs in on this phone and chooses “Use this phone”."), !phone && el("a.button", { href: "/supervisor" }, "Supervisor sign-in")));
  if (person) {
    const out = Boolean(person.since);
    main.replaceChildren(el("section.pin", {}, el("h1", {}, person.name), el("p", {}, out ? `Working since ${clockTime(person.since, board.zone)}. Enter your PIN to clock out.` : "Enter your PIN to clock in."),
      el("div.dots", { role: "img", "aria-label": `${pin.length} of 4 numbers entered` }, [0, 1, 2, 3].map((i) => el(i < pin.length ? "i.on" : "i"))), el("p.error", { role: "alert" }, busy ? "Checking…" : note),
      el("div.keys", {}, [1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => key(n)), el("button.plain", { type: "button", "data-key": "cancel", onclick: () => { person = null; pin = ""; note = ""; draw(); } }, "Cancel"), key(0), el("button.plain", { type: "button", "data-key": "back", onclick: () => press("back") }, "Delete"))));
  } else main.replaceChildren(el("h1", {}, "Who are you?"), el("ul.people", {}, board.people.map((p) => el("li", {}, el(p.since ? "button.working" : "button", { type: "button", "data-key": `p${p.id}`, disabled: removed, onclick: () => { person = p; pin = ""; note = ""; draw(); } },
    el("b", {}, p.name), el("span", {}, p.since ? `Working since ${clockTime(p.since, board.zone)}` : "Not clocked in"))))), !board.people.length && el("p", {}, "The supervisor has not added anyone yet."));
  if (focus) main.querySelector(`[data-key="${focus}"]`)?.focus();
}
const key = (n) => el("button", { type: "button", "data-key": `k${n}`, onclick: () => press(String(n)) }, String(n));

function tick() {
  const d = new Date(), zone = board?.zone;
  $("time").textContent = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: zone });
  $("date").textContent = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: zone });
}
tick(); setInterval(tick, 5000); draw(); sync(); setInterval(sync, 20000);
addEventListener("online", sync); document.addEventListener("visibilitychange", () => document.hidden || sync());
navigator.storage?.persist?.();
navigator.serviceWorker?.register("/sw.js");
