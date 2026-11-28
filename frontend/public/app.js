import { api, el, fileUrl, when } from "/shared/api.js";
import { TURNSTILE_SITEKEY } from "/shared/config.js";
import { describe, RECENT_ACTIONS } from "/shared/events.js";
import { getMode, setMode } from "/shared/mode.js";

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
  closed: { text: "closed", tone: "warn" },
};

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
  clearInterval(state.poll);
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

// "About this page": a closed card at the top of the right column. It opens in place and
// scrolls inside itself, so the page never grows. Open or closed is remembered per page.
const GUIDES = {
  dashboard: {
    lead: "Your review at a glance, and the way into everything else.",
    parts: [
      ["The four cards", "Each card counts papers in one situation, such as emails waiting for you or authors who have not replied. Click a card to open exactly those papers."],
      ["The coloured bar", "One block per paper, coloured by where it stands. Hover a block to see the paper, click it to open."],
      ["Recent", "The last ten things that happened in this review, newest first."],
      ["Agents at work", "The latest decisions of the four agents. The live agent view shows every step as it happens."],
      ["New review", "Starts a review. Add the DOIs of papers that say their data is available on request and the agents take it from there."],
    ],
  },
  papers: {
    lead: "Every paper in the review and how far its request has gone.",
    parts: [
      ["The steps", "Each request moves through the same steps. Request first, a reminder after 14 days, then a co-author, then the journal editor once, then closed."],
      ["Filters", "Waiting means the author has not replied yet. Needs you means the author asked for something only you can give, such as a signed agreement."],
      ["Next check", "The date the agents look at a paper again. Nothing happens to a paper before that date unless a reply arrives."],
      ["Open a paper", "Shows every letter sent and received, who was contacted and where their email was found, the files that came in and each decision the agents made."],
    ],
  },
  emails: {
    lead: "Requests the agents wrote and are holding until you read them.",
    parts: [
      ["Why you approve", "The first email of a review goes out only after you read it. Once you approve, later emails of that review follow the same pattern without asking again."],
      ["The checks", "Ticks next to each letter confirm it carries your name, ORCID, institution and PROSPERO ID, asks only for anonymised data, lets the author say no, and has no links."],
      ["Sending", "Emails leave from your own Gmail. Connect it on the Account page. Until then they stay here as drafts."],
    ],
  },
  report: {
    lead: "The numbers you need for item 9 of PRISMA, counted from the record.",
    parts: [
      ["What PRISMA is", "PRISMA 2020 is the reporting guideline most journals ask systematic reviews to follow. It is a checklist of what a review must tell its readers."],
      ["What item 9 asks", "Item 9 asks how data were collected from reports, including any process for obtaining or confirming data from study investigators. Asking authors for data is exactly that."],
      ["Reading the flow", "Start at the top with every paper in the review. Going down, each box is a part of the one above it. Boxes on the right are the papers that stopped at that step, such as authors who never replied."],
      ["The bottom row", "What the authors who replied did. Sent data, declined, asked for an agreement or protocol, or replied without deciding yet."],
      ["The methods text", "A paragraph built from the same numbers, ready to paste into the Methods section of your paper. Read it before you use it."],
    ],
  },
  account: {
    lead: "Who the agents write as, and the mailbox they write from.",
    parts: [
      ["Your details", "Name, ORCID, institution and supervisor go into every request, so authors can check that a real researcher is asking."],
      ["Mailbox", "Connect Gmail so approved emails go out from your own address. The agents read only the replies to their own requests. Disconnect at any time."],
      ["Daily cap", "At most 40 emails go out in a day, so a university mailbox is not flagged for sending too much."],
    ],
  },
};

