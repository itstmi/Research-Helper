import { api, el, when } from "/shared/api.js";
import { SITE } from "/shared/config.js";
import { getMode } from "/shared/mode.js";
import { guideCard } from "/shared/guides.js";

// The agent view shows how the agents work, run by run: what each one was given, what it thought, which tools it
// called with what, what came back and what it decided. The website shows the results; this page shows the work.

const AGENTS = [
  { id: "paper_finder", icon: "📚", name: "Paper finder", job: "Finds papers that fit your topic", wide: true },
  { id: "orchestrator", icon: "🧭", name: "Orchestrator", job: "Owns each paper and picks the next step" },
  { id: "contact_finder", icon: "🔎", name: "Contact finder", job: "Finds who to ask, with evidence" },
  { id: "correspondence", icon: "✉️", name: "Correspondence", job: "Writes emails and reads replies" },
  { id: "data_checker", icon: "🧪", name: "Data checker", job: "Checks files against the paper" },
];
const NAMES = Object.fromEntries(AGENTS.map((a) => [a.id, a.name]));
const ICONS = Object.fromEntries(AGENTS.map((a) => [a.id, a.icon]));

// The logo leads back to the main site; its address comes from config.js.
document.querySelector(".logo")?.setAttribute("href", SITE);
const log = document.getElementById("log");
const statusLine = document.getElementById("status");
const lamps = Object.fromEntries(AGENTS.map((a) => [a.id, { node: null, count: 0, timer: null }]));
const cards = new Map(); // run id -> { node, steps, timeNode }
let reviewId = null;
let lastStep = 0;
let filter = "all";
let timer = null;

function buildLamps() {
  document.getElementById("lamps").replaceChildren(...AGENTS.map((a) => {
    const count = el("span", { class: "count", title: "Steps taken" }, "0");
    const node = el("div", { class: a.wide ? "lamp wide" : "lamp" }, count, el("span", { class: "icon", "aria-hidden": "true" }, a.icon), el("h3", {}, a.name), el("p", {}, a.job));
    lamps[a.id].node = node;
    lamps[a.id].countNode = count;
    return node;
  }));
}

function buildFilters() {
  const options = [["all", "All agents"], ...AGENTS.map((a) => [a.id, a.name])];
  const nav = document.getElementById("filters");
  nav.replaceChildren(...options.map(([id, name]) => el("button", {
    type: "button", "aria-pressed": String(id === filter),
    onclick: () => {
      filter = id;
      for (const b of nav.children) b.setAttribute("aria-pressed", String(b.textContent === name));
      applyFilter();
    },
  }, name)));
}

// One agent at a time: its steps only, and only the runs it took part in.
function applyFilter() {
  for (const card of cards.values()) {
    let any = filter === "all";
    for (const row of card.steps.children) {
      const mine = filter === "all" || row.dataset.agent === filter;
      row.hidden = !mine;
      any ||= mine;
    }
    card.node.hidden = !any;
  }
}

function light(agent, fresh) {
  const lamp = lamps[agent];
  if (!lamp) return;
  lamp.count += 1;
  lamp.countNode.textContent = lamp.count;
  if (!fresh) return;
  lamp.node.classList.add("on");
  clearTimeout(lamp.timer);
  lamp.timer = setTimeout(() => lamp.node.classList.remove("on"), 6000);
}

function parse(content) {
  try { return JSON.parse(content); } catch { return content; }
}

// Tool arguments as short "name: value" lines; long text (an email body) keeps its line breaks.
function args(value) {
  if (!value || typeof value !== "object") return el("pre", { class: "args" }, String(value ?? ""));
  return el("dl", { class: "args" }, Object.entries(value).map(([k, v]) => [
    el("dt", {}, k.replaceAll("_", " ")),
    el("dd", {}, typeof v === "string" ? v : JSON.stringify(v)),
  ]));
}

const STEP_WORDS = { request: "request", reminder: "reminder", coauthor: "co-author", editor: "journal editor", closed: "closed" };
const STATE_WORDS = { working: "working", waiting_reply: "waiting for a reply", waiting_researcher: "waiting for you", data_received: "data received", closed: "closed" };
const SPECIALISTS = new Set(["contact_finder", "correspondence", "data_checker"]);

