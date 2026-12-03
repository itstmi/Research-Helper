import { api, el, fileUrl, when } from "/shared/api.js";
import { AGENT_SITE, TURNSTILE_SITEKEY } from "/shared/config.js";
import { describe, LABELS, RECENT_ACTIONS } from "/shared/events.js";
import { getMode, setMode } from "/shared/mode.js";
import { guideBody, guideCard, GUIDES, SAFEGUARDS, STEPS as HOW_STEPS, WORDS } from "/shared/guides.js";

const view = document.getElementById("view");
const nav = document.getElementById("nav");
const banner = document.getElementById("mode-banner");
const state = { me: null, reviews: [], reviewId: null, poll: null, seq: 0 };

const STEPS = [["request", "Request"], ["reminder", "Reminder"], ["coauthor", "Co-author"], ["editor", "Editor"], ["closed", "Closed"]];
const STATES = {
  new: { text: "starting", tone: "" },
  working: { text: "agents working", tone: "lamp" },
  waiting_reply: { text: "waiting for reply", tone: "" },
  waiting_researcher: { text: "needs you", tone: "lamp" },
  data_received: { text: "data received", tone: "ok" },
  partial: { text: "partial data", tone: "warn" },
  closed: { text: "closed", tone: "warn" },
  reading: { text: "being read", tone: "" },
  found: { text: "data found", tone: "ok" },
  none: { text: "no data offered", tone: "" },
};

// Which group a paper is in: its data route once the orchestrator has read it.
const GROUPS = [
  ["reading", "Being read"], ["found", "Data found"], ["request", "Upon request"], ["none", "No data offered"],
];
function group(c) {
  if (c.data_route) return c.data_route;
  // Rows saved before data routes existed still land in a group.
  if (["waiting_reply", "waiting_researcher", "data_received"].includes(c.state)) return "request";
  return c.state === "closed" ? "none" : "reading";
}
// Only web addresses become links, never script or data URLs.
const safeHref = (url) => (/^https?:\/\//i.test(url || "") ? url : null);
// For the coloured bar: request papers keep their request state, the others their group.
// Data that came in with a part missing has its own colour, so it is never counted as complete.
function lane(c) {
  if (c.data_route === "request" && c.state === "data_received" && c.data_check === "partial") return "partial";
  return c.data_route === "request" ? c.state : group(c);
}
// Paper titles by case id, so steps name the paper instead of a number.
const titlesOf = (cases) => Object.fromEntries(cases.map((c) => [c.id, c.title || c.doi]));
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

const sandbox = () => getMode() === "sandbox";
const firstName = () => state.me.name.split(" ")[0];

function pill(caseState) {
  const s = STATES[caseState] || { text: caseState, tone: "" };
  return el("span", { class: `pill ${s.tone}` }, s.text);
}

// Each page load gets a number. A slow page that finishes after the reader has
// already moved on must not paint over the page they opened.
function current() { const seq = state.seq; return () => seq === state.seq; }

function show(...nodes) {
  clearTimeout(state.poll);
  view.replaceChildren(...nodes.flat().filter(Boolean));
}

function head(title, text, extra) {
  return el("section", { class: "page-head" },
    el("div", {}, el("h1", {}, title), text ? el("p", {}, text) : null), extra || null);
}

function emptyState(title, text, action) {
  return el("section", { class: "empty-state" }, el("h2", {}, title), el("p", {}, text), action || null);
}

// Wide screens put live information for the page in a column on the right.
function withSide(main, side, page) {
  return el("div", { class: "with-side" }, el("div", { class: "main-col" }, main),
    el("aside", { class: "side-col", "aria-label": "About this page and live information" }, guideCard(page), side));
}

function sidePanel(title, ...body) {
  return el("section", { class: "side-panel" }, el("h2", {}, title), ...body);
}

function stat(n, label) {
  return el("div", { class: "side-stat" }, el("strong", {}, n), el("span", {}, label));
}

async function activity() {
  try { return await api("/api/activity"); }
  catch { return { sent_24h: 0, daily_limit: 40, left_24h: 40, email_connected: false, clock: null }; }
}

function capPanel(a) {
  const used = Math.min(100, Math.round((a.sent_24h / a.daily_limit) * 100));
  return sidePanel("Daily email cap",
    el("div", { class: "side-stats" }, stat(a.sent_24h, "sent in the last 24 hours"), stat(a.left_24h, "left before the cap")),
    el("div", { class: "meter", role: "img", "aria-label": `${a.sent_24h} of ${a.daily_limit} used` }, el("span", { class: `fill w${Math.round(used / 5) * 5}` })),
    el("p", { class: "side-note" }, `The agents never send more than ${a.daily_limit} emails in a day, so a university mailbox is not flagged.`));
}

function setChrome(page) {
  nav.hidden = !state.me;
  for (const link of nav.querySelectorAll("a[data-page]")) link.classList.toggle("here", link.dataset.page === page);
  const toggle = document.getElementById("mode-toggle");
  toggle.textContent = sandbox() ? "Exit sandbox" : "Sandbox";
  toggle.classList.toggle("on", sandbox());
  banner.hidden = !(state.me && sandbox());
  document.body.classList.toggle("in-sandbox", Boolean(state.me && sandbox()));
}

function greeting() {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "numeric", hour12: false, timeZone: "Asia/Karachi" }).format(new Date()));
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

function storeKey() { return `rh_review_${getMode()}`; }
function rememberReview(id) {
  state.reviewId = id;
  try { localStorage.setItem(storeKey(), String(id)); } catch {}
}
function savedReview() {
  try { return Number(localStorage.getItem(storeKey())) || null; } catch { return null; }
}

function errorText(error) {
  return el("p", { class: "error", role: "alert" }, error.message);
}

async function submitting(form, action) {
  const button = form.querySelector("button[type=submit]");
  form.querySelector(".error")?.remove();
  button.disabled = true;
  try {
    await action(Object.fromEntries(new FormData(form)));
  } catch (error) {
    form.append(errorText(error));
  } finally {
    button.disabled = false;
  }
}

async function loadReviews() {
  state.reviews = await api("/api/reviews");
  if (!state.reviews.some((r) => r.id === state.reviewId)) {
    const saved = savedReview();
    rememberReview(state.reviews.some((r) => r.id === saved) ? saved : state.reviews[0]?.id ?? null);
  }
  return state.reviews.find((r) => r.id === state.reviewId) || null;
}

function reviewPicker(review) {
  if (state.reviews.length < 2) return null;
  return el("label", { class: "picker" }, "Review",
    el("select", { onchange: (e) => { rememberReview(Number(e.target.value)); route(); } },
      state.reviews.map((r) => el("option", { value: r.id, selected: r.id === review.id }, r.title))));
}

// Login and signup
// One page holds both forms. Switching flips the card and swaps the story text,
// the rest of the page stays where it is.

const STORY = {
  login: {
    title: "Need the data behind every paper? Let the agents get it.",
    text: "Research Helper finds the papers on your topic and sorts them by how you get their data. Public data comes with its link. When data is offered on request the agents write to the authors, follow up, find another author when an email bounces, check the files that arrive and keep the record for your PRISMA report. You approve the first email and every step is logged.",
  },
  signup: {
    title: "Spend the night on your review, not your inbox.",
    text: "Your name, ORCID and institution go into every email, so authors know a real researcher is asking. The agents never invent or change data. They only ask for it.",
  },
};

const EYE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9.9 9.9a3 3 0 1 0 4.2 4.2"/><path d="M10.7 5.1A10.4 10.4 0 0 1 12 5c7 0 10 7 10 7a13 13 0 0 1-1.7 2.7"/><path d="M6.6 6.6A13.5 13.5 0 0 0 2 12s3 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M2 2l20 20"/></svg>';

function passwordField(name, autocomplete, extra = {}) {
  const input = el("input", { name, type: "password", required: true, autocomplete, ...extra });
  const eye = el("button", { type: "button", class: "eye", "aria-label": "Show password", "aria-pressed": "false" });
  eye.innerHTML = EYE;
  eye.addEventListener("click", () => {
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    eye.innerHTML = showing ? EYE : EYE_OFF;
    eye.setAttribute("aria-pressed", String(!showing));
    eye.setAttribute("aria-label", showing ? "Show password" : "Hide password");
  });
  return { input, box: el("span", { class: "secret" }, input, eye) };
}

// Cloudflare Turnstile, the "are you human" check on the login and sign-up forms. Every token is used once.
function humanCheck() {
  const box = el("div", { class: "human-check" });
  let widget = null;
  const render = () => {
    if (!box.isConnected) return;
    if (window.turnstile) widget = window.turnstile.render(box, { sitekey: TURNSTILE_SITEKEY, theme: "dark" });
    else setTimeout(render, 300);
  };
  const token = () => {
    const value = window.turnstile && widget !== null ? window.turnstile.getResponse(widget) : "";
    if (!value) throw new Error("Please complete the human check first.");
    return value;
  };
  const reset = () => { if (window.turnstile && widget !== null) window.turnstile.reset(widget); };
  return { box, render, token, reset };
}

// Sends a form with a fresh human check, then clears the check so a second try gets a new one.
async function withHumanCheck(check, data, send) {
  data.turnstile_token = check.token();
  try { await send(data); } finally { check.reset(); }
}