function guideCard(page) {
  const guide = GUIDES[page];
  if (!guide) return null;
  const key = `rh_guide_${page}`;
  let open = false;
  try { open = localStorage.getItem(key) === "open"; } catch {}
  const card = el("details", { class: "side-panel guide", open },
    el("summary", {}, el("span", {}, "About this page"), el("span", { class: "chev", "aria-hidden": "true" })),
    el("div", { class: "guide-body", tabindex: "0" },
      el("p", { class: "guide-lead" }, guide.lead),
      el("dl", {}, guide.parts.map(([t, d]) => [el("dt", {}, t), el("dd", {}, d)]))));
  card.addEventListener("toggle", () => { try { localStorage.setItem(key, card.open ? "open" : "closed"); } catch {} });
  return card;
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
    title: "Data available upon request? Let the agents ask.",
    text: "Research Helper writes to study authors, follows up, finds another author when an email bounces, checks the files that arrive and keeps the record for your PRISMA report. You approve the first email and every later step is logged.",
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

function loginForm() {
  const password = passwordField("password", "current-password");
  const form = el("form", { class: "stack" },
    el("label", {}, "Email", el("input", { name: "email", type: "email", required: true, autocomplete: "username" })),
    el("label", {}, "Password", password.box),
    el("div", { class: "row" }, el("button", { type: "submit" }, "Log in"), el("a", { href: "#/signup" }, "Create an account")),
  );
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => { await api("/api/login", { method: "POST", body: data }); await start(); });
  });
  return form;
}

function signupForm() {
  const human = el("div", { class: "human-check" });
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
    el("label", {}, "University email", el("input", { name: "email", type: "email", required: true, autocomplete: "email" })),
    el("div", { class: "two" },
      el("label", {}, "ORCID", el("input", { name: "orcid", required: true, placeholder: "0000-0002-1825-0097", pattern: "\\d{4}-\\d{4}-\\d{4}-\\d{3}[\\dX]" })),
      el("label", {}, "Institution", el("input", { name: "institution", required: true }))),
    el("div", { class: "two" },
      el("label", {}, "Supervisor (optional)", el("input", { name: "supervisor" })),
      el("label", {}, "Access code", el("input", { name: "access_code", required: true, autocomplete: "off", placeholder: "From the team" }))),
    human,
    el("div", { class: "row" }, el("button", { type: "submit" }, "Create account"), el("a", { href: "#/login" }, "I already have an account")),
  );
  let widget = null;
  const renderCheck = () => {
    if (!human.isConnected) return;
    if (window.turnstile) widget = window.turnstile.render(human, { sitekey: TURNSTILE_SITEKEY, theme: "dark" });
    else setTimeout(renderCheck, 300);
  };
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => {
      data.turnstile_token = window.turnstile && widget !== null ? window.turnstile.getResponse(widget) : "";
      if (!data.turnstile_token) throw new Error("Please complete the human check first.");
      try {
        await api("/api/signup", { method: "POST", body: data });
      } finally {
        if (window.turnstile && widget !== null) window.turnstile.reset(widget);
      }
      await start();
    });
  });
  form.renderCheck = renderCheck;
  return form;
}