function stepRow(step) {
  const who = el("span", { class: `who a-${step.agent}` }, `${ICONS[step.agent] || "•"} ${NAMES[step.agent] || step.agent}`);
  const value = parse(step.content);
  let body;
  if (step.kind === "thinking") {
    body = [el("span", { class: "kind" }, "Thinks"), el("p", { class: "thinking" }, value)];
  } else if (step.kind === "says") {
    body = [el("span", { class: "kind" }, "Says"), el("p", {}, value)];
  } else if (step.kind === "tool_call" && step.name === "set_next_step") {
    body = [el("span", { class: "kind decision" }, "Decides"),
      el("p", { class: "decision-text" }, value.decision || ""),
      el("p", { class: "faint" }, value.reason || ""),
      el("p", { class: "faint" }, `Step: ${STEP_WORDS[value.step] || value.step}. Now: ${STATE_WORDS[value.state] || value.state}.${
        value.wake_in_hours > 0 && !["closed", "data_received", "waiting_researcher"].includes(value.state) ? ` Looks again in ${Math.round(value.wake_in_hours / 24) || 1} ${Math.round(value.wake_in_hours / 24) === 1 ? "day" : "days"}.` : ""}`)];
  } else if (step.kind === "tool_call" && SPECIALISTS.has(step.name)) {
    body = [el("span", { class: "kind" }, `Asks the ${NAMES[step.name].toLowerCase()}`), el("p", {}, value.request || JSON.stringify(value))];
  } else if (step.kind === "tool_call") {
    body = [el("span", { class: "kind" }, "Calls tool "), el("code", {}, step.name), args(value)];
  } else {
    const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    const failed = value && typeof value === "object" && (value.error || value.problems);
    body = [el("details", { class: failed ? "result failed" : "result" },
      el("summary", {}, failed ? `Result of ${step.name}: refused` : `Result of ${step.name}`),
      el("pre", {}, text))];
  }
  return el("li", { class: `step k-${step.kind}`, "data-agent": step.agent }, who, el("div", {}, body));
}

function runCard(run) {
  const timeNode = el("span", { class: "faint" });
  const steps = el("ol", { class: "steps-trace" });
  const what = run.case_id ? run.paper_title || run.paper_doi || "a paper" : "the review topic";
  const node = el("article", { class: "run" },
    el("header", {},
      el("h3", {}, `${ICONS[run.agent] || ""} ${NAMES[run.agent] || run.agent}`, el("span", { class: "on" }, ` on ${what}`)),
      el("time", { datetime: run.started_at }, when(run.started_at, true)), timeNode),
    el("p", { class: "why" }, el("strong", {}, "Why it started: "), run.reason),
    el("details", { class: "input" }, el("summary", {}, "Input it was given"), el("pre", {}, run.input)),
    steps,
    run.error ? el("p", { class: "error" }, `Stopped with an error: ${run.error}`) : null);
  const card = { node, steps, timeNode, run };
  cards.set(run.id, card);
  return card;
}

function updateTime(card, run) {
  card.timeNode.textContent = run.seconds == null ? "working…" : `took ${run.seconds} s, ${card.steps.children.length} steps`;
  card.node.classList.toggle("live", run.seconds == null);
}

async function poll() {
  clearTimeout(timer);
  try {
    const data = await api(`/api/reviews/${reviewId}/runs?after_step=${lastStep}`);
    const first = lastStep === 0 && cards.size === 0;
    for (const run of data.runs) {
      let card = cards.get(run.id);
      if (!card) {
        card = runCard(run);
        log.prepend(card.node);
      }
      for (const step of run.steps) {
        card.steps.append(stepRow(step));
        light(step.agent, !first);
        lastStep = Math.max(lastStep, step.id);
      }
      updateTime(card, run);
    }
    if (!cards.size) log.replaceChildren(el("p", { class: "empty" }, "No agent has run yet for this review. Runs appear here as soon as the agents start."));
    else log.querySelector(".empty")?.remove();
    applyFilter();
    statusLine.textContent = data.busy ? "Agents are working…" : "Idle, waiting for a reply or a date";
    statusLine.className = `status${data.busy ? " busy" : ""}`;
    timer = setTimeout(poll, data.busy ? 2500 : 8000);
  } catch (error) {
    statusLine.textContent = error.message;
    timer = setTimeout(poll, 10000);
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
      log.replaceChildren(el("p", { class: "empty" }, "No review yet. Start one on ", el("a", { href: SITE }, new URL(SITE).host)));
      timer = setTimeout(start, 15000);
      return;
    }
    const wanted = Number(new URLSearchParams(location.search).get("review"));
    const review = reviews.find((r) => r.id === wanted) || reviews[0];
    reviewId = review.id;
    log.replaceChildren();
    document.getElementById("review").textContent = `${review.title}: what each agent was given, what it thought, the tools it used and what it decided`;
    poll();
  } catch (error) {
    if (error.status === 401) {
      statusLine.textContent = "Not logged in";
      log.replaceChildren(el("p", { class: "empty" }, "Log in on ", el("a", { href: SITE }, new URL(SITE).host), " first, then reload this page."));
    } else {
      statusLine.textContent = "Cannot reach the server, trying again";
      timer = setTimeout(start, 15000);
    }
  }
}

start();
