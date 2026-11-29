import { api, el, when } from "/shared/api.js";
import { describe } from "/shared/events.js";
import { getMode } from "/shared/mode.js";
import { guideCard } from "/shared/guides.js";

const AGENTS = [
  { id: "paper_finder", icon: "📚", name: "Paper finder", job: "Finds papers that fit your topic", wide: true },
  { id: "orchestrator", icon: "🧭", name: "Orchestrator", job: "Owns each case and picks the next step" },
  { id: "contact_finder", icon: "🔎", name: "Contact finder", job: "Finds who to ask, with evidence" },
  { id: "correspondence", icon: "✉️", name: "Correspondence", job: "Writes emails and reads replies" },
  { id: "data_checker", icon: "🧪", name: "Data checker", job: "Checks files against the paper" },
];

const log = document.getElementById("log");
const statusLine = document.getElementById("status");
const lamps = Object.fromEntries(AGENTS.map((a) => [a.id, { node: null, count: 0, timer: null }]));
let reviewId = null;
let lastId = 0;
let filter = "all";
let timer = null;

function buildLamps() {
  document.getElementById("lamps").replaceChildren(...AGENTS.map((a) => {
    const count = el("span", { class: "count" }, "0");
    const node = el("div", { class: a.wide ? "lamp wide" : "lamp" }, count, el("span", { class: "icon", "aria-hidden": "true" }, a.icon), el("h3", {}, a.name), el("p", {}, a.job));
    lamps[a.id].node = node;
    lamps[a.id].countNode = count;
    return node;
  }));
}

function buildFilters() {
  const options = [["all", "All"], ...AGENTS.map((a) => [a.id, a.name]), ["researcher", "You"]];
  const nav = document.getElementById("filters");
  nav.replaceChildren(...options.map(([id, name]) => el("button", {
    type: "button", "aria-pressed": String(id === filter),
    onclick: () => {
      filter = id;
      for (const b of nav.children) b.setAttribute("aria-pressed", b.textContent === name);
      for (const line of log.children) line.hidden = filter !== "all" && line.dataset.agent !== filter;
    },
  }, name)));
}

function light(agent) {
  const lamp = lamps[agent];
  if (!lamp) return;
  lamp.count += 1;
  lamp.countNode.textContent = lamp.count;
  lamp.node.classList.add("on");
  clearTimeout(lamp.timer);
  lamp.timer = setTimeout(() => lamp.node.classList.remove("on"), 6000);
}

function addLine(event, fresh) {
  const d = describe(event);
  const line = el("div", { class: `line${fresh ? " fresh" : ""}`, "data-agent": event.agent },
    el("time", { datetime: event.created_at }, when(event.created_at, true)),
    el("div", {}, `${d.icon} `, el("span", { class: "who" }, d.who), d.text,
      event.case_id ? el("span", { class: "case" }, `case ${event.case_id}`) : null,
      d.why ? el("span", { class: "why" }, d.why) : null));
  line.hidden = filter !== "all" && event.agent !== filter;
  log.prepend(line);
  if (fresh) setTimeout(() => line.classList.remove("fresh"), 8000);
}

function controls(data) {
  const next = data.next || { kind: "done", what: "Nothing more happens on its own" };
  const canMove = !data.busy && (next.kind === "later" || next.kind === "due");
  const text = next.kind === "later" ? `Next: ${next.what}, ${when(next.at, true)}` : next.kind === "due" ? `Now: ${next.what}` : next.what;
  const button = el("button", { class: "quiet", type: "button", disabled: !canMove, onclick: async (e) => {
    e.target.disabled = true;
    try { await api(`/api/reviews/${reviewId}/advance`, { method: "POST", body: { to_next: true } }); } catch (error) { statusLine.textContent = error.message; }
    poll();
  } }, next.kind === "due" ? "Run it now" : "Go to next step");
  document.getElementById("controls").replaceChildren(el("div", { class: "sandbox-bar" },
    el("span", {}, `Sandbox clock: ${when(data.clock, true)}`), el("span", { class: "next" }, text), button));
}

let polling = false;

async function poll() {
  clearTimeout(timer);
  if (polling) return;
  polling = true;
  try {
    const data = await api(`/api/reviews/${reviewId}/events?after_id=${lastId}`);
    const first = lastId === 0;
    for (const event of data.events) {
      addLine(event, !first);
      if (!first) light(event.agent);
      else if (lamps[event.agent]) { lamps[event.agent].count += 1; lamps[event.agent].countNode.textContent = lamps[event.agent].count; }
      lastId = event.id;
    }
    statusLine.textContent = data.busy ? "Agents are working…" : "Idle, waiting for the next step";
    statusLine.className = `status${data.busy ? " busy" : ""}`;
    if (getMode() === "sandbox") controls(data);
    timer = setTimeout(poll, data.busy ? 2500 : 8000);
  } catch (error) {
    statusLine.textContent = error.message;
    timer = setTimeout(poll, 10000);
  } finally {
    polling = false;
  }
}

async function start() {
  if (getMode() === "sandbox") {
    document.body.classList.add("in-sandbox");
    document.getElementById("mode").hidden = false;
  }
  // Built once. A retry only asks the server again.
  if (!document.querySelector(".lamp")) {
    buildLamps();
    buildFilters();
    document.getElementById("guide").replaceChildren(guideCard("agents"));
  }
  try {
    const reviews = await api("/api/reviews");
    if (!reviews.length) {
      // Connected but nothing to show yet. Look again every 15 seconds so a new review appears by itself.
      statusLine.textContent = "Connected, no review yet";
      log.replaceChildren(el("p", { class: "empty" }, "No review yet. Start one on ", el("a", { href: "https://rh.faahtech.pk" }, "rh.faahtech.pk")));
      timer = setTimeout(start, 15000);
      return;
    }
    const wanted = Number(new URLSearchParams(location.search).get("review"));
    const review = reviews.find((r) => r.id === wanted) || reviews[0];
    reviewId = review.id;
    log.replaceChildren();
    document.getElementById("review").textContent = `${review.title}, every decision with its reason and evidence`;
    poll();
  } catch (error) {
    if (error.status === 401) {
      statusLine.textContent = "Not logged in";
      log.replaceChildren(el("p", { class: "empty" }, "Log in on ", el("a", { href: "https://rh.faahtech.pk" }, "rh.faahtech.pk"), " first, then reload this page."));
    } else {
      statusLine.textContent = "Cannot reach the server, trying again";
      timer = setTimeout(start, 15000);
    }
  }
}

start();