function authPage(side) {
  setChrome("");
  const existing = view.querySelector(".auth");
  if (existing) return flipTo(existing, side);

  const art = document.getElementById("art").content.cloneNode(true);
  const story = el("div", { class: "story" }, el("h1", {}), el("p", {}));
  const signup = signupForm();
  const front = el("div", { class: "face front" },
    el("h2", {}, "Log in"), el("p", { class: "lead" }, "Pick up where your agents left off."), loginForm());
  const back = el("div", { class: "face back" },
    el("h2", {}, "Create your account"), el("p", { class: "lead" }, "Takes a minute. Use your university email."), signup);
  const go = (target) => () => { location.hash = `#/${target}`; };
  const switcher = el("div", { class: "switcher", role: "group", "aria-label": "Log in or sign up" },
    el("button", { type: "button", "data-side": "login", onclick: go("login") }, "Log in"),
    el("button", { type: "button", "data-side": "signup", onclick: go("signup") }, "Sign up"));
  const page = el("section", { class: "auth" },
    el("div", { class: "auth-side" }, story, el("div", { class: "art" }, art)),
    el("div", { class: "auth-card" }, switcher, el("div", { class: "flip" }, el("div", { class: "flip-inner" }, front, back))));
  show(page);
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

function newReviewDialog() {
  const fields = [
    el("label", {}, "Review title", el("input", { name: "title", required: true, minlength: 5, placeholder: "Vitamin D and treatment outcomes in pulmonary TB" })),
    el("label", {}, "PROSPERO ID", el("input", { name: "prospero_id", required: true, placeholder: "CRD420260001234", pattern: "CRD\\d{8,14}" })),
  ];
  if (!sandbox()) {
    fields.push(el("label", {}, "DOIs of the included papers, one per line (up to 20)",
      el("textarea", { name: "dois", required: true, rows: 5, placeholder: "10.12669/pjms.41.4.11718" })));
  }
  const dialog = el("dialog", { class: "sheet", "aria-labelledby": "new-review-title" });
  const close = () => { dialog.close(); dialog.remove(); };
  const form = el("form", { class: "stack" }, fields,
    el("div", { class: "row" },
      el("button", { type: "submit" }, "Start review"),
      el("button", { type: "button", class: "quiet", onclick: close }, "Cancel")));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submitting(form, async (data) => {
      const body = { title: data.title, prospero_id: data.prospero_id };
      if (!sandbox()) body.dois = data.dois.split(/\s+/).filter(Boolean);
      const review = await api("/api/reviews", { method: "POST", body });
      rememberReview(review.id);
      close();
      if (location.hash === "#/dashboard") route(); else location.hash = "#/dashboard";
    });
  });
  dialog.append(
    el("h2", { id: "new-review-title" }, sandbox() ? "New sandbox review" : "New review"),
    el("p", { class: "muted" }, sandbox()
      ? "Eight made-up papers and authors, each answering in a different way. Nobody real is emailed."
      : "Add the papers that say their data is available on request. The agents read each paper, find who to ask and draft the first email for you to approve."),
    form);
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
  document.body.append(dialog);
  dialog.showModal();
}

function headTools(review) {
  return el("div", { class: "head-tools" },
    review ? reviewPicker(review) : null,
    el("button", { type: "button", class: "quiet", onclick: newReviewDialog }, "New review"));
}

// Dashboard

function progressStrip(cases) {
  const order = ["data_received", "waiting_researcher", "waiting_reply", "working", "new", "closed"];
  const sorted = [...cases].sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state));
  const counts = order.map((s) => [s, cases.filter((c) => c.state === s).length]).filter(([, n]) => n);
  return el("section", { class: "strip-wrap", "aria-label": "Where every paper stands" },
    el("div", { class: "strip" }, sorted.map((c) => el("a", {
      class: `seg s-${c.state}`, href: `#/papers/${c.id}`, title: `${c.title || c.doi}: ${STATES[c.state]?.text || c.state}`,
      "aria-label": `${c.title || c.doi}, ${STATES[c.state]?.text || c.state}`,
    }))),
    el("ul", { class: "legend" }, counts.map(([s, n]) => el("li", {}, el("span", { class: `dot s-${s}` }), `${n} ${STATES[s].text}`))));
}

function card(n, what, go, href, lit = false) {
  return el("a", { class: `card${lit ? " lit" : ""}`, href },
    el("span", { class: "n" }, n), el("span", { class: "what" }, what), go ? el("span", { class: "go" }, go) : null);
}

function feedLine(e) {
  const d = describe(e);
  return el("div", { class: "line" }, el("span", { class: "icon", "aria-hidden": "true" }, d.icon),
    el("div", {}, el("span", { class: "who" }, d.who), d.text, d.why ? el("span", { class: "why" }, d.why) : null));
}

function sandboxClock(clock, busy, onMoved) {
  const status = el("span", { class: busy ? "busy" : "" }, busy ? "Agents are working on the last step…" : "Move the clock to see what happens next.");
  const move = (hours, text) => el("button", {
    class: "quiet", type: "button", disabled: busy,
    onclick: async (e) => {
      e.target.disabled = true;
      try { await api(`/api/reviews/${state.reviewId}/advance`, { method: "POST", body: { hours } }); }
      catch (error) { status.textContent = error.message; }
      onMoved();
    },
  }, text);
  return el("section", { class: "clock", "aria-label": "Sandbox clock" },
    el("div", {}, el("span", { class: "label" }, "Sandbox date"), el("strong", {}, when(clock, true))),
    status,
    el("div", { class: "row" }, move(24, "+1 day"), move(24 * 7, "+1 week"), move(24 * 14, "+2 weeks")));
}

