// Turns raw agent events into plain sentences. Used by the dashboard and the agent view.
const WHO = {
  orchestrator: "Orchestrator",
  paper_finder: "Paper finder",
  contact_finder: "Contact finder",
  correspondence: "Correspondence",
  data_checker: "Data checker",
  scheduler: "Scheduler",
  mailbox: "Mailbox",
  researcher: "You",
};

export const LABELS = {
  data_sent: "data sent",
  partial_data: "partial data",
  refused: "declined",
  bounce: "address bounced",
  dua_required: "asks for a data use agreement",
  protocol_required: "asks for the protocol first",
  out_of_office: "out of office",
  ask_other_author: "points to another author",
  editor_reply: "editor replied",
  other: "other reply",
  cannot_share: "cannot share the data",
};

const ROLES = { corresponding: "corresponding author", coauthor: "co-author", editor: "journal editor" };
const STEP_WORDS = { request: "the request", reminder: "the reminder", coauthor: "a co-author", editor: "the journal editor", closed: "closed" };
const STATE_WORDS = {
  working: "the agents are working on it", waiting_reply: "waiting for a reply", waiting_researcher: "waiting for you",
  data_received: "data received", closed: "closed",
};
const VERDICTS = {
  complete: "Data checked: complete.",
  partial: "Data checked: part of the data is missing.",
  unclear: "Data checked: the files need your look.",
};

// Joined pieces of text each end with a full stop.
const sentence = (t) => (/[.!?]$/.test(t.trim()) ? t.trim() : `${t.trim()}.`);

// The paper a step is about, by title when the page knows it.
function paperName(event, titles) {
  const title = titles && titles[event.case_id];
  if (!title) return event.case_id ? "a paper" : "the review";
  return title.length > 70 ? `${title.slice(0, 69).trimEnd()}…` : title;
}