// The last character of an ORCID iD is a check digit (ISO 7064 MOD 11-2), so a mistyped iD is caught here.
// The server checks it again.
function orcidLooksRight(orcid) {
  const digits = orcid.replaceAll("-", "");
  if (!/^\d{15}[\dX]$/.test(digits)) return false;
  let total = 0;
  for (const char of digits.slice(0, 15)) total = (total + Number(char)) * 2;
  const result = (12 - (total % 11)) % 11;
  return digits[15] === (result === 10 ? "X" : String(result));
}

function checkOrcid(orcid) {
  if (!orcidLooksRight(orcid.trim())) throw new Error("This ORCID iD has a typing mistake: please check it against your ORCID record.");
}

// Under the ORCID field: where to get one, for researchers who do not have it yet.
const orcidHint = () => el("small", { class: "field-hint" }, "No ORCID iD yet? ",
  el("a", { href: "https://orcid.org/register", target: "_blank", rel: "noopener" }, "Register at orcid.org"),
  ", then enter it here.");

function loginForm() {
  const check = humanCheck();
  const password = passwordField("password", "current-password");
  const form = el("form", { class: "stack" },
    el("label", {}, "Email", el("input", { name: "email", type: "email", required: true, autocomplete: "username" })),
    el("label", {}, "Password", password.box),
    check.box,
    el("div", { class: "row" }, el("button", { type: "submit" }, "Log in"), el("a", { href: "#/signup" }, "Create an account")),
  );
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => {
      await withHumanCheck(check, data, (body) => api("/api/login", { method: "POST", body }));
      await start();
    });
  });
  form.renderCheck = check.render;
  return form;
}

function signupForm() {
  const check = humanCheck();
  const password = passwordField("password", "new-password", { minlength: 15 });
  const counter = el("span", { class: "counter", "aria-live": "polite" }, "0 of 15");
  password.input.addEventListener("input", () => {
    const n = password.input.value.length;
    counter.textContent = n >= 15 ? `${n} characters` : `${n} of 15`;
    counter.classList.toggle("ok", n >= 15);
  });
  const form = el("form", { class: "stack" },
    el("div", { class: "two" },
      el("label", {}, "Full name", el("input", { name: "name", required: true, autocomplete: "name" })),
      el("label", {}, el("span", { class: "label-row" }, "Password", counter), password.box)),
    el("label", {}, "Email", el("input", { name: "email", type: "email", required: true, autocomplete: "email" }),
      el("small", { class: "field-hint" }, "This is your login. Emails to authors go from the Google account you connect later on the Account page; a university account earns the most trust.")),
    el("div", { class: "two top" },
      el("label", {}, "ORCID", el("input", { name: "orcid", required: true, placeholder: "0000-0002-1825-0097", pattern: "\\d{4}-\\d{4}-\\d{4}-\\d{3}[\\dX]" }), orcidHint()),
      el("label", {}, "Institution", el("input", { name: "institution", required: true }))),
    el("div", { class: "two" },
      el("label", {}, "Supervisor (optional)", el("input", { name: "supervisor" })),
      el("label", {}, "Access code", el("input", { name: "access_code", required: true, autocomplete: "off", placeholder: "From the team" }))),
    check.box,
    el("div", { class: "row" }, el("button", { type: "submit" }, "Create account"), el("a", { href: "#/login" }, "I already have an account")),
  );
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => {
      checkOrcid(data.orcid);
      await withHumanCheck(check, data, (body) => api("/api/signup", { method: "POST", body }));
      await start();
    });
  });
  form.renderCheck = check.render;
  return form;
}

function authPage(side) {
  setChrome("");
  const existing = view.querySelector(".auth");
  if (existing) return flipTo(existing, side);

  const art = document.getElementById("art").content.cloneNode(true);
  const story = el("div", { class: "story" }, el("h1", {}), el("p", {}));
  const signup = signupForm();
  const login = loginForm();
  const front = el("div", { class: "face front" },
    el("h2", {}, "Log in"), el("p", { class: "lead" }, "Pick up where your agents left off."), login);
  const back = el("div", { class: "face back" },
    el("h2", {}, "Create your account"), el("p", { class: "lead" }, "Takes a minute."), signup);
  const go = (target) => () => { location.hash = `#/${target}`; };
  const switcher = el("div", { class: "switcher", role: "group", "aria-label": "Log in or sign up" },
    el("button", { type: "button", "data-side": "login", onclick: go("login") }, "Log in"),
    el("button", { type: "button", "data-side": "signup", onclick: go("signup") }, "Sign up"));
  const page = el("section", { class: "auth" },
    el("div", { class: "auth-side" }, story, el("div", { class: "art" }, art)),
    el("div", { class: "auth-card" }, switcher, el("div", { class: "flip" }, el("div", { class: "flip-inner" }, front, back))));
  show(page);
  login.renderCheck();
  signup.renderCheck();
  flipTo(page, side, true);
}

function flipTo(page, side, first = false) {
  const story = page.querySelector(".story");
  const flip = page.querySelector(".flip");
  const inner = page.querySelector(".flip-inner");
  const card = page.querySelector(".auth-card");
  const [front, back] = page.querySelectorAll(".face");
  for (const b of page.querySelectorAll(".switcher button")) b.setAttribute("aria-pressed", String(b.dataset.side === side));
  const swap = () => {
    front.hidden = side === "signup";
    back.hidden = side !== "signup";
    story.querySelector("h1").textContent = STORY[side].title;
    story.querySelector("p").textContent = STORY[side].text;
  };
  if (first || page.dataset.side === side) { page.dataset.side = side; return swap(); }
  page.dataset.side = side;
  clearTimeout(page.flipTimer);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return swap();
  // On a phone the card may be partly off screen, bring its top into view first.
  if (card.getBoundingClientRect().top < 0) card.scrollIntoView({ behavior: "smooth", block: "start" });
  story.classList.add("swap");
  flip.style.height = `${flip.offsetHeight}px`;
  inner.className = "flip-inner out";
  page.flipTimer = setTimeout(() => {
    swap();
    flip.style.height = `${inner.offsetHeight}px`;
    inner.className = "flip-inner in-start";
    void inner.offsetWidth;
    inner.className = "flip-inner in";
    story.classList.remove("swap");
    page.flipTimer = setTimeout(() => { inner.className = "flip-inner"; flip.style.height = ""; }, 380);
  }, 260);
}

function loginPage() { authPage("login"); }
function signupPage() { authPage("signup"); }

// New review

async function newReviewPage() {
  setChrome("new");
  const still = current();
  const review = await loadReviews();
  if (!still()) return;
  let kind = "topic";
  const topicFields = el("div", { class: "stack" },
    el("label", {}, "Topic of your review",
      el("textarea", { name: "topic", rows: 3, maxlength: 300, placeholder: "Vitamin D supplementation and sputum conversion in adults with pulmonary TB" })),
    el("label", {}, "How many papers the agents should find (1 to 100)",
      el("input", { name: "paper_target", type: "number", min: 1, max: 100, value: 25 })),
    sandbox() ? el("p", { class: "muted small" }, "The sandbox is a test lab with made-up papers in nine fields: health, AI, agriculture, economics, education, environment, engineering, social science and transport. The paper finder searches only those here. A live review searches real papers in every field for any topic") : null);
  const listFields = el("div", { class: "stack" },
    sandbox() ? el("p", { class: "muted small" }, "The sandbox uses its own made-up papers, so there is nothing to paste.")
      : el("label", {}, "DOIs of your papers, one per line (up to 100). A plain DOI or a doi.org link both work",
          el("textarea", { name: "dois", rows: 6, placeholder: "10.12669/pjms.41.4.11718" })),
    el("label", { class: "check" },
      el("input", { type: "checkbox", name: "marked" }),
      el("span", {}, "I have read these papers and each one says its data is available upon request")));
  const hint = el("p", { class: "muted small" });
  const switcher = el("div", { class: "switcher", role: "group", "aria-label": "How you give the papers" });
  const showKind = (next) => {
    kind = next;
    topicFields.hidden = kind !== "topic";
    listFields.hidden = kind !== "list";
    topicFields.querySelector("textarea").required = kind === "topic";
    listFields.querySelector("textarea")?.toggleAttribute("required", kind === "list");
    hint.textContent = kind === "topic"
      ? "The paper finder searches for papers on your topic and adds the ones that fit. The other agents then read each one and sort it by how you can get its data"
      : "The agents read each paper and sort it by how you can get its data. If you tick the box they trust your reading";
    for (const b of switcher.children) b.setAttribute("aria-pressed", String(b.dataset.kind === kind));
  };
  switcher.append(
    el("button", { type: "button", "data-kind": "topic", onclick: () => showKind("topic") }, "A topic"),
    el("button", { type: "button", "data-kind": "list", onclick: () => showKind("list") }, "A list of papers"));
  const form = el("form", { class: "stack" },
    el("label", {}, "Review title", el("input", { name: "title", required: true, minlength: 5, placeholder: "Vitamin D and treatment outcomes in pulmonary TB" })),
    el("label", {}, "PROSPERO ID (optional)", el("input", { name: "prospero_id", placeholder: "CRD420260001234", pattern: "CRD\\d{8,14}" }),
      el("small", { class: "field-hint" }, "Only reviews with a health outcome can be registered on PROSPERO. If yours is not registered, leave this empty.")),
    switcher, topicFields, listFields, hint,
    el("div", { class: "row" }, el("button", { type: "submit" }, "Start review")));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => {
      const body = { title: data.title };
      if (data.prospero_id.trim()) body.prospero_id = data.prospero_id.trim();
      if (kind === "topic") {
        Object.assign(body, { input_kind: "topic", topic: data.topic.trim(), paper_target: Number(data.paper_target) || 25 });
      } else {
        body.input_kind = data.marked ? "marked" : "dois";
        // One paper per line; the server finds the DOI in each line, whether it is bare, a link or "doi: ...".
        if (!sandbox()) body.dois = data.dois.split(/\n+/).map((line) => line.trim()).filter(Boolean);
      }
      const created = await api("/api/reviews", { method: "POST", body });
      rememberReview(created.id);
      location.hash = "#/papers";
    });
  });
  showKind("topic");
  const me = state.me;
  const side = [
    sidePanel("What happens next",
      el("ol", { class: "rules" },
        el("li", {}, "The paper finder searches for papers, or the agents read your list"),
        el("li", {}, "Each paper is sorted by how you can get its data"),
        el("li", {}, "Public data gets a download link right away"),
        el("li", {}, "For data on request the first email waits for you"))),
    sidePanel("Your details in every email",
      el("div", { class: "side-stats" }, stat(me.orcid || "not set", "ORCID"), stat(me.institution || "not set", "institution")),
      el("p", { class: "side-note" }, "Authors see these so they know a real researcher is asking. Change them on the Account page.")),
  ];
  show(withSide([
    head(sandbox() ? "New sandbox review" : "New review", sandbox()
      ? "Made-up papers and authors in nine fields, each author showing a different kind of reply. Nobody real is emailed"
      : "Start from a topic or from the papers you already have", review ? reviewPicker(review) : null),
    el("section", { class: "panel start" }, form),
  ], side, "new"));
}

