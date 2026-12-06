import { api, el, when } from "/shared/api.js";
import { SITE } from "/shared/config.js";
import { getMode } from "/shared/mode.js";
import { guideCard } from "/shared/guides.js";

const AGENTS = [
  { id: "paper_finder", icon: "📚", name: "Paper finder", job: "Finds papers that fit your topic", wide: true },
  { id: "orchestrator", icon: "🧭", name: "Orchestrator", job: "Owns each paper and picks the next step" },
  { id: "contact_finder", icon: "🔎", name: "Contact finder", job: "Finds who to ask, with evidence" },
  { id: "correspondence", icon: "✉️", name: "Correspondence", job: "Writes emails and reads replies" },
  { id: "data_checker", icon: "🧪", name: "Data checker", job: "Checks files against the paper" },
];
const NAMES = Object.fromEntries(AGENTS.map((a) => [a.id, a.name]));
const ICONS = Object.fromEntries(AGENTS.map((a) => [a.id, a.icon]));
const TOOLS = new Set(["read_case", "read_paper", "set_next_step", "set_data_route", "find_author_papers", "read_other_paper",
  "web_search", "read_web_page", "record_contact", "journal_details", "record_journal_policy", "send_email", "label_reply",
  "inspect_file", "report_data_check", "read_review", "search_papers", "add_paper", "finish_search",
  "contact_finder", "correspondence", "data_checker"]);
let toolPattern = null;

document.querySelector(".logo")?.setAttribute("href", SITE);
const log = document.getElementById("log");
const statusLine = document.getElementById("status");
const lamps = Object.fromEntries(AGENTS.map((a) => [a.id, { node: null, count: 0, timer: null }]));
const cards = new Map();
const order = [];
const PAGE = 20;
let page = 0;
let pager = null;
let reviewId = null;
let lastStep = 0;
let filter = "all";
let timer = null;
let stepMode = false;
let at = 0;
const steppers = [];

function learnTool(name) {
  if (name && !TOOLS.has(name)) {
    TOOLS.add(name);
    toolPattern = null;
  }
}

function mark(text) {
  const source = String(text ?? "");
  toolPattern ||= new RegExp(`\\b(${[...TOOLS].sort((a, b) => b.length - a.length).join("|")})\\b`, "g");
  const parts = [];
  let last = 0;
  for (const match of source.matchAll(toolPattern)) {
    if (match.index > last) parts.push(source.slice(last, match.index));
    parts.push(el("span", { class: "tool" }, match[0]));
    last = match.index + match[0].length;
  }
  if (last < source.length) parts.push(source.slice(last));
  return parts;
}

function io(direction, text, tool) {
  return el("span", { class: `io ${direction}` }, text, tool ? [" ", el("span", { class: "tool" }, tool)] : null);
}

function buildLamps() {
  document.getElementById("lamps").replaceChildren(...AGENTS.map((a) => {
    const count = el("span", { class: "count", title: "Steps taken" }, "0");
    const node = el("div", { class: "lamp", title: a.job }, el("span", { class: "icon", "aria-hidden": "true" }, a.icon), el("h3", {}, a.name), count, el("p", { class: "sr-only" }, a.job));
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
      page = 0;
      at = 0;
      for (const b of nav.children) b.setAttribute("aria-pressed", String(b.textContent === name));
      applyFilter();
    },
  }, name)));
  const raw = el("button", {
    type: "button", class: "json-toggle", "aria-pressed": "false",
    onclick: () => raw.setAttribute("aria-pressed", String(document.body.classList.toggle("json-view"))),
  }, "JSON");
  const stepper = el("button", {
    type: "button", class: "json-toggle", "aria-pressed": "false",
    onclick: () => {
      stepMode = !stepMode;
      at = 0;
      stepper.setAttribute("aria-pressed", String(stepMode));
      document.body.classList.toggle("step-view", stepMode);
      render();
    },
  }, "Step by step");
  nav.after(el("div", { class: "view-toggles" }, stepper, raw));
}

function move(to) {
  at = to;
  render();
  document.getElementById("filters").scrollIntoView({ block: "start" });
}

function drawSteppers(total) {
  for (const nav of steppers) {
    nav.hidden = !stepMode || total === 0;
    nav.replaceChildren(
      el("button", { class: "quiet small", type: "button", disabled: at === 0, onclick: () => move(at - 1) }, "‹ Back"),
      el("span", { class: "faint" }, `Call ${Math.min(at + 1, total)} of ${total}`),
      el("button", { class: "quiet small", type: "button", disabled: at >= total - 1, onclick: () => move(at + 1) }, "Next ›"),
      el("button", { class: "quiet small", type: "button", disabled: at >= total - 1, onclick: () => move(total - 1) }, "Latest"));
  }
}

document.addEventListener("keydown", (event) => {
  if (!stepMode || event.target.closest("input, textarea, select")) return;
  const total = order.filter((c) => c.match !== false).length;
  if (event.key === "ArrowRight" && at < total - 1) move(at + 1);
  if (event.key === "ArrowLeft" && at > 0) move(at - 1);
});

function applyFilter() {
  for (const card of cards.values()) {
    let any = filter === "all";
    for (const row of card.steps.children) {
      const mine = filter === "all" || row.dataset.agent === filter;
      row.hidden = !mine;
      any ||= mine;
    }
    card.match = any;
  }
  render();
}

