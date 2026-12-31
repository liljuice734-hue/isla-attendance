import { clockTime, el } from "/dom.js";

const $ = (id) => document.getElementById(id), main = $("main");
let me, zone, tab = "Day", day, turn = 0;
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const hours = (m) => `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`, time = (at) => clockTime(at, zone);
const full = (d) => new Date(`${d}T12:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const dayOf = (at) => new Date(at * 1000).toLocaleDateString("en-CA", { timeZone: zone });
const move = (d, n) => new Date(Date.parse(`${d}T12:00Z`) + n * 864e5).toISOString().slice(0, 10);
const say = (text, bad) => { $("msg").textContent = text; $("msg").className = bad ? "bad" : ""; };

async function api(path, method = "GET", body) {
  let r;
  try { r = await fetch(`/api/${path}`, { method, headers: body && { "Content-Type": "application/json" }, body: body && JSON.stringify(body) }); }
  catch { throw new Error("No connection. Nothing was changed. Try again."); }
  const data = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== "sign-in") { signIn(); }
  if (!r.ok) throw new Error(data.detail ?? "Something went wrong. Try again.");
  return data;
}
// Runs one action at a time and says what went wrong in words.
const act = (work, good) => async (e) => {
  e?.preventDefault();
  const b = e?.submitter ?? e?.currentTarget;
  if (b?.disabled) return;
  if (b) b.disabled = true;
  try { await work(e); if (good) say(good); } catch (x) { say(x.message, true); }
  if (b) b.disabled = false;
};
const field = (label, input) => el("label", {}, label, input);
const input = (name, props = {}) => el("input", { name, required: true, ...props });
const values = (form) => Object.fromEntries(new FormData(form));

function signIn() {
  me = null; $("nav").hidden = $("out").hidden = true;
  main.replaceChildren(el("form.card.sign", { onsubmit: act(async (e) => { await api("sign-in", "POST", values(e.target)); say(""); await start(); }) }, el("h1", {}, "Supervisor sign-in"),
    field("Name", input("name", { autocomplete: "username", maxLength: 80 })), field("Password", input("password", { type: "password", autocomplete: "current-password" })), el("button.main", {}, "Sign in"), el("a", { href: "/" }, "Back to the clock page")));
}
async function start() {
  me = await api("me"); zone = me.zone; day ??= me.today; $("nav").hidden = $("out").hidden = false; await show(tab);
}
async function show(name) {
  tab = name; const mine = ++turn;
  me.check = (await api("me")).check;
  const page = await { Day: dayPage, Week: weekPage, "To check": checkPage, People: peoplePage, Phones: phonesPage }[name]();
  if (mine !== turn || !me) return;
  $("nav").replaceChildren(...["Day", "Week", "To check", "People", "Phones"].map((t) => el("button", { type: "button", "aria-current": t === tab ? "page" : null, onclick: act(async () => { say(""); day = me.today; await show(t); }) }, t, t === "To check" && me.check ? el("i", {}, String(me.check)) : null)));
  main.replaceChildren(...page);
}
const mover = (step, label) => el("div.mover", {}, el("button", { type: "button", "aria-label": step === 1 ? "The day before" : "The week before", onclick: act(() => { day = move(day, -step); return show(tab); }) }, "‹"), el("h1", {}, label),
  el("button", { type: "button", "aria-label": step === 1 ? "The next day" : "The next week", onclick: act(() => { day = move(day, step); return show(tab); }) }, "›"), el("button", { type: "button", onclick: act(() => { day = me.today; return show(tab); }) }, step === 1 ? "Today" : "This week"));

const STATES = { working: "Working", done: "Finished", check: "Time missing", absent: "Not here", due: "Not due yet", off: "Day off" };
async function dayPage() {
  const d = await api(`day?day=${day}`), count = (s) => d.people.filter((p) => p.state === s).length, late = d.people.filter((p) => p.late).length;
  const tile = (n, text, kind = "") => el(`div.tile${kind}`, {}, el("b", {}, String(n)), text);
  return [mover(1, full(day)), el("div.tiles", {}, day === me.today && tile(count("working") + d.night.length, "working now", ".good"), tile(count("done"), "finished"), tile(late, "came late", late ? ".warn" : ""), tile(count("absent"), "not here", count("absent") ? ".bad" : "")),
    d.night.length ? el("p.night", {}, `Still working from yesterday: ${d.night.map((n) => `${n.name} since ${time(n.since)}`).join(", ")}.`) : "",
    el("div.wide", {}, el("table.day", {}, el("thead", {}, el("tr", {}, ["Name", "Starts", "Times", "Hours", "State"].map((h) => el("th", { scope: "col" }, h)))), el("tbody", {}, d.people.map((p) => el("tr", {},
      el("th", { scope: "row" }, el("button.link", { type: "button", onclick: act(() => person(p, day)) }, p.name), el("small", {}, p.job)), el("td.starts", {}, p.due ? time(p.due) : "–"),
      el("td", {}, p.shifts.map((s) => el("div", {}, `${s.start ? time(s.start) : "missing"} to ${s.end ? time(s.end) + (dayOf(s.end) !== day ? " next day" : "") : s.state === "working" ? "now" : "missing"}`))), el("td", {}, p.minutes ? hours(p.minutes) : "–"),
      el("td", {}, el(`span.state.${p.state}`, {}, STATES[p.state]), p.late ? el("span.state.late", {}, `${p.late} min late`) : null)))))),
    el("p.hint", {}, "Choose a name to see or correct the times.")];
}

async function person(p, on) {
  const past = await api(`history?person=${p.id}&day=${on}`), box = el("dialog", { onclose: () => box.remove() });
  const again = async (text) => { box.close(); await show(tab); say(text); };
  const reason = () => { const r = box.querySelector("[name=reason]"); if (!r.reportValidity()) return null; return r.value; };
  const form = el("form", { onsubmit: act(async (e) => { await api("times", "POST", { person: p.id, ...values(e.target) }); await again("The time was added."); }) }, el("h3", {}, "Add a missing time"),
    el("div.row", {}, field("Type", el("select", { name: "kind" }, el("option", { value: "in" }, "Came in"), el("option", { value: "out" }, "Went out"))), field("Day", input("day", { type: "date", value: on, max: me.today })), field("Time", input("time", { type: "time" }))),
    field("Reason", input("reason", { minLength: 3, maxLength: 300, placeholder: "For example: forgot to clock out" })), el("button.main", {}, "Add this time"));
  const missing = p.shifts?.find((s) => s.state.startsWith("no_")); if (missing) form.elements.kind.value = missing.state === "no_in" ? "in" : "out";
  box.append(el("div.top", {}, el("h2", {}, p.name), el("button", { type: "button", onclick: () => box.close() }, "Close")), el("p", {}, full(on)), el("ul.history", {}, past.map((x) => el(`li.${x.state}`, {}, el("div", {}, el("b", {}, `${x.kind === "in" ? "In" : "Out"} ${time(x.at)}`), dayOf(x.at) !== on ? " next day" : "", x.state === "check" ? " waiting for a check" : x.state === "removed" ? " not counted" : "",
      el("small", {}, x.changed_by ? `${x.changed_by}, ${time(x.changed_at)} on ${full(dayOf(x.changed_at))}: ${x.reason}` : [x.phone && `From ${x.phone}`, x.late ? "sent later, without internet" : ""].filter(Boolean).join(", "))),
    x.state === "counted" && el("button", { type: "button", onclick: act(async () => { const why = reason(); if (why) { await api(`times/${x.id}`, "POST", { count: false, reason: why }); await again("The time no longer counts. It stays in the history."); } }) }, "Do not count"))), !past.length && el("li", {}, "No times on this day.")), form,
  el("p.hint", {}, "To stop counting a time, write the reason first. Nothing is ever deleted."));
  document.body.append(box); box.showModal();
}

async function weekPage() {
  const w = await api(`week?day=${day}`);
  return [mover(7, `Week of ${full(w.days[0])}`), el("div.wide", {}, el("table.week", {}, el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Name"), w.days.map((d, i) => el("th", { scope: "col" }, `${DAYS[i]} ${+d.slice(8)}`)), el("th", { scope: "col" }, "Total"))),
    el("tbody", {}, w.people.map((p) => el("tr", {}, el("th", { scope: "row" }, p.name), p.days.map((c) => el(c.check ? "td.check" : "td", {}, c.minutes ? hours(c.minutes) : c.check ? "" : "–", c.check ? el("small", {}, "time missing") : null)), el("td", {}, el("b", {}, hours(p.minutes)), p.check ? el("small", {}, "not complete") : null)))))),
    el("p", {}, el("a.button", { href: `/api/week.csv?day=${day}` }, "Download for Excel")), el("p.hint", {}, "A shift with a missing time adds no hours until you correct it. A night shift counts on the day it began.")];
}

async function checkPage() {
  const all = await api("check");
  return [el("h1", {}, "To check"), all.length ? el("ul.list", {}, all.map((x) => {
    const when = `${full(dayOf(x.at))}, ${time(x.at)}`;
    if (x.type !== "waiting") return el("li", {}, el("div", {}, el("b", {}, x.name), x.type === "no_out" ? ` came in but did not clock out.` : ` clocked out but did not clock in.`, el("small", {}, when)), el("button.main", { type: "button", onclick: act(() => person({ id: x.person, name: x.name, shifts: [{ state: x.type }] }, dayOf(x.at))) }, "Add the time"));
    const why = el("input", { required: true, minLength: 3, maxLength: 300, "aria-label": `Reason for ${x.name}`, placeholder: "Your reason" });
    const send = (count) => act(async () => { if (!why.reportValidity()) return; await api(`times/${x.id}`, "POST", { count, reason: why.value }); await show(tab); say(count ? "The time counts now." : "The time does not count."); });
    return el("li", {}, el("div", {}, el("b", {}, x.name), ` clocked ${x.kind} without internet. ${x.why}.`, el("small", {}, when)), el("div.row", {}, why, el("button.main", { type: "button", onclick: send(true) }, "Count it"), el("button", { type: "button", onclick: send(false) }, "Do not count")));
  })) : el("p.empty", {}, "Nothing to check. All times are complete.")];
}

function pinBox(name, pin) {
  const box = el("dialog", { onclose: () => box.remove() }, el("h2", {}, `PIN for ${name}`), el("p.bigpin", {}, pin), el("p", {}, "Give it to this person only. It is shown once and cannot be looked up later."), el("button.main", { type: "button", onclick: () => box.close() }, "Done"));
  document.body.append(box); box.showModal();
}
const dayBoxes = (on) => el("fieldset", {}, el("legend", {}, "Working days"), DAYS.map((d, i) => el("label", {}, el("input", { type: "checkbox", name: "day", value: String(i + 1), checked: on.includes(String(i + 1)) }), d)));
const personValues = (f) => ({ name: f.name.value, job: f.job.value, starts: f.starts.value, days: [...f.querySelectorAll("[name=day]:checked")].map((x) => x.value).join("") });
async function peoplePage() {
  const all = await api("people");
  const boxes = (p) => [field("Name", input("name", { value: p.name, maxLength: 80 })), field("Job", input("job", { value: p.job, maxLength: 80, required: false })), field("Starts at", input("starts", { type: "time", value: p.starts })), dayBoxes(p.days)];
  return [el("h1", {}, "People"), el("form.card", { onsubmit: act(async (e) => { const v = personValues(e.target.elements.name.form), r = await api("people", "POST", v); await show(tab); say(`${v.name} was added.`); pinBox(v.name, r.pin); }) }, el("h2", {}, "Add a person"), el("div.row", {}, boxes({ name: "", job: "", starts: "08:00", days: "12345" })), el("button.main", {}, "Add")),
    el("ul.list", {}, all.map((p) => el(p.active ? "li" : "li.left", {}, el("details", {}, el("summary", {}, el("b", {}, p.name), ` ${p.job}`, p.active ? ` · starts ${p.starts} · ${[...p.days].map((d) => DAYS[d - 1]).join(", ")}` : " · no longer works here"),
      el("form", { onsubmit: act(async (e) => { await api(`people/${p.id}`, "PATCH", personValues(e.target)); await show(tab); }, "Saved.") }, el("div.row", {}, boxes(p)), el("div.row", {}, el("button.main", {}, "Save"),
        el("button", { type: "button", onclick: act(async () => pinBox(p.name, (await api(`people/${p.id}/pin`, "POST")).pin)) }, "Give a new PIN"),
        el("button", { type: "button", onclick: act(async () => { await api(`people/${p.id}`, "PATCH", { active: !p.active }); await show(tab); }, "Saved.") }, p.active ? "No longer works here" : "Works here again")))))))];
}

async function phonesPage() {
  const all = await api("phones");
  return [el("h1", {}, "Phones for clocking"), el("form.card", { onsubmit: act(async (e) => {
    const r = await api("phones", "POST", values(e.target)); localStorage.setItem("phone", r.token); await api("sign-out", "POST", {}); location.href = "/";
  }) }, el("h2", {}, "Use this phone"), el("p", {}, "Do this on the phone that stays at work. You are signed out afterwards, so staff cannot open these pages."), field("Name of this phone", input("name", { maxLength: 60, placeholder: "For example: Front door" })), el("button.main", {}, "Use this phone for clocking")),
  el("ul.list", {}, all.map((p) => el("li", {}, el("div", {}, el("b", {}, p.name), el("small", {}, p.seen ? `Last seen ${time(p.seen)}, ${full(dayOf(p.seen))}` : "Not used yet")), el("button", { type: "button", onclick: act(async () => { await api(`phones/${p.id}`, "DELETE"); await show(tab); }, "The phone was removed. It can no longer be used for clocking.") }, "Remove"))))];
}

$("out").onclick = act(async () => { await api("sign-out", "POST", {}); say(""); signIn(); });
start().catch(() => { if (!main.children.length) signIn(); say(""); });