function headTools(review) {
  return el("div", { class: "head-tools" },
    review ? reviewPicker(review) : null,
    el("button", { type: "button", class: "quiet", onclick: () => { location.hash = "#/new"; } }, "New review"));
}

// Dashboard

function progressStrip(cases) {
  const order = ["found", "data_received", "partial", "waiting_researcher", "waiting_reply", "working", "new", "reading", "closed", "none"];
  const sorted = [...cases].sort((a, b) => order.indexOf(lane(a)) - order.indexOf(lane(b)));
  const counts = order.map((s) => [s, cases.filter((c) => lane(c) === s).length]).filter(([, n]) => n);
  return el("section", { class: "strip-wrap", "aria-label": "Where every paper stands" },
    el("div", { class: "strip" }, sorted.map((c) => el("a", {
      class: `seg s-${lane(c)}`, href: `#/papers/${c.id}`, title: `${c.title || c.doi}: ${STATES[lane(c)]?.text || lane(c)}`,
      "aria-label": `${c.title || c.doi}, ${STATES[lane(c)]?.text || lane(c)}`,
    }))),
    el("ul", { class: "legend" }, counts.map(([s, n]) => el("li", {}, el("span", { class: `dot s-${s}` }), `${n} ${STATES[s].text}`))));
}

function card(n, what, go, href, lit = false) {
  return el("a", { class: `card${lit ? " lit" : ""}`, href },
    el("span", { class: "n" }, n), el("span", { class: "what" }, what), go ? el("span", { class: "go" }, go) : null);
}

// A live page that refreshes by itself stops and shows the login page when the sign-in has ended.
const SIGNED_OUT = Symbol("signed out");
function signedOut(error) {
  if (error?.status !== 401) return null;
  clearTimeout(state.poll);
  state.me = null;
  route();
  return SIGNED_OUT;
}

function feedLine(e, titles) {
  const d = describe(e, titles);
  return el("div", { class: "line" }, el("span", { class: "icon", "aria-hidden": "true" }, d.icon),
    el("div", {}, el("span", { class: "who" }, d.who), d.text, d.why ? el("span", { class: "why" }, d.why) : null));
}

// The newest decisions first; past the first three they fold away so the paper page stays short.
function decisionsFeed(events, titles) {
  const lines = events.map((e) => feedLine(e, titles));
  if (lines.length <= 3) return el("div", { class: "feed" }, lines);
  return el("div", { class: "feed" }, lines.slice(0, 3),
    el("details", { class: "more-lines" }, el("summary", {}, `Show all ${lines.length}`), lines.slice(3)));
}

// One button moves the clock straight to the next thing that will happen, so every click does real work.
function sandboxClock(feed, onMoved) {
  const next = feed.next || { kind: "done", what: "Nothing more happens on its own" };
  const canMove = !feed.busy && (next.kind === "later" || next.kind === "due");
  const status = el("span", { class: feed.busy ? "busy" : "" }, feed.busy
    ? "Agents are working on the last step…"
    : next.kind === "later" ? `Next, on ${when(next.at, true)}: ${next.what}`
    : next.kind === "due" ? `Now: ${next.what}` : next.what);
  const button = el("button", {
    type: "button", disabled: !canMove,
    onclick: async (e) => {
      e.target.disabled = true;
      try { await api(`/api/reviews/${state.reviewId}/advance`, { method: "POST", body: { to_next: true } }); }
      catch (error) {
        // Leave the reason on screen for a moment before the page refreshes.
        status.textContent = error.message;
        setTimeout(onMoved, 4000);
        return;
      }
      onMoved();
    },
  }, next.kind === "due" ? "Run it now" : "Go to next step");
  return el("section", { class: "clock", "aria-label": "Sandbox clock" },
    el("div", {}, el("span", { class: "label" }, "Sandbox date"), el("strong", {}, when(feed.clock, true))),
    status,
    el("div", { class: "row" }, button));
}

async function dashboardData(review) {
  return review
    ? Promise.all([
        api(`/api/reviews/${review.id}/cases`),
        api(`/api/reviews/${review.id}/pending`),
        api(`/api/reviews/${review.id}/events`),
        // Only the run headings are needed here, so ask for steps past any id there can be.
        api(`/api/reviews/${review.id}/runs?after_step=999999999`),
      ])
    : [[], { emails: [] }, { events: [], busy: false, clock: null }, { runs: [] }];
}

// The page is drawn once. While the agents work only the numbers, lists and clock are
// redrawn in place, so an open guide card, its scroll and any message stay where they are.
async function dashboardPage() {
  setChrome("dashboard");
  const still = current();
  const review = await loadReviews();
  const data = await dashboardData(review);
  if (!still()) return;

  const slots = {
    sub: el("p", {}), strip: el("div", {}), cards: el("section", { class: "cards", "aria-label": "Summary" }),
    clock: el("div", {}), recent: el("div", {}), feed: el("div", {}),
  };
  const agentLink = `${AGENT_SITE}/?mode=${getMode()}${review ? `&review=${review.id}` : ""}`;
  show(
    el("section", { class: "page-head" },
      el("div", {}, el("h1", {}, `${greeting()}, ${firstName()}`), slots.sub), headTools(review)),
    slots.strip, slots.cards, slots.clock,
    el("div", { class: "split" },
      el("section", {}, el("h2", {}, "Recent"), slots.recent),
      el("section", { class: "dash-side" }, guideCard("dashboard"), el("h2", {}, "Agents at work"), slots.feed,
        el("a", { class: "more", href: agentLink, target: "_blank", rel: "noopener" }, "See every step in the live agent view"))),
  );

  const refresh = async () => {
    clearTimeout(state.poll);
    const fresh = await dashboardData(review).catch(signedOut);
    if (fresh === SIGNED_OUT || !still()) return;
    if (fresh) fillDashboard(slots, review, fresh, refresh);
    // Keep watching even when the agents look idle: a reply or a search can start work again.
    state.poll = setTimeout(refresh, !fresh || fresh[2].busy ? 4000 : 10000);
  };
  fillDashboard(slots, review, data, refresh);
  state.poll = setTimeout(refresh, data[2].busy ? 4000 : 10000);
}

function fillDashboard(slots, review, [cases, pending, feed, runs], refresh) {
  const asked = cases.filter((c) => group(c) === "request");
  const count = (s) => asked.filter((c) => c.state === s).length;
  const ready = cases.filter((c) => group(c) === "found").length + count("data_received");
  const waiting = pending.emails.length;
  const titles = titlesOf(cases);
  // The same line for the same paper (a wait, then another wait) shows once, at its newest time, with a count.
  const groups = new Map();
  for (const e of feed.events.filter((x) => RECENT_ACTIONS.has(x.action)).reverse()) {
    const key = `${e.case_id}|${describe(e).text}`;
    if (groups.has(key)) groups.get(key).times += 1;
    else groups.set(key, { e, times: 1 });
  }
  const recent = [...groups.values()].slice(0, 10);
  slots.sub.textContent = review
    ? `${review.title}${review.prospero_id ? `, PROSPERO ${review.prospero_id}` : ""}, ${cases.length} papers`
    : "No review yet. The numbers below fill in once you start one";
  slots.strip.replaceChildren(cases.length ? progressStrip(cases) : "");
  slots.cards.replaceChildren(
    card(waiting, waiting === 1 ? "email waits for your approval" : "emails wait for your approval", waiting ? "Read and approve" : "Nothing to approve", "#/emails", waiting > 0),
    card(count("waiting_reply"), count("waiting_reply") === 1 ? "author has not replied yet" : "authors have not replied yet", "See who and since when", "#/papers?show=waiting_reply"),
    card(ready, ready === 1 ? "dataset ready for you" : "datasets ready for you", "Public or received", "#/papers?show=ready", ready > 0),
    card(count("waiting_researcher"), count("waiting_researcher") === 1 ? "paper needs you" : "papers need you", "See what is asked", "#/papers?show=waiting_researcher", count("waiting_researcher") > 0));
  slots.clock.replaceChildren(sandbox() && review ? sandboxClock(feed, refresh) : "");
  slots.recent.replaceChildren(recent.length
    ? el("ol", { class: "timeline" }, recent.map(({ e, times }) => {
        const d = describe(e);
        return el("li", {}, el("time", { datetime: e.created_at }, times > 1 ? `${times} times, last ${when(e.created_at, true)}` : when(e.created_at, true)),
          el("a", { href: e.case_id ? `#/papers/${e.case_id}` : "#/papers" }, el("span", { "aria-hidden": "true" }, d.icon), " ", d.text));
      }))
    : el("p", { class: "muted" }, review ? "Nothing yet. The agents are finding and reading the papers" : "Nothing yet"));
  // Recent shows what happened. This side shows the agents themselves: who worked, on what, how long and why.
  const lastRuns = (runs?.runs || []).slice(-4).reverse();
  slots.feed.replaceChildren(
    el("p", { class: `agents-now${feed.busy ? " busy" : ""}`, role: "status" }, feed.busy ? "Working now" : "Resting until the next reply or date"),
    lastRuns.length
      ? el("ul", { class: "runs-mini" }, lastRuns.map((r) => el("li", {},
          el("strong", {}, AGENT_NAMES[r.agent] || r.agent), " ",
          r.case_id ? el("a", { href: `#/papers/${r.case_id}` }, shortTitle(r.paper_title || r.paper_doi)) : "searched for papers",
          el("span", { class: "faint" }, r.seconds == null ? "still working" : `${Math.round(r.seconds)} s, ${when(r.started_at, true)}`),
          el("span", { class: "why" }, `Why: ${r.reason}`))))
      : el("p", { class: "muted" }, "The agents are idle until there are papers to work on"));
}

