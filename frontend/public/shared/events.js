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

const LABELS = {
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
};

export function describe(event) {
  const d = event.detail || {};
  const who = WHO[event.agent] || event.agent;
  const base = { who, agent: event.agent, case: event.case_id, at: event.created_at };
  switch (event.action) {
    case "wake":
      return { ...base, icon: "⏰", text: `Woke up the orchestrator for case ${event.case_id}.`, why: d.reason };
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
      return { ...base, icon: "📥", text: `A reply arrived for case ${event.case_id}.` };
    case "contact_saved":
      return { ...base, icon: "🔎", text: `Saved ${d.email} as ${d.role} author.`, why: `Evidence: "${d.evidence}"` };
    case "contact_rejected":
      return { ...base, icon: "🚫", text: `Rejected ${d.email}.`, why: "This address is not written in the source." };
    case "awaiting_approval":
      return { ...base, icon: "📝", text: `Email to ${d.to} is ready and waits for your approval.` };
    case "email_sent":
      return { ...base, icon: "✉️", text: `Sent the ${d.kind} email to ${d.to}.`, why: "Passed every check: trust details present, no links." };
    case "email_blocked":
      return { ...base, icon: "🛑", text: `Blocked an email to ${d.to}.`, why: (d.problems || []).join("; ") };
    case "reply_labelled":
      return { ...base, icon: "🏷️", text: `Reply read: ${LABELS[d.label] || d.label}.`,
               why: `${d.summary || ""}${d.sent_to_researcher ? " Passed to you." : ""}` };
    case "data_checked":
      return { ...base, icon: "🧪", text: d.complete ? "Data checked: complete." : "Data checked: gaps found.", why: d.gaps };
    case "decision":
      // Agents sometimes name a decision like a code word (reminder_sent); show it as words.
      return { ...base, icon: "🧭", text: /^[a-z]+(_[a-z]+)+$/.test(d.decision || "")
        ? d.decision.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()) + "." : d.decision, why: d.reason };
    case "next_step":
      return { ...base, icon: "⏳", text: `Next step: ${d.step}, ${d.state.replace("_", " ")}.`, why: d.reason };
    case "approved_email":
      return { ...base, icon: "✅", text: `Approved the email to ${d.to}.` };
    default:
      return { ...base, icon: "•", text: event.action.replaceAll("_", " ") };
  }
}

// Events worth showing to the researcher in "Recent" (not every internal step).
export const RECENT_ACTIONS = new Set([
  "paper_added", "search_finished", "data_route", "reply_received", "contact_saved", "awaiting_approval", "email_sent", "reply_labelled", "data_checked", "approved_email", "decision",
]);