function render() {
  const visible = order.filter((c) => c.match !== false);
  drawSteppers(visible.length);
  let shown;
  if (stepMode) {
    at = Math.max(0, Math.min(at, visible.length - 1));
    shown = visible.slice(at, at + 1).map((c) => c.node);
    shown.forEach((node) => node.querySelectorAll("details").forEach((d) => { d.open = true; }));
    pager.hidden = true;
  }
  const pages = Math.max(1, Math.ceil(visible.length / PAGE));
  page = Math.min(page, pages - 1);
  shown ||= visible.slice(page * PAGE, (page + 1) * PAGE).map((c) => c.node);
  const now = [...log.children];
  if (shown.length !== now.length || shown.some((n, i) => n !== now[i])) log.replaceChildren(...shown);
  if (stepMode) return;
  const go = (to) => () => {
    page = to;
    render();
    document.getElementById("filters").scrollIntoView({ block: "start" });
  };
  pager.hidden = pages < 2;
  pager.replaceChildren(
    el("button", { class: "quiet small", type: "button", "aria-label": "Earlier", title: "Earlier", disabled: page === 0, onclick: go(page - 1) }, "‹"),
    el("span", { class: "faint" }, `Page ${page + 1} of ${pages}`),
    el("button", { class: "quiet small", type: "button", "aria-label": "Later", title: "Later", disabled: page === pages - 1, onclick: go(page + 1) }, "›"));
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

function args(value) {
  if (!value || typeof value !== "object") return el("pre", { class: "args" }, mark(value));
  return el("dl", { class: "args" }, Object.entries(value).map(([k, v]) => [
    el("dt", {}, k.replaceAll("_", " ")),
    el("dd", {}, mark(typeof v === "string" ? v : JSON.stringify(v))),
  ]));
}

const STEP_WORDS = { request: "request", reminder: "reminder", coauthor: "co-author", editor: "journal editor", closed: "closed" };
const STATE_WORDS = { working: "working", waiting_reply: "waiting for a reply", waiting_researcher: "waiting for you", data_received: "data received", closed: "closed" };
const SPECIALISTS = new Set(["contact_finder", "correspondence", "data_checker"]);

function stepRow(step) {
  const who = el("span", { class: `who a-${step.agent}` }, `${ICONS[step.agent] || "•"} ${NAMES[step.agent] || step.agent}`);
  const value = parse(step.content);
  if (step.kind === "tool_call" || step.kind === "tool_result") learnTool(step.name);
  let body;
  let label = null;
  if (step.kind === "thinking") {
    body = [el("span", { class: "kind" }, "Thinks"), el("p", { class: "thinking" }, mark(value))];
  } else if (step.kind === "says") {
    label = io("out", "Agent output");
    body = [el("span", { class: "kind" }, "Says"), el("p", {}, mark(value))];
  } else if (step.kind === "tool_call" && step.name === "set_next_step") {
    label = io("out", "Agent output");
    body = [el("span", { class: "kind decision" }, "Decides"),
      el("p", { class: "decision-text" }, value.decision || ""),
      el("p", { class: "faint" }, mark(value.reason || "")),
      el("p", { class: "faint" }, `Step: ${STEP_WORDS[value.step] || value.step}. Now: ${STATE_WORDS[value.state] || value.state}.${
        value.wake_in_hours > 0 && !["closed", "data_received", "waiting_researcher"].includes(value.state) ? ` Looks again in ${Math.round(value.wake_in_hours / 24) || 1} ${Math.round(value.wake_in_hours / 24) === 1 ? "day" : "days"}.` : ""}`)];
  } else if (step.kind === "tool_call" && SPECIALISTS.has(step.name)) {
    label = io("in", "Input to", step.name);
    body = [el("span", { class: "kind" }, `Asks the ${NAMES[step.name].toLowerCase()}`), el("p", {}, mark(value.request || JSON.stringify(value)))];
  } else if (step.kind === "tool_call") {
    label = io("in", "Input to", step.name);
    body = [el("span", { class: "kind" }, "Calls tool "), el("span", { class: "tool" }, step.name), args(value)];
  } else {
    const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
    const failed = value && typeof value === "object" && (value.error || value.problems);
    label = io("out", "Output from", step.name);
    body = [el("details", { class: failed ? "result failed" : "result" },
      el("summary", {}, failed ? "Refused" : "Show what the tool returned"),
      el("pre", {}, mark(text)))];
  }
  const raw = el("pre", { class: "raw-json" }, mark(JSON.stringify({ agent: step.agent, kind: step.kind, name: step.name, content: value }, null, 2)));
  return el("li", { class: `step k-${step.kind}`, "data-agent": step.agent }, who, el("div", {}, label, el("div", { class: "readable" }, body), raw));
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
    el("details", { class: "input" }, el("summary", {}, io("in", "Input"), " what the agent was given"), el("pre", {}, mark(run.input))),
    el("p", { class: "steps-head" }, "What it did, in order"),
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
        order.push(card);
      }
      for (const step of run.steps) {
        card.steps.append(stepRow(step));
        light(step.agent, !first);
        lastStep = Math.max(lastStep, step.id);
      }
      updateTime(card, run);
    }
    if (!cards.size) log.replaceChildren(el("p", { class: "empty" }, "No agent has run yet for this review. Runs appear here as soon as the agents start."));
    else applyFilter();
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
  if (!document.querySelector(".lamp")) {
    buildLamps();
    buildFilters();
    pager = el("nav", { class: "pager", "aria-label": "Run pages", hidden: true });
    log.after(pager);
    steppers.push(el("nav", { class: "pager stepper", "aria-label": "Calls", hidden: true }), el("nav", { class: "pager stepper", "aria-label": "Calls", hidden: true }));
    log.before(steppers[0]);
    pager.after(steppers[1]);
    document.getElementById("guide").replaceChildren(guideCard("agents"));
  }
  try {
    const reviews = await api("/api/reviews");
    if (!reviews.length) {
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