const AGENT_NAMES = { orchestrator: "Orchestrator", paper_finder: "Paper finder" };
const shortTitle = (t) => (t && t.length > 60 ? `${t.slice(0, 59).trimEnd()}…` : t || "a paper");

// Papers

function stepTracker(step, small = false) {
  const at = STEPS.findIndex(([s]) => s === step);
  return el("ol", { class: `steps${small ? " small" : ""}`, "aria-label": `Step: ${step}` },
    STEPS.map(([s, label], i) => el("li", { class: i < at ? "done" : i === at ? "now" : "" }, el("span", {}, label))));
}

// The filters a link can ask for: a group, a request state inside "Upon request", or everything ready.
function papersFilter(query) {
  const params = new URLSearchParams(query);
  const show = params.get("show");
  if (show === "ready") return { ready: true };
  if (show) return { group: "request", state: show };
  return { group: params.get("group") };
}

function dataLinks(links) {
  return el("ul", { class: "data-links" }, links.map((l) => el("li", {},
    safeHref(l.url) ? el("a", { href: l.url, target: "_blank", rel: "noopener" }, l.label) : el("span", {}, l.label),
    el("span", { class: "faint" }, l.source === "DataCite" ? "registered dataset" : "named in the data statement"))));
}

function fullTextLink(c) {
  // A plain DOI page is already shown next to it, so only a real full text link counts.
  const plain = c.fulltext_url && /^https?:\/\/(dx\.)?doi\.org\//i.test(c.fulltext_url);
  return safeHref(c.fulltext_url) && !plain ? el("a", { class: "faint", href: c.fulltext_url, target: "_blank", rel: "noopener" }, "Free full text") : null;
}

function paperRow(c, links) {
  const g = group(c);
  if (g === "found") {
    return el("li", {}, el("div", { class: "item" },
      el("div", { class: "title" }, el("a", { href: `#/papers/${c.id}` }, el("strong", {}, c.title || c.doi)), el("span", { class: "doi" }, c.doi)),
      el("div", { class: "found" }, links && links.length ? dataLinks(links) : el("span", { class: "faint" }, "Open the paper for the links")),
      el("div", { class: "meta" }, pill("found"), fullTextLink(c))));
  }
  const status = c.awaiting_approval ? el("span", { class: "pill lamp" }, "approve the email") : g === "request" ? pill(lane(c)) : pill(g);
  return el("li", {}, el("a", { href: `#/papers/${c.id}` },
    el("div", { class: "title" }, el("strong", {}, c.title || "Reading the paper…"), el("span", { class: "doi" }, c.doi)),
    g === "request" ? stepTracker(c.step, true) : el("span", { class: "faint" }, g === "none" ? "Counted in your report" : "Agents are reading it"),
    el("div", { class: "meta" }, status,
      g === "request" && c.next_wake_at && !c.awaiting_approval ? el("span", { class: "faint" }, `next check ${when(c.next_wake_at, true)}`) : null)));
}

function searchProgress(review, cases) {
  if (!review) return null;
  const reading = cases.filter((c) => group(c) === "reading").length;
  const lines = [];
  if (review.search_state === "searching") {
    lines.push(`The paper finder is searching for papers on "${review.topic}". ${cases.length} of up to ${review.paper_target} added so far`);
  }
  if (reading) lines.push(`The agents are reading ${reading} ${reading === 1 ? "paper" : "papers"} and sorting them by how you can get the data`);
  return lines.length ? el("div", { class: "notice progress", role: "status" }, lines.map((t) => el("p", {}, t))) : null;
}

function approvalNotice(cases) {
  const waiting = cases.filter((c) => c.awaiting_approval).length;
  if (!waiting) return null;
  return el("div", { class: "notice progress", role: "status" },
    el("p", {}, `${waiting === 1 ? "One email is" : `${waiting} emails are`} ready and ${waiting === 1 ? "waits" : "wait"} for you. Nothing is sent until you read and approve ${waiting === 1 ? "it" : "them"}`),
    el("p", {}, el("a", { href: "#/emails" }, "Read and approve on the Emails page")));
}

async function papersData(review) {
  if (!review) return [[], { events: [] }];
  return Promise.all([api(`/api/reviews/${review.id}/cases`), api(`/api/reviews/${review.id}/events`)]);
}

async function papersPage(query) {
  setChrome("papers");
  const still = current();
  const review = await loadReviews();
  const filter = papersFilter(query);
  const data = await papersData(review);
  if (!still()) return;
  const slots = { progress: el("div", {}), chips: el("div", {}), list: el("div", {}), agents: el("div", {}), next: el("div", {}) };
  const side = [sidePanel("Agents just now", slots.agents), sidePanel("Next check", slots.next,
    el("p", { class: "side-note" }, "The orchestrator wakes each paper that is waiting for a reply on its date to send a reminder or move to the next author."))];
  show(withSide([
    head("Papers", review ? `${review.title}: every paper, sorted by how you get its data.` : "Every paper of your review, sorted by how you get its data.", review ? reviewPicker(review) : null),
    slots.progress, slots.chips, slots.list,
  ], side, "papers"));

  const fill = ([all, feed]) => {
    const wakes = all.filter((c) => group(c) === "request" && !c.awaiting_approval).map((c) => c.next_wake_at).filter(Boolean).sort();
    slots.progress.replaceChildren(approvalNotice(all) || "", searchProgress(state.reviews.find((r) => r.id === state.reviewId), all) || "");
    slots.agents.replaceChildren(feed.events.length
      ? el("div", { class: "feed" }, feed.events.slice(-5).reverse().map((e) => feedLine(e, titlesOf(all))))
      : el("p", { class: "side-note" }, "Nothing has happened yet."));
    slots.next.replaceChildren(wakes.length ? el("p", { class: "side-big" }, when(wakes[0], true)) : el("p", { class: "side-note" }, "No paper is waiting on a date."));

    const inGroup = (g) => all.filter((c) => group(c) === g);
    const chip = (href, label, n, on) => el("a", { href, class: on ? "on" : "" }, `${label} ${n}`);
    const groupChips = el("nav", { class: "chips", "aria-label": "Paper groups" },
      chip("#/papers", "All", all.length, !filter.group && !filter.ready),
      GROUPS.map(([g, label]) => chip(`#/papers?group=${g}`, label, inGroup(g).length, filter.group === g && !filter.state)),
      chip("#/papers?show=ready", "Data ready", inGroup("found").length + inGroup("request").filter((c) => c.state === "data_received").length, filter.ready));
    const asked = inGroup("request");
    const stateChips = filter.group === "request"
      ? el("nav", { class: "chips sub", "aria-label": "Requests by state" },
          [["waiting_reply", "Waiting"], ["waiting_researcher", "Needs you"], ["data_received", "Data received"], ["closed", "Closed"]]
            .map(([st, label]) => chip(`#/papers?show=${st}`, label, asked.filter((c) => c.state === st).length, filter.state === st)))
      : null;
    slots.chips.replaceChildren(groupChips, stateChips || "");

    const list = (cases) => el("ul", { class: "papers" }, cases.map((c) => paperRow(c, c.data_links)));
    let body;
    if (filter.ready) {
      const ready = [...inGroup("found"), ...asked.filter((c) => c.state === "data_received")];
      body = ready.length ? list(ready) : emptyState("No data ready yet", "Public data shows up here as soon as a paper is read, and requested data when it arrives.");
    } else if (filter.group) {
      const cases = filter.state ? asked.filter((c) => c.state === filter.state) : inGroup(filter.group);
      body = cases.length ? list(cases) : emptyState("No papers here", "Pick another group to see the rest.");
    } else if (!all.length) {
      body = emptyState("No papers yet", review ? "Papers show up here as the agents find and read them." : "Start a review from the New review page.");
    } else {
      body = GROUPS.filter(([g]) => inGroup(g).length).map(([g, label]) =>
        el("section", { class: "paper-group" }, el("h2", {}, label, " ", el("span", { class: "faint" }, String(inGroup(g).length))), list(inGroup(g))));
    }
    slots.list.replaceChildren(...[body].flat());
  };

  const busy = (d) => d[0].some((c) => group(c) === "reading") || d[1].searching || d[1].busy;
  const refresh = async () => {
    clearTimeout(state.poll);
    const fresh = await papersData(review).catch(signedOut);
    if (fresh === SIGNED_OUT || !still()) return;
    if (fresh) {
      state.reviews = await api("/api/reviews").catch(() => state.reviews);
      if (!still()) return;
      fill(fresh);
    }
    state.poll = setTimeout(refresh, !fresh || busy(fresh) ? 4000 : 10000);
  };
  fill(data);
  state.poll = setTimeout(refresh, busy(data) ? 4000 : 10000);
}