async function dashboardPage() {
  setChrome("dashboard");
  const still = current();
  const review = await loadReviews();
  const [cases, pending, feed] = review
    ? await Promise.all([
        api(`/api/reviews/${review.id}/cases`),
        api(`/api/reviews/${review.id}/pending`),
        api(`/api/reviews/${review.id}/events`),
      ])
    : [[], { emails: [] }, { events: [], busy: false, clock: null }];
  if (!still()) return;
  const count = (s) => cases.filter((c) => c.state === s).length;
  const waiting = pending.emails.length;

  const recent = feed.events.filter((e) => RECENT_ACTIONS.has(e.action)).slice(-10).reverse();
  const agentLink = `https://rh-agent.faahtech.pk/?mode=${getMode()}${review ? `&review=${review.id}` : ""}`;

  show(
    head(`${greeting()}, ${firstName()}`,
      review ? `${review.title}, PROSPERO ${review.prospero_id}, ${cases.length} papers` : "No review yet. The numbers below fill in once you start one.",
      headTools(review)),
    cases.length ? progressStrip(cases) : null,
    el("section", { class: "cards", "aria-label": "Summary" },
      card(waiting, waiting === 1 ? "email waits for your approval" : "emails wait for your approval", waiting ? "Read and approve" : "Nothing to approve", "#/emails", waiting > 0),
      card(count("waiting_reply"), "authors have not replied yet", "See who and since when", "#/papers?show=waiting_reply"),
      card(count("data_received"), "datasets received and checked", "Open the papers", "#/papers?show=data_received"),
      card(count("waiting_researcher"), "requests need your action", "See what is asked", "#/papers?show=waiting_researcher", count("waiting_researcher") > 0)),
    sandbox() && review ? sandboxClock(feed.clock, feed.busy, dashboardPage) : null,
    el("div", { class: "split" },
      el("section", {}, el("h2", {}, "Recent"),
        recent.length
          ? el("ol", { class: "timeline" }, recent.map((e) => {
              const d = describe(e);
              return el("li", {}, el("time", { datetime: e.created_at }, when(e.created_at, true)),
                el("a", { href: `#/papers/${e.case_id}` }, el("span", { "aria-hidden": "true" }, d.icon), " ", d.text));
            }))
          : el("p", { class: "muted" }, review ? "Nothing yet. The agents are reading the papers." : "Nothing yet.")),
      el("section", { class: "dash-side" }, guideCard("dashboard"), el("h2", {}, "Agents at work"),
        feed.events.length
          ? el("div", { class: "feed" }, feed.events.slice(-4).reverse().map(feedLine))
          : el("p", { class: "muted" }, "The agents are idle until there are papers to work on."),
        el("a", { class: "more", href: agentLink, target: "_blank", rel: "noopener" }, "Open the live agent view"))),
  );
  if (feed.busy) state.poll = setInterval(dashboardPage, 4000);
}

// Papers

function stepTracker(step, small = false) {
  const at = STEPS.findIndex(([s]) => s === step);
  return el("ol", { class: `steps${small ? " small" : ""}`, "aria-label": `Step: ${step}` },
    STEPS.map(([s, label], i) => el("li", { class: i < at ? "done" : i === at ? "now" : "" }, el("span", {}, label))));
}