export function describe(event, titles = {}) {
  const d = event.detail || {};
  const who = WHO[event.agent] || event.agent;
  const base = { who, agent: event.agent, case: event.case_id, at: event.created_at };
  switch (event.action) {
    case "wake":
      return { ...base, icon: "⏰", text: `Woke the orchestrator for ${paperName(event, titles)}.`, why: d.reason ? `Why: ${d.reason}` : null };
    case "search_started":
      return { ...base, icon: "⏰", text: `Started looking for papers on "${d.topic}".` };
    case "searched":
      return { ...base, icon: "📚", text: `Searched for "${d.query}" and got ${d.results} papers${d.page > 1 ? ` (page ${d.page})` : ""}.` };
    case "paper_added":
      return { ...base, icon: "📄", text: `Added ${d.doi} to the review.`, why: d.reason };
    case "search_finished":
      return { ...base, icon: "✅", text: `Finished the search with ${d.papers} paper${d.papers === 1 ? "" : "s"}.`, why: d.summary };
    case "search_failed":
      return { ...base, icon: "⚠️", text: "The paper search stopped.", why: d.reason };
    case "data_route": {
      const text = { found: "Data found in public. Links saved for you.", request: "The paper offers data on request. Asking the authors.",
                     none: "No public data and no offer on request." }[d.route] || `Data route: ${d.route}.`;
      return { ...base, icon: d.route === "found" ? "🗂️" : d.route === "request" ? "📨" : "➖", text, why: d.reason };
    }
    case "author_papers":
      return { ...base, icon: "📚", text: `Looked up newer papers by ${d.author}: ${d.found} found.` };
    case "read_other_paper":
      return { ...base, icon: "📄", text: `Read ${d.doi} for a newer address.`, why: `${d.emails_seen} addresses written in it` };
    case "web_search":
      return { ...base, icon: "🌐", text: `Searched the web for "${d.query}".`, why: `${d.pages} pages found` };
    case "read_web_page":
      return { ...base, icon: "🔗", text: `Read ${d.url}.`, why: `${d.emails_seen} addresses written on it` };
    case "reply_received":
      return { ...base, icon: "📥", text: `A reply arrived for ${paperName(event, titles)}.` };
    case "contact_saved":
      return { ...base, icon: "🔎", text: `Saved ${d.email} as the ${ROLES[d.role] || d.role}.`, why: `Found in the source: "${d.evidence}"` };
    case "policy_saved":
      return { ...base, icon: "📜", text: "Found the journal's data policy on its own website.", why: `"${d.policy}"` };
    case "contact_rejected":
      return { ...base, icon: "🚫", text: `Rejected ${d.email}.`, why: "This address is not written in the source." };
    case "awaiting_approval":
      return { ...base, icon: "📝", text: `Email to ${d.to} is ready and waits for your approval.` };
    case "email_sent":
      return { ...base, icon: "✉️", text: `Sent the ${d.kind} email to ${d.to}.`, why: "Passed every check: trust details present, no links." };
    case "email_blocked":
      return { ...base, icon: "🛑", text: `Blocked an email to ${d.to}.`, why: (d.problems || []).join("; ") };
    case "reply_labelled":
      return { ...base, icon: "🏷️", text: `Reply read: ${LABELS[d.label] || "other reply"}.`,
               why: [d.summary, d.contact_closed ? `${d.contact_closed} will not be written to again` : null,
                     d.sent_to_researcher ? "Passed to you" : null].filter(Boolean).map(sentence).join(" ") };
    case "data_checked":
      // Older checks had only complete true or false.
      return { ...base, icon: "🧪", text: VERDICTS[d.verdict] || (d.complete ? VERDICTS.complete : VERDICTS.partial),
               why: [d.summary, d.missing ? `Missing: ${d.missing}` : null, d.gaps,
                     d.paper_says ? `The paper says: "${d.paper_says}"` : null].filter(Boolean).map(sentence).join(" ") };
    case "decision": {
      // Agents sometimes name a decision like a code word (reminder_sent); show it as words.
      const text = /^[a-z]+(_[a-z]+)+$/.test(d.decision || "")
        ? d.decision.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()) + "." : d.decision;
      const where = d.state ? ` Now: ${STATE_WORDS[d.state] || "working"}.` : "";
      return { ...base, icon: "🧭", text, why: `${d.reason || ""}${where}`.trim() };
    }
    case "next_step":
      // Kept for older reviews, which logged the next step apart from the decision.
      return { ...base, icon: "⏳", text: `Next: ${STEP_WORDS[d.step] || d.step}, ${STATE_WORDS[d.state] || "working"}.`, why: d.reason };
    case "approved_email":
      return { ...base, icon: "✅", text: `Approved the email to ${d.to}.` };
    case "researcher_notified":
      return { ...base, icon: "🔔", text: d.sent ? "Emailed you a short note." : "A note for you (live mode emails it to you).", why: d.subject };
    case "notify_failed":
      return { ...base, icon: "⚠️", text: "Could not email you a note. The paper's page shows it.", why: d.subject };
    case "answered_author":
      return { ...base, icon: "📤", text: `You answered ${d.to}${d.file ? ` and attached ${d.file}` : ""}.` };
    case "handled_myself":
      return { ...base, icon: "✅", text: "You answered the author yourself. The agents wait for their reply.", why: d.note };
    case "closed_by_researcher":
      return { ...base, icon: "🛑", text: "You closed this request.", why: d.note };
    case "asked_for_more":
      return { ...base, icon: "🔁", text: "You asked for a missing part of the data.", why: d.note };
    case "needs_you":
      return { ...base, icon: "🙋", text: `${paperName(event, titles)} now waits for you.`, why: d.why };
    case "retry_later":
      return { ...base, icon: "🔁", text: `The agents stopped without a decision on ${paperName(event, titles)}.`, why: d.reason };
    case "file_skipped":
      return { ...base, icon: "⚠️", text: `A file in the reply was not kept: ${d.name}.`, why: d.reason };
    default:
      return { ...base, icon: "•", text: event.action.replaceAll("_", " ") };
  }
}

// Events worth showing to the researcher in "Recent" (not every internal step).
export const RECENT_ACTIONS = new Set([
  "paper_added", "search_finished", "data_route", "reply_received", "contact_saved", "awaiting_approval", "email_sent",
  "reply_labelled", "data_checked", "approved_email", "decision", "answered_author", "handled_myself", "closed_by_researcher",
  "needs_you", "retry_later", "email_blocked", "asked_for_more",
]);