function letter(m) {
  const out = m.direction === "out";
  const label = out ? { request: "Request", reminder: "Reminder", coauthor: "To co-author", editor: "To editor", reply: "Reply" }[m.kind] || "Sent" : "Received";
  return el("article", { class: `letter ${out ? "out" : "in"}` },
    el("header", {}, el("span", { class: "kind" }, label),
      m.label ? el("span", { class: "pill" }, LABELS[m.label] || "other reply") : null,
      m.status === "awaiting_approval" ? el("span", { class: "pill lamp" }, "waits for approval") : null,
      m.status === "blocked" ? el("span", { class: "pill warn" }, "not sent, a rule stopped it") : null,
      el("time", {}, when(m.created_at, true))),
    m.subject ? el("h3", {}, m.subject) : null,
    el("div", { class: "body" }, m.body));
}

async function paperPage(id) {
  setChrome("papers");
  const still = current();
  const data = await api(`/api/cases/${id}`);
  if (!still()) return;
  const c = data.case;
  const awaiting = data.messages.some((m) => m.status === "awaiting_approval");
  const waiting = awaiting ? await api(`/api/reviews/${c.review_id}/pending`) : null;
  if (!still()) return;
  show(
    el("p", { class: "back" }, el("a", { href: "#/papers" }, "All papers")),
    head(c.title || "Reading the paper…", null),
    el("div", { class: "paper-meta" }, awaiting ? el("span", { class: "pill lamp" }, "approve the email") : group(c) === "request" ? pill(lane(c)) : pill(group(c)),
      el("a", { href: `https://doi.org/${c.doi}`, target: "_blank", rel: "noopener" }, c.doi),
      fullTextLink(c),
      c.next_wake_at && !awaiting ? el("span", { class: "faint" }, `next check ${when(c.next_wake_at, true)}`) : null),
    c.statement ? el("blockquote", { class: "statement" }, c.statement) : null,
    data.data_links.length ? el("section", { class: "panel public-data" }, el("h2", {}, "Public data"),
      el("p", { class: "muted" }, "Download it from the source and check it yourself. The tool does not open these files"),
      dataLinks(data.data_links)) : null,
    group(c) === "request" ? stepTracker(c.step) : null,
    waiting ? approvePanel(c.review_id, c.id, waiting) : null,
    c.state === "waiting_researcher" ? needsYouPanel(data) : null,
    askMorePanel(data),
    el("div", { class: "detail" },
      el("section", { class: "thread", "aria-label": "Correspondence" }, el("h2", {}, "Correspondence"),
        data.messages.length ? data.messages.map(letter) : el("p", { class: "muted" }, {
          found: "No email is needed. The data is already public.", none: "No email is sent. The paper offers no data.",
          reading: "The agents are still reading the paper.",
        }[group(c)] || "No emails yet. The agents are finding who to ask.")),
      el("aside", {},
        el("section", { class: "panel" }, el("h2", {}, "Who we contact"),
          data.contacts.length
            ? el("ul", { class: "contacts" }, data.contacts.map((p) => el("li", {},
                el("strong", {}, p.name || p.email), el("span", { class: "pill" }, ROLE_WORDS[p.role] || p.role),
                p.status === "bounced" ? el("span", { class: "pill warn" }, "address no longer works") : null,
                p.status === "refused" ? el("span", { class: "pill warn" }, "said no") : null,
                p.status === "declined" ? el("span", { class: "pill warn" }, "cannot share the data") : null,
                el("span", { class: "email" }, p.email),
                el("span", { class: "evidence" }, `Found in the source: "${p.source_excerpt}"`),
                p.status !== "active" ? el("span", { class: "faint" }, "Never written to again") : null)))
            : el("p", { class: "muted" }, "No contact saved yet.")),
        el("section", { class: "panel" }, el("h2", {}, "Data files"),
          checkNote(data.events),
          data.files.length
            ? el("ul", { class: "files" }, data.files.map((f) => el("li", {},
                el("a", { href: fileUrl(f.id) }, f.filename),
                el("span", { class: "faint" }, `${(f.size / 1024).toFixed(1)} KB, received ${when(f.created_at, true)}`),
                el("span", { class: "hash-row" }, el("code", { class: "hash" }, `SHA-256 ${f.sha256}`),
                  el("button", { type: "button", class: "quiet small", onclick: async (e) => {
                    try { await navigator.clipboard.writeText(f.sha256); e.target.textContent = "Copied"; }
                    catch { e.target.textContent = "Select and copy"; }
                  } }, "Copy")))))
            : el("p", { class: "muted" }, "Nothing received yet."),
          data.sent_files.length ? el("h3", {}, "You sent") : null,
          data.sent_files.length ? el("ul", { class: "files" }, data.sent_files.map((f) => el("li", {},
            el("a", { href: fileUrl(f.id) }, f.filename),
            el("span", { class: "faint" }, `sent ${when(f.created_at, true)}`)))) : null),
        el("section", { class: "panel" }, el("h2", {}, "Decisions"),
          decisionsFeed(data.events.slice().reverse(), { [c.id]: c.title || c.doi })))),
  );
}

const ROLE_WORDS = { corresponding: "corresponding author", coauthor: "co-author", editor: "journal editor" };

// The data checker's last verdict, in a sentence above the files.
function checkNote(events) {
  const last = events.filter((e) => e.action === "data_checked").at(-1);
  if (!last) return null;
  const d = describe(last);
  return el("p", { class: `check-note ${last.detail.verdict || ""}` }, el("strong", {}, d.text), " ", d.why || "");
}

// A paper that needs the researcher: what the author asked, and the three things the researcher can do.
// The agents never sign or send a form; the researcher's own message and file go from their own mailbox.
function needsYouPanel(data) {
  const c = data.case;
  const asked = data.messages.filter((m) => m.direction === "in").at(-1);
  const to = data.reply_to;
  const result = el("p", { class: "approve-result", role: "status" });
  const done = () => setTimeout(() => { if (location.hash === `#/papers/${c.id}`) route(); }, 1200);
  const act = async (button, body) => {
    button.disabled = true;
    try { await api(`/api/cases/${c.id}/answer`, { method: "POST", body }); result.textContent = "Done."; done(); }
    catch (error) { result.textContent = error.message; button.disabled = false; }
  };
  const firstName = to?.name ? to.name : "";
  const note = el("textarea", { rows: 6, maxlength: 4000 },
    `Dear ${firstName || "colleague"},\n\nThank you for your reply. Please find attached what you asked for.\n\n${state.me.name}\n${state.me.institution || ""}`);
  const file = el("input", { type: "file", accept: ".pdf,.doc,.docx,.odt,.txt,.png,.jpg,.jpeg" });
  const send = el("button", { type: "button", disabled: !to || !data.can_send, onclick: async (e) => {
    const body = { action: "send", note: note.value };
    const chosen = file.files[0];
    if (chosen) {
      if (chosen.size > 10 * 1024 * 1024) { result.textContent = "The file is larger than 10 MB"; return; }
      const bytes = new Uint8Array(await chosen.arrayBuffer());
      let text = "";
      for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      Object.assign(body, { file_name: chosen.name, file_b64: btoa(text) });
    }
    act(e.target, body);
  } }, to ? `Send to ${to.email}` : "No working address");
  const unclear = data.events.filter((e) => e.action === "data_checked").at(-1)?.detail.verdict === "unclear";
  // Why the code handed the paper over, when it did: an unsure reading of a reply, or agents that stopped.
  const handed = data.events.filter((e) => e.action === "needs_you").at(-1);
  return el("section", { class: "panel approve-here needs-you" },
    el("h2", {}, "This paper needs you"),
    el("p", {}, unclear
      ? "The data checker could not match the files to what the paper reports. Open the files below and decide: ask the author about them, or close the request if they are fine."
      : handed ? handed.detail.why
      : "The author asked for something only you can give, like a signed agreement or your review protocol. The agents never sign or send these for you."),
    asked ? el("blockquote", { class: "statement asked" }, asked.body.startsWith("From:") ? asked.body.split("\n\n").slice(1).join("\n\n") : asked.body) : null,
    el("h3", {}, "Answer the author"),
    el("p", { class: "muted small" }, "Write a short note, attach the signed form or your protocol, and it goes from your own Gmail in the same conversation. The agents then wait for the author's reply as usual."),
    data.can_send ? null : el("p", { class: "notice" }, "Connect your Gmail on the Account page to send from here. ", el("a", { href: "#/account" }, "Go to Account")),
    el("label", {}, "Your message", note),
    el("label", {}, "Attach a file (PDF, Word, text or image, up to 10 MB)", file),
    el("div", { class: "row actions" }, send,
      el("button", { type: "button", class: "quiet", onclick: (e) => act(e.target, { action: "done", note: "Answered the author myself" }) }, "I answered them myself"),
      el("button", { type: "button", class: "quiet", onclick: (e) => act(e.target, { action: "close", note: "Closed by the researcher" }) }, "Close this request")),
    result);
}