async function papersPage(query) {
  setChrome("papers");
  const still = current();
  const review = await loadReviews();
  const filter = new URLSearchParams(query).get("show");
  const [all, feed] = review
    ? await Promise.all([api(`/api/reviews/${review.id}/cases`), api(`/api/reviews/${review.id}/events`)])
    : [[], { events: [] }];
  if (!still()) return;
  const wakes = all.map((c) => c.next_wake_at).filter(Boolean).sort();
  const side = [
    sidePanel("Agents just now",
      feed.events.length
        ? el("div", { class: "feed" }, feed.events.slice(-5).reverse().map(feedLine))
        : el("p", { class: "side-note" }, "Nothing has happened yet.")),
    sidePanel("Next check",
      wakes.length
        ? el("p", { class: "side-big" }, when(wakes[0], true))
        : el("p", { class: "side-note" }, "No paper is waiting on a date."),
      el("p", { class: "side-note" }, "The orchestrator wakes each paper on its date to send a reminder or move to the next author.")),
  ];
  const cases = all.filter((c) => !filter || c.state === filter);
  const chips = [[null, "All"], ["waiting_reply", "Waiting"], ["waiting_researcher", "Needs you"], ["data_received", "Data received"], ["closed", "Closed"]];
  show(withSide([
    head("Papers", review ? `${review.title}: every paper and where it stands.` : "Every paper of your review and where it stands.", review ? reviewPicker(review) : null),
    el("nav", { class: "chips", "aria-label": "Filter papers" }, chips.map(([s, label]) => el("a", {
      href: s ? `#/papers?show=${s}` : "#/papers", class: (s || null) === filter ? "on" : "",
    }, `${label} ${s ? all.filter((c) => c.state === s).length : all.length}`))),
    cases.length
      ? el("ul", { class: "papers" }, cases.map((c) => el("li", {},
          el("a", { href: `#/papers/${c.id}` },
            el("div", { class: "title" }, el("strong", {}, c.title || "Reading the paper…"), el("span", { class: "doi" }, c.doi)),
            stepTracker(c.step, true),
            el("div", { class: "meta" }, pill(c.state), c.next_wake_at ? el("span", { class: "faint" }, `next check ${when(c.next_wake_at, true)}`) : null)))))
      : emptyState("No papers here", review ? "Pick another filter to see the rest." : "Papers show up here once a review is started from the dashboard."),
  ], side, "papers"));
}