// A settled paper whose data has arrived: the researcher can still name a missing part, and the agents ask for it.
function askMorePanel(data) {
  const c = data.case;
  const refused = data.messages.some((m) => m.direction === "in" && m.label === "refused")
    || data.contacts.some((p) => p.status === "refused");
  if (!["data_received", "closed"].includes(c.state) || !data.files.length || refused) return null;
  const result = el("p", { class: "approve-result", role: "status" });
  const note = el("textarea", { rows: 2, maxlength: 500, placeholder: "For example: the placebo group is missing, or the 6 month follow-up" });
  const ask = el("button", { type: "button", class: "quiet", onclick: async (e) => {
    if (note.value.trim().length < 5) { result.textContent = "Write what is missing first."; return; }
    e.target.disabled = true;
    try {
      await api(`/api/cases/${c.id}/ask_more`, { method: "POST", body: { note: note.value.trim() } });
      result.textContent = "Done. The agents will write to the author for it.";
      setTimeout(() => { if (location.hash === `#/papers/${c.id}`) route(); }, 1500);
    } catch (error) { result.textContent = error.message; e.target.disabled = false; }
  } }, "Ask for the missing part");
  return el("section", { class: "panel ask-more no-print" },
    el("h2", {}, "Is something missing?"),
    el("p", { class: "muted small" }, "If the files do not hold everything you need, say what is missing. The agents write to the author for exactly that and follow up as usual. Emails keep your approval setting for this review."),
    el("label", {}, "What is missing", note),
    el("div", { class: "row actions" }, ask),
    result);
}

// Emails waiting for approval

// Sends some or all waiting emails of a review. ids = null sends all and lets later emails follow the same pattern.
async function sendApproved(reviewId, ids, button, result, after) {
  button.disabled = true;
  try {
    const r = await api(`/api/reviews/${reviewId}/approve`, { method: "POST", body: ids ? { message_ids: ids } : {} });
    const emails = (n) => `${n} ${n === 1 ? "email" : "emails"}`;
    const parts = [ids
      ? `Sent. ${emails(r.sent)} went out.${ids.length > r.sent + (r.blocked || 0) + (r.held || 0) ? " The others still wait for you." : ""}`
      : `Approved. ${emails(r.sent)} sent. Later emails of this review follow the same rules without asking again.`];
    if (r.blocked) parts.push(`${emails(r.blocked)} not sent, because a rule no longer allows it (for example the author said no or the address bounced). The agents look at those papers again.`);
    if (r.held) parts.push(`${emails(r.held)} wait for tomorrow: the limit of ${r.daily_limit} emails a day is reached. Approve again tomorrow.`);
    result.textContent = parts.join(" ");
    setTimeout(after, r.blocked || r.held ? 6000 : 1500);
  } catch (error) { result.textContent = error.message; button.disabled = false; }
}

function approvePanel(reviewId, caseId, { emails, can_send: canSend }) {
  const mine = emails.filter((m) => m.case_id === caseId).map((m) => m.id);
  const others = emails.length - mine.length;
  const result = el("div", { class: "approve-result", role: "status" });
  const again = () => { if (location.hash.startsWith("#/papers/")) route(); };
  const one = el("button", { type: "button", disabled: !canSend || !mine.length,
    onclick: (e) => sendApproved(reviewId, mine, e.target, result, again) }, "Approve and send this email");
  return el("section", { class: "panel approve-here" },
    el("h2", {}, "This email waits for you"),
    el("p", {}, "Read the request below. Nothing is sent until you approve it.",
      others > 0 ? ` ${others} more ${others === 1 ? "email" : "emails"} of this review also wait. Read each one on the Emails page and send them one by one or all together.` : ""),
    canSend ? null : el("p", { class: "notice" }, "Connect your Gmail on the Account page to send it. Until then it stays here as a draft. ",
      el("a", { href: "#/account" }, "Go to Account")),
    el("div", { class: "row actions" }, one,
      others > 0 ? el("a", { class: "button quiet", href: "#/emails" }, `Check all ${emails.length} emails`) : null, result));
}

function checks(body) {
  const me = state.me;
  const review = state.reviews.find((r) => r.id === state.reviewId) || {};
  const has = (v) => Boolean(v) && body.toLowerCase().includes(String(v).toLowerCase());
  return [
    ["Review title", has(review.title)], ...(review.prospero_id ? [["PROSPERO ID", has(review.prospero_id)]] : []),
    ["Your name", has(me.name)], ["Your ORCID", has(me.orcid)], ["Your institution", has(me.institution)],
    ...(me.supervisor ? [["Your supervisor", has(me.supervisor)]] : []), ["Asks for anonymised data only", /anonymi/i.test(body)],
    ["Lets the author opt out", /not contact you again|opt out|no further/i.test(body)], ["No links", !/https?:\/\/|www\./i.test(body)],
  ];
}

async function emailsPage() {
  setChrome("emails");
  const still = current();
  const review = await loadReviews();
  const [{ emails, can_send: canSend }, act] = await Promise.all([
    review ? api(`/api/reviews/${review.id}/pending`) : { emails: [], can_send: false },
    activity(),
  ]);
  if (!still()) return;
  const side = [
    sidePanel("Every email follows these rules",
      el("ul", { class: "rules" },
        el("li", {}, "You read and approve emails one by one, or all at once. After approving all, later ones follow the same pattern."),
        el("li", {}, "Your name, ORCID and institution are in the body, and your supervisor and PROSPERO ID when you gave them."),
        el("li", {}, "No links, so nothing looks like phishing."),
        el("li", {}, "One reminder after 14 days, then a co-author, then the editor once, only when the journal has a data policy."),
        el("li", {}, "An author who says no, or an address that bounces, is never written to again. The code stops it."))),
    capPanel(act),
  ];
  if (!emails.length) {
    show(withSide([head("Emails", "Nothing waits for your approval."),
      emptyState("All clear", "When the agents draft the first request for this review, it appears here for you to read before anything is sent.",
        el("a", { class: "more", href: "#/papers" }, "See every paper and its emails"))], side, "emails"));
    return;
  }
  const result = el("div", { class: "approve-result", role: "status" });
  const again = () => { if (location.hash === "#/emails") route(); };
  // The same button at the top and the bottom, so a long list does not hide it.
  const topResult = el("div", { class: "approve-result", role: "status" });
  const approveAll = (out) => el("button", { type: "button", disabled: !canSend,
    onclick: (e) => sendApproved(review.id, null, e.target, out, again) },
  `Approve and send all ${emails.length}`);
  const approve = approveAll(result);
  show(withSide([
    head("Emails waiting for you", "Read each email the agents wrote. Send them one at a time, or approve all at once and later emails of this review follow the same rules without asking again."),
    canSend ? null : el("p", { class: "notice" }, "Connect your Gmail on the Account page to send these. Until then they stay here as drafts. ",
      el("a", { href: "#/account" }, "Go to Account")),
    emails.length > 1 ? el("div", { class: "row actions" }, approveAll(topResult), topResult) : null,
    emails.map((m) => el("article", { class: "draft" },
      el("div", { class: "paper-letter" },
        el("dl", {}, el("dt", {}, "To"), el("dd", {}, m.to), el("dt", {}, "Subject"), el("dd", {}, m.subject), el("dt", {}, "Paper"), el("dd", {}, m.title || "")),
        el("div", { class: "body" }, m.body)),
      el("ul", { class: "checks", "aria-label": "Checks" }, checks(m.body).map(([label, ok]) =>
        el("li", { class: ok ? "ok" : "miss" }, el("span", { "aria-hidden": "true" }, ok ? "✓" : "✕"), ` ${label}`))),
      (() => {
        const done = el("span", { class: "approve-result", role: "status" });
        return el("div", { class: "row actions" }, el("button", { class: "quiet", type: "button", disabled: !canSend,
          onclick: (e) => sendApproved(review.id, [m.id], e.target, done, again) }, "Approve and send this one"), done);
      })())),
    el("div", { class: "row actions" }, approve, result),
  ], side, "emails"));
}

// PRISMA report

async function reportPage() {
  setChrome("report");
  const still = current();
  const review = await loadReviews();
  const r = review ? await api(`/api/reviews/${review.id}/report`) : {
    totals: { papers: 0, not_asked: 0, data_public: 0, not_eligible: 0, not_read: 0, no_request: 0, requested: 0, replied: 0, data_received: 0, partial: 0, refused: 0, needs_researcher: 0, other_reply: 0, no_response: 0 },
    studies: [], methods_text: "The text for your methods section is written from the record once requests have gone out.",
  };
  const feed = review ? await api(`/api/reviews/${review.id}/events`) : { events: [] };
  const cases = review ? await api(`/api/reviews/${review.id}/cases`) : [];
  if (!still()) return;
  const t = r.totals;
  const open = cases.filter((c) => !["closed", "data_received"].includes(c.state)).length;
  const last = feed.events.at(-1);
  const side = [
    sidePanel("How current is this",
      el("div", { class: "side-stats" },
        stat(last ? when(last.created_at, true) : "none", "last change in the record"),
        stat(open, open === 1 ? "paper still open" : "papers still open")),
      el("p", { class: "side-note" }, open
        ? "Open papers can still change these numbers. The report updates itself as replies arrive."
        : review ? "Every paper is settled. These numbers will not change." : "Numbers appear once requests go out.")),
    sidePanel("Before you use it",
      el("ul", { class: "rules" },
        el("li", {}, "Read the table against the letters on each paper."),
        el("li", {}, "Say in your methods that Research Helper sent the requests."),
        el("li", {}, "The counts, dates and outcomes come only from the log. The grey note under an outcome is the agents' one-line summary of a reply or of the data check, so read it against the email."))),
  ];
  const csv = el("button", { class: "quiet", type: "button", onclick: () => downloadReport(review, r) }, "Download table (CSV)");
  const print = el("button", { class: "quiet", type: "button", onclick: () => window.print() }, "Print or save as PDF");
  const copy = el("button", { class: "quiet", type: "button", onclick: async (e) => {
    try { await navigator.clipboard.writeText(r.methods_text); e.target.textContent = "Copied"; }
    catch { e.target.textContent = "Select the text and copy it"; }
  } }, "Copy text");
  // Drawn like a PRISMA flow diagram: the main path goes down, those who drop out branch to the right.
  const box = (n, label, href, tone = "") => el("a", { class: `pbox ${tone}`, href }, el("strong", {}, n), el("span", {}, label));
  show(withSide([
    head("PRISMA item 9", "Counted from the record of requests and replies, not written by the AI. Check it before you use it.", review ? reviewPicker(review) : null),
    review ? el("div", { class: "row actions no-print" }, csv, print) : null,
    el("section", { class: "pflow", "aria-label": "Request outcomes" },
      el("div", { class: "prow" }, box(t.papers, "papers in the review", "#/papers"),
        box(t.data_public, "data already public, not asked", "#/papers?group=found", "side good")),
      el("div", { class: "prow" }, box(t.papers - t.data_public, "papers without public data", "#/papers"),
        box(t.not_asked - t.data_public, "no data offered, paper unreadable, author unreachable, or not asked yet", "#/papers?group=none", "side")),
      el("div", { class: "prow" }, box(t.requested, "authors were asked for their data", "#/papers"),
        box(t.no_response, "did not respond", "#/papers?show=waiting_reply", "side")),
      el("div", { class: "prow" }, box(t.replied, "authors replied", "#/papers")),
      el("div", { class: "pbranch" },
        box(t.data_received + t.partial, "sent complete or partial data", "#/papers?show=data_received", "good"),
        box(t.refused, "declined", "#/papers?show=closed"),
        box(t.needs_researcher, "need you (an agreement, a protocol or a decision)", "#/papers?show=waiting_researcher"),
        box(t.other_reply, "replied, no decision yet", "#/papers?show=waiting_reply"))),
    el("section", { class: "paper-letter methods" }, el("h2", {}, "For your methods section"), el("p", {}, r.methods_text), review ? copy : null),
    el("div", { class: "table-scroll spaced" }, el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Study"), el("th", {}, "Emails sent"), el("th", {}, "Outcome"), el("th", {}, "Files received (SHA-256)"))),
      el("tbody", {}, r.studies.length ? null : el("tr", {}, el("td", { colspan: 4, class: "muted" }, "No studies yet.")), r.studies.map((s) => el("tr", {},
        el("td", {}, el("a", { href: `#/papers/${s.case_id}` }, s.title || s.doi)),
        el("td", {}, s.emails_sent.map((m) => `${KIND_WORDS[m.kind] || m.kind} ${m.date}`).join(", ") || "none"),
        el("td", {}, s.outcome, s.note ? el("span", { class: "faint block" }, `Agents' note: ${s.note}`) : null),
        el("td", { class: "files-cell" }, s.files.length ? s.files.map((f) => el("div", {},
          el("span", { class: "block" }, f.name), el("code", { class: "hash" }, f.sha256))) : "none")))))),
  ], side, "report"));
}

const KIND_WORDS = { request: "request", reminder: "reminder", coauthor: "co-author", editor: "editor", reply: "follow-up" };