function letter(m) {
  const out = m.direction === "out";
  const label = out ? { request: "Request", reminder: "Reminder", coauthor: "To co-author", editor: "To editor", reply: "Reply" }[m.kind] || "Sent" : "Received";
  return el("article", { class: `letter ${out ? "out" : "in"}` },
    el("header", {}, el("span", { class: "kind" }, label),
      m.label ? el("span", { class: "pill" }, m.label.replaceAll("_", " ")) : null,
      m.status === "awaiting_approval" ? el("span", { class: "pill lamp" }, "waits for approval") : null,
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
  show(
    el("p", { class: "back" }, el("a", { href: "#/papers" }, "All papers")),
    head(c.title || "Reading the paper…", null),
    el("div", { class: "paper-meta" }, pill(c.state),
      el("a", { href: `https://doi.org/${c.doi}`, target: "_blank", rel: "noopener" }, c.doi),
      c.next_wake_at ? el("span", { class: "faint" }, `next check ${when(c.next_wake_at, true)}`) : null),
    c.statement ? el("blockquote", { class: "statement" }, c.statement) : null,
    stepTracker(c.step),
    el("div", { class: "detail" },
      el("section", { class: "thread", "aria-label": "Correspondence" }, el("h2", {}, "Correspondence"),
        data.messages.length ? data.messages.map(letter) : el("p", { class: "muted" }, "No emails yet. The agents are finding who to ask.")),
      el("aside", {},
        el("section", { class: "panel" }, el("h2", {}, "Who we contact"),
          data.contacts.length
            ? el("ul", { class: "contacts" }, data.contacts.map((p) => el("li", {},
                el("strong", {}, p.name || p.email), el("span", { class: "pill" }, p.role), el("span", { class: "email" }, p.email),
                el("span", { class: "evidence" }, `Found in the source: "${p.source_excerpt}"`))))
            : el("p", { class: "muted" }, "No contact saved yet.")),
        el("section", { class: "panel" }, el("h2", {}, "Data files"),
          data.files.length
            ? el("ul", { class: "files" }, data.files.map((f) => el("li", {},
                el("a", { href: fileUrl(f.id) }, f.filename),
                el("span", { class: "faint" }, `${(f.size / 1024).toFixed(1)} KB, received ${when(f.created_at, true)}`),
                el("code", { title: f.sha256 }, `SHA-256 ${f.sha256.slice(0, 20)}…`))))
            : el("p", { class: "muted" }, "Nothing received yet.")),
        el("section", { class: "panel" }, el("h2", {}, "Decisions"),
          el("div", { class: "feed" }, data.events.slice().reverse().map(feedLine))))),
  );
}

// Emails waiting for approval

function checks(body) {
  const me = state.me;
  const review = state.reviews.find((r) => r.id === state.reviewId) || {};
  const has = (v) => Boolean(v) && body.toLowerCase().includes(String(v).toLowerCase());
  return [
    ["Review title", has(review.title)], ["PROSPERO ID", has(review.prospero_id)], ["Your ORCID", has(me.orcid)],
    ["Your institution", has(me.institution)], ["Asks for anonymised data only", /anonymi/i.test(body)],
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
        el("li", {}, "You approve the first email of a review. Later ones follow the same pattern."),
        el("li", {}, "Your name, ORCID, institution and PROSPERO ID are in the body."),
        el("li", {}, "No links, so nothing looks like phishing."),
        el("li", {}, "One reminder after 14 days, then a co-author, then the editor once."),
        el("li", {}, "Every author can say no and is never written to again."))),
    capPanel(act),
  ];
  if (!emails.length) {
    show(withSide([head("Emails", "Nothing waits for your approval."),
      emptyState("All clear", "When the agents draft the first request for this review, it appears here for you to read before anything is sent.",
        el("a", { class: "more", href: "#/papers" }, "See every paper and its emails"))], side, "emails"));
    return;
  }
  const result = el("div", { class: "approve-result", role: "status" });
  const approve = el("button", { type: "button", disabled: !canSend, onclick: async (e) => {
    e.target.disabled = true;
    try {
      const r = await api(`/api/reviews/${review.id}/approve`, { method: "POST" });
      result.textContent = `Approved. ${r.sent} ${r.sent === 1 ? "email" : "emails"} sent. Later emails follow the same rules without asking again.`;
    } catch (error) { result.textContent = error.message; e.target.disabled = false; }
  } }, `Approve and send ${emails.length} ${emails.length === 1 ? "email" : "emails"}`);
  show(withSide([
    head("Emails waiting for you", "Read the request the agents wrote. Once you approve it, they send it and follow the same rules for every later email."),
    canSend ? null : el("p", { class: "notice" }, "Connect your Gmail on the Account page to send these. Until then they stay here as drafts. ",
      el("a", { href: "#/account" }, "Go to Account")),
    emails.map((m) => el("article", { class: "draft" },
      el("div", { class: "paper-letter" },
        el("dl", {}, el("dt", {}, "To"), el("dd", {}, m.to), el("dt", {}, "Subject"), el("dd", {}, m.subject), el("dt", {}, "Paper"), el("dd", {}, m.title || "")),
        el("div", { class: "body" }, m.body)),
      el("ul", { class: "checks", "aria-label": "Checks" }, checks(m.body).map(([label, ok]) =>
        el("li", { class: ok ? "ok" : "miss" }, el("span", { "aria-hidden": "true" }, ok ? "✓" : "✕"), ` ${label}`))))),
    el("div", { class: "row actions" }, approve, result),
  ], side, "emails"));
}

// PRISMA report