// The study table as a CSV file the researcher can open in Excel or attach to their review records.
function downloadReport(review, r) {
  // A cell that starts like a formula is kept as text, so opening the file in Excel never runs it.
  const cell = (v) => {
    const text = String(v ?? "");
    return `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replaceAll('"', '""')}"`;
  };
  const rows = [["Study", "DOI", "Data route", "Contacts", "Emails sent (Pakistan date)", "Outcome", "Agents' note", "Files received (SHA-256)", "Public data links"]];
  for (const s of r.studies) {
    rows.push([s.title || "", s.doi, s.data_route || "", s.contacts.join("; "),
      s.emails_sent.map((m) => `${KIND_WORDS[m.kind] || m.kind} ${m.date}`).join("; "), s.outcome, s.note || "",
      s.files.map((f) => `${f.name} (${f.sha256})`).join("; "), (s.data_links || []).map((l) => l.url).join("; ")]);
  }
  rows.push([], ["Methods text"], [r.methods_text]);
  const blob = new Blob(["\ufeff" + rows.map((row) => row.map(cell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
  const link = el("a", { href: URL.createObjectURL(blob), download: `prisma-item-9-review-${review.id}.csv` });
  document.body.append(link);
  link.click();
  setTimeout(() => { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
}

// Account

const GMAIL_RESULT = {
  connected: ["ok", "Gmail is connected. Approved emails now go out from your mailbox."],
  cancelled: ["warn", "Gmail was not connected because the Google sign-in was cancelled."],
  missing: ["warn", "Both boxes on the Google screen are needed, one to send and one to read replies. Connect again and tick both."],
  expired: ["warn", "That sign-in link expired. Press Connect Gmail again."],
  failed: ["warn", "Google did not finish the sign-in. Try again in a minute."],
};

function mailboxPanel(act) {
  const status = el("p", { class: "side-note", role: "status" });
  const connect = el("button", { type: "button", onclick: async (e) => {
    e.target.disabled = true;
    try { location.href = (await api("/api/gmail/start", { method: "POST" })).url; }
    catch (error) { status.textContent = error.message; e.target.disabled = false; }
  } }, "Connect Gmail");
  const disconnect = el("button", { type: "button", class: "quiet", onclick: async (e) => {
    e.target.disabled = true;
    try {
      await api("/api/gmail/disconnect", { method: "POST" });
      state.emailConnected = false; state.gmail = null;
      // Drop any "connected" notice from the address before drawing again.
      if (location.hash === "#/account") route(); else location.hash = "#/account";
    } catch (error) { status.textContent = error.message; e.target.disabled = false; }
  } }, "Disconnect");
  return sidePanel("Mailbox",
    el("p", { class: "mail-status" }, el("span", { class: `dot ${state.gmail ? "on" : ""}` }),
      state.gmail ? el("span", {}, "Connected as ", el("strong", {}, state.gmail)) : "Not connected"),
    el("p", { class: "side-note" }, state.gmail
      ? "Approved requests go out from this mailbox. The agents read only the replies to those requests."
      : "Requests go out from your own mailbox, so authors see a real researcher writing. Until it is connected the agents keep drafts and nothing is sent."),
    el("div", { class: "row spaced" }, state.gmail ? disconnect : connect),
    status);
}

async function accountPage(query = "") {
  setChrome("account");
  const still = current();
  const [act, me] = await Promise.all([activity(), api("/api/me")]);
  if (!still()) return;
  state.emailConnected = Boolean(me.email_connected);
  state.gmail = me.gmail;
  const result = GMAIL_RESULT[new URLSearchParams(query).get("gmail")];
  const m = state.me;
  const initials = initialsOf(m.name);
  const side = [
    mailboxPanel(act),
    capPanel(act),
  ];
  show(withSide([
    head("Account", "These details go into every email the agents write for you."),
    result ? el("p", { class: `notice ${result[0]}`, role: "status" }, result[1]) : null,
    profilePanel(m, initials),
    el("div", { class: "row spaced" }, el("button", { class: "quiet", type: "button", onclick: async () => {
      await api("/api/logout", { method: "POST" });
      state.me = null;
      location.hash = "#/login";
      route();
    } }, "Log out")),
    deletePanel(m),
  ], side, "account"));
}

// Deleting the account removes everything at once. Typing the login email first means it never happens by a slip.
function deletePanel(m) {
  const input = el("input", { type: "email", autocomplete: "off", placeholder: m.email, "aria-label": "Type your email to confirm" });
  const result = el("p", { class: "approve-result", role: "status" });
  const button = el("button", { type: "button", class: "danger", disabled: true, onclick: async () => {
    button.disabled = true;
    try {
      await api("/api/me/delete", { method: "POST", body: { confirm_email: input.value } });
      state.me = null;
      state.reviewId = null;
      try { for (const key of ["rh_review_live", "rh_review_sandbox", "rh_mode"]) localStorage.removeItem(key); } catch {}
      setChrome("");
      show(emptyState("Your account is deleted",
        "Your reviews, emails, files, the agents' records, your sandbox and your Gmail connection are gone. Thank you for trying Research Helper.",
        el("a", { class: "more", href: "#/signup" }, "Create a new account")));
    } catch (error) { result.textContent = error.message; button.disabled = false; }
  } }, "Delete my account");
  input.addEventListener("input", () => { button.disabled = input.value.trim().toLowerCase() !== m.email.toLowerCase(); });
  return el("details", { class: "panel danger-zone" },
    el("summary", {}, "Delete my account"),
    el("p", {}, "This deletes everything at once and cannot be undone: your live and sandbox reviews, every email the agents wrote or received, the data files, every agent step on record and your Gmail connection. Google is told to cancel the permission too."),
    el("p", { class: "muted small" }, "Emails already in authors' inboxes stay there. Download your report first if you need it."),
    el("label", {}, `Type ${m.email} to confirm`, input),
    el("div", { class: "row actions" }, button, result));
}

// Account details: shown as a list, with an Edit button that turns it into a form saved on the server.
function profilePanel(m, initials, saved = false) {
  const panel = el("section", { class: "panel profile" });
  const view = () => panel.replaceChildren(
    el("div", { class: "avatar", "aria-hidden": "true" }, initials),
    el("div", {},
      el("dl", {},
        el("dt", {}, "Name"), el("dd", {}, m.name),
        el("dt", {}, "Email"), el("dd", {}, m.email),
        el("dt", {}, "ORCID"), el("dd", {}, el("a", { href: `https://orcid.org/${m.orcid}`, target: "_blank", rel: "noopener" }, m.orcid)),
        el("dt", {}, "Institution"), el("dd", {}, m.institution),
        el("dt", {}, "Supervisor"), el("dd", {}, m.supervisor || "Not given")),
      el("div", { class: "row spaced" },
        el("button", { class: "quiet", type: "button", onclick: edit }, "Edit details"),
        saved ? el("span", { class: "muted small", role: "status" }, "Saved. New emails use these details.") : null)));
  const edit = () => {
    const form = el("form", { class: "stack" },
      el("label", {}, "Name", el("input", { name: "name", required: true, minlength: 2, maxlength: 100, value: m.name, autocomplete: "name" })),
      el("label", {}, "Email", el("input", { value: m.email, disabled: true }),
        el("span", { class: "muted small" }, "Your email is your login, so it cannot be changed here")),
      el("label", {}, "ORCID", el("input", { name: "orcid", required: true, value: m.orcid, placeholder: "0000-0002-1825-0097", pattern: "\\d{4}-\\d{4}-\\d{4}-\\d{3}[\\dX]" })),
      el("label", {}, "Institution", el("input", { name: "institution", required: true, minlength: 2, maxlength: 150, value: m.institution, autocomplete: "organization" })),
      el("label", {}, "Supervisor (optional)", el("input", { name: "supervisor", maxlength: 100, value: m.supervisor || "" })),
      el("p", { class: "muted small" }, "Emails already sent keep the old details. Every new email uses what you save here."),
      el("div", { class: "row" }, el("button", { type: "submit" }, "Save"),
        el("button", { class: "quiet", type: "button", onclick: view }, "Cancel")));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      submitting(form, async (data) => {
        checkOrcid(data.orcid);
        const result = await api("/api/me", { method: "POST", body: data });
        state.me = result.researcher;
        panel.replaceWith(profilePanel(state.me, initialsOf(state.me.name), true));
      });
    });
    panel.replaceChildren(el("div", { class: "avatar", "aria-hidden": "true" }, initials), form);
  };
  view();
  return panel;
}

function initialsOf(name) {
  return name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
}

// About: the whole system in plain words, then a closed card for every page

function aboutPage() {
  setChrome("about");
  const pages = ["dashboard", "new", "papers", "emails", "report", "account", "agents"];
  show(
    head("About Research Helper", "What it does, how it works and what every page and word means"),
    el("section", { class: "about-intro" },
      el("div", { class: "panel" },
        el("h2", {}, "What it is"),
        el("p", {}, "A systematic review needs the data behind every paper it includes"),
        el("p", {}, "Some papers put their data in public, many say it is available on request and some offer nothing. Finding out which is which, then asking every author, waiting and reminding takes weeks, so most review teams never do it"),
        el("p", {}, "Research Helper does that whole part for you. Five AI agents find the papers on your topic, read each data statement and sort every paper by how you can get its data"),
        el("p", {}, "When the data is already public you get the link straight away. When it is offered on request the agents write to the authors from your own email, follow up, replace an address that bounced, ask again for a missing part and check the files that come back. Papers that offer nothing are still counted for your report"),
        el("p", {}, "When an author wants a signed agreement or your protocol, the paper comes to you with a short email, and you answer from the paper's page. You keep the final say on everything")),
      el("div", { class: "panel" },
        el("h2", {}, "What it never does"),
        el("ul", { class: "rules" },
          el("li", {}, "Never sends an email before you approve it. You approve one by one, or once for a whole review; after that the later emails of that review follow the same rules without asking again, and every rule is checked again just before sending"),
          el("li", {}, "Never invents, changes or cleans data"),
          el("li", {}, "Never writes data of its own. Every file and link you get is the original from the author or the repository"),
          el("li", {}, "Never writes to an address it did not find in a paper, a university page or the journal's website"),
          el("li", {}, "Never signs an agreement or sends your protocol for you"),
          el("li", {}, "Never writes again to an author who said no, or to an address that bounced. The code stops it"),
          el("li", {}, "Never presses an author who gave a real reason, like consent or ethics rules, for the rest of the data"),
          el("li", {}, "Never writes to a journal editor without first finding the journal's data policy"),
          el("li", {}, "Never sends more than 40 emails a day")))),
    el("section", { class: "spaced" },
      el("h2", {}, "How it works"),
      el("ol", { class: "how" }, HOW_STEPS.map(([t, d]) => el("li", {}, el("strong", {}, t), el("span", {}, d))))),
    el("section", { class: "spaced" },
      el("h2", {}, "How it keeps you and the authors safe"),
      el("ul", { class: "how safe" }, SAFEGUARDS.map(([t, d]) => el("li", {}, el("strong", {}, t), el("span", {}, d))))),
    el("section", { class: "spaced" },
      el("h2", {}, "Every word explained"),
      el("p", { class: "muted" }, "Every term you will meet on these pages and in the emails, in one place. The box scrolls on its own"),
      el("div", { class: "panel words-box guide-body", tabindex: "0", role: "region", "aria-label": "Every word explained" },
        el("dl", {}, WORDS.map(([t, d]) => [el("dt", {}, t), el("dd", {}, d)])))),
    el("section", { class: "spaced" },
      el("h2", {}, "Every page"),
      el("p", { class: "muted" }, "Open a card to read about a page"),
      aboutCards(pages.map((p) => ({ key: p, title: GUIDES[p].title, body: guideBody(GUIDES[p]) })))),
  );
}

// One card open at a time. The open card takes the whole row below its neighbours, so no gap is left beside it.
function aboutCards(items) {
  // Every card keeps its place. The open card's text appears in one wide panel under the row it sits in.
  const panel = el("div", { class: "side-panel guide about-detail", role: "region" });
  const cards = items.map(({ key, title }) => el("details", { class: "side-panel guide about-card", "data-key": key },
    el("summary", {}, el("span", {}, title), el("span", { class: "chev", "aria-hidden": "true" }))));
  const grid = el("div", { class: "about-cards" }, cards);
  const place = () => {
    const at = cards.findIndex((c) => c.open);
    if (at < 0) { panel.remove(); return; }
    const columns = getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length || 1;
    const rowEnd = Math.min(Math.ceil((at + 1) / columns) * columns, cards.length) - 1;
    panel.replaceChildren(items[at].body);
    panel.setAttribute("aria-label", items[at].title);
    cards[rowEnd].after(panel);
  };
  let saved = null;
  try { saved = localStorage.getItem("rh_about_open"); } catch {}
  cards.forEach((card, i) => {
    card.open = items[i].key === saved;
    card.addEventListener("toggle", () => {
      if (card.open) for (const other of cards) if (other !== card) other.open = false;
      try { localStorage.setItem("rh_about_open", cards.find((c) => c.open)?.dataset.key || ""); } catch {}
      place();
    });
  });
  addEventListener("resize", place);
  requestAnimationFrame(place);
  return grid;
}

// Mode and router

function switchMode(mode) {
  setMode(mode);
  state.reviewId = savedReview();
  if (location.hash === "#/dashboard") route();
  else location.hash = "#/dashboard";
}

async function route() {
  state.seq += 1;
  clearTimeout(state.poll);
  const [path, query = ""] = location.hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  try {
    if (!state.me) return parts[0] === "signup" ? signupPage() : loginPage();
    switch (parts[0]) {
      case "papers": return parts[1] ? await paperPage(Number(parts[1])) : await papersPage(query);
      case "emails": return await emailsPage();
      case "report": return await reportPage();
      case "account": return await accountPage(query);
      case "about": return aboutPage();
      case "new": return await newReviewPage();
      default: return await dashboardPage();
    }
  } catch (error) {
    if (error.status === 401) { state.me = null; return loginPage(); }
    show(head("This page could not load", "Check your connection and try again."), errorText(error));
  }
}

async function start() {
  try {
    const data = await api("/api/me");
    state.me = data.researcher;
    state.emailConnected = Boolean(data.email_connected);
    state.gmail = data.gmail;
    state.reviewId = savedReview();
    if (["", "#/login", "#/signup"].includes(location.hash)) {
      location.hash = "#/dashboard";
      return;
    }
  } catch {
    state.me = null;
  }
  route();
}

document.getElementById("mode-toggle").addEventListener("click", () => switchMode(sandbox() ? "live" : "sandbox"));
document.getElementById("mode-exit").addEventListener("click", () => switchMode("live"));
window.addEventListener("hashchange", route);
start();