async function reportPage() {
  setChrome("report");
  const still = current();
  const review = await loadReviews();
  const r = review ? await api(`/api/reviews/${review.id}/report`) : {
    totals: { papers: 0, not_asked: 0, requested: 0, replied: 0, data_received: 0, partial: 0, refused: 0, needs_researcher: 0, other_reply: 0, no_response: 0 },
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
        el("li", {}, "Nothing here was written by the AI. It is counted from the log."))),
  ];
  const copy = el("button", { class: "quiet", type: "button", onclick: async (e) => {
    try { await navigator.clipboard.writeText(r.methods_text); e.target.textContent = "Copied"; }
    catch { e.target.textContent = "Select the text and copy it"; }
  } }, "Copy text");
  // Drawn like a PRISMA flow diagram: the main path goes down, those who drop out branch to the right.
  const box = (n, label, href, tone = "") => el("a", { class: `pbox ${tone}`, href }, el("strong", {}, n), el("span", {}, label));
  show(withSide([
    head("PRISMA item 9", "Built only from the record of requests and replies, never written by the AI. Check it before you use it.", review ? reviewPicker(review) : null),
    el("section", { class: "pflow", "aria-label": "Request outcomes" },
      el("div", { class: "prow" }, box(t.papers, "papers in the review", "#/papers"),
        box(t.not_asked, "not asked yet, or no data statement", "#/papers", "side")),
      el("div", { class: "prow" }, box(t.requested, "authors were asked for their data", "#/papers"),
        box(t.no_response, "did not respond", "#/papers?show=waiting_reply", "side")),
      el("div", { class: "prow" }, box(t.replied, "authors replied", "#/papers")),
      el("div", { class: "pbranch" },
        box(t.data_received + t.partial, "sent complete or partial data", "#/papers?show=data_received", "good"),
        box(t.refused, "declined", "#/papers?show=closed"),
        box(t.needs_researcher, "asked for an agreement or protocol", "#/papers?show=waiting_researcher"),
        box(t.other_reply, "replied, no decision yet", "#/papers?show=waiting_reply"))),
    el("section", { class: "paper-letter methods" }, el("h2", {}, "For your methods section"), el("p", {}, r.methods_text), review ? copy : null),
    el("table", { class: "spaced" },
      el("thead", {}, el("tr", {}, el("th", {}, "Study"), el("th", {}, "Emails sent"), el("th", {}, "Outcome"))),
      el("tbody", {}, r.studies.length ? null : el("tr", {}, el("td", { colspan: 3, class: "muted" }, "No studies yet.")), r.studies.map((s) => el("tr", {},
        el("td", {}, el("a", { href: `#/papers/${s.case_id}` }, s.title || s.doi)),
        el("td", {}, s.emails_sent.map((m) => `${m.kind} ${m.date}`).join(", ") || "none"),
        el("td", {}, s.outcome))))),
  ], side, "report"));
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
      route();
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
  const initials = m.name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  const side = [
    mailboxPanel(act),
    capPanel(act),
  ];
  show(withSide([
    head("Account", "These details go into every email the agents write for you."),
    result ? el("p", { class: `notice ${result[0]}`, role: "status" }, result[1]) : null,
    el("section", { class: "panel profile" },
      el("div", { class: "avatar", "aria-hidden": "true" }, initials),
      el("dl", {},
        el("dt", {}, "Name"), el("dd", {}, m.name),
        el("dt", {}, "Email"), el("dd", {}, m.email),
        el("dt", {}, "ORCID"), el("dd", {}, el("a", { href: `https://orcid.org/${m.orcid}`, target: "_blank", rel: "noopener" }, m.orcid)),
        el("dt", {}, "Institution"), el("dd", {}, m.institution),
        el("dt", {}, "Supervisor"), el("dd", {}, m.supervisor || "Not given"))),
    el("div", { class: "row spaced" }, el("button", { class: "quiet", type: "button", onclick: async () => {
      await api("/api/logout", { method: "POST" });
      state.me = null;
      location.hash = "#/login";
      route();
    } }, "Log out")),
  ], side, "account"));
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
  clearInterval(state.poll);
  const [path, query = ""] = location.hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  try {
    if (!state.me) return parts[0] === "signup" ? signupPage() : loginPage();
    switch (parts[0]) {
      case "papers": return parts[1] ? await paperPage(Number(parts[1])) : await papersPage(query);
      case "emails": return await emailsPage();
      case "report": return await reportPage();
      case "account": return await accountPage(query);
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
