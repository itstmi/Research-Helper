// Plain explanations of every page, used by the "About this page" cards and the About page.
// One idea per line, everyday words, no trailing full stops.
import { el } from "./api.js";

export const GUIDES = {
  dashboard: {
    title: "Dashboard",
    lead: "Your review at a glance and the way into everything else",
    parts: [
      ["The four cards", "Each card counts papers in one situation like emails waiting for you or data ready to download. Click a card to see exactly those papers"],
      ["The coloured bar", "One block for each paper, coloured by where it stands. Point at a block to see the paper and click to open it"],
      ["Recent", "The last ten things that happened in this review with the newest on top"],
      ["Agents at work", "The latest decisions of the five agents. The live agent view shows every step as it happens"],
      ["New review", "Opens the page where you start a review from a topic or from your own list of papers"],
    ],
  },
  new: {
    title: "New review",
    lead: "Start a review from a topic or from the papers you already have",
    parts: [
      ["A topic", "The paper finder searches for papers on it, reads each abstract and adds the ones that fit with a reason. You choose how many it should find"],
      ["A list of papers", "Paste the DOIs of your included papers, one per line. The agents read each one"],
      ["The tick box", "Tick it only if you have read every paper on your list and each one says data is available on request. The agents then trust your reading"],
      ["Review title and PROSPERO ID", "They go into every email so authors can see the request is for a registered review"],
      ["After you start", "You land on the Papers page. It shows the search and the reading as they happen, and each paper moves into its group"],
    ],
  },
  papers: {
    title: "Papers",
    lead: "Every paper in the review, sorted by how you get its data",
    parts: [
      ["Being read", "The agents are still reading these papers and their data statements"],
      ["Data found", "The data is already public in a repository or the paper's supplementary files. Download it from the link and check it yourself. The tool does not open these files"],
      ["Upon request", "The paper says data is available on request, so the agents ask the authors for you"],
      ["No data offered", "The paper neither shares data nor offers it on request. These still count in your PRISMA report"],
      ["Free full text", "A link to a legal free copy of the paper when one exists. Papers without one show no link"],
      ["Data ready", "Every paper whose data you can download now, either public or already sent by the authors"],
      ["Approve the email", "This paper's first email is written and waits for you. Read it on the paper's page or on the Emails page"],
      ["The steps", "Every request moves the same way. First request, then a reminder after 14 days, then a co-author, then the journal editor once, then closed"],
      ["Waiting", "The author has not replied yet"],
      ["Needs you", "The author asked for something only you can give like a signed agreement or your study protocol"],
      ["Next check", "The day the agents look at a paper again. Nothing happens to it before then unless a reply comes in"],
      ["Opening a paper", "Shows the data statement, the links to public data, the email waiting for you, every email sent and received, who was contacted and where their address was found, the files that came in and every decision the agents made"],
    ],
  },
  emails: {
    title: "Emails",
    lead: "Requests the agents wrote and are holding until you read them",
    parts: [
      ["Why you approve", "The first email of a review goes out only after you read it. After that the rest of that review follows the same pattern without asking again"],
      ["Approve and send", "Sends every email of this review that waits for you. The same button is on each paper's page. The 14 day wait for a reply starts when you approve"],
      ["The ticks", "They confirm each email has your name, ORCID, institution and PROSPERO ID, asks only for anonymised data, lets the author say no and has no links"],
      ["Sending", "Emails leave from your own Gmail. Connect it on the Account page and until then they stay here as drafts"],
    ],
  },
  report: {
    title: "Report",
    lead: "The numbers you need for item 9 of PRISMA, counted from the record",
    parts: [
      ["PRISMA", "PRISMA 2020 is the reporting guideline most journals ask systematic reviews to follow. It is a checklist of what a review must tell its readers"],
      ["Item 9", "Asks how data were collected from the studies, including any effort to get or confirm data from the study authors. Asking authors for data is exactly that"],
      ["Reading the flow", "Start at the top with every paper in the review. Each box going down is part of the one above it and the boxes on the right are papers that stopped at that step"],
      ["Data already public", "Papers whose data was found in public. They were not asked and the report says so"],
      ["The bottom row", "What the authors who replied did. Sent data, said no, asked for an agreement or protocol, or replied without deciding yet"],
      ["Methods text", "A paragraph made from the same numbers that you can paste into the Methods section of your paper. Read it first"],
    ],
  },
  account: {
    title: "Account",
    lead: "Who the agents write as and the mailbox they write from",
    parts: [
      ["Your details", "Name, ORCID, institution and supervisor go into every request so authors can see a real researcher is asking"],
      ["Edit details", "Change your name, ORCID, institution or supervisor and press Save. Every new email uses the saved details. Your email is your login and stays the same"],
      ["Mailbox", "Connect Gmail so approved emails go out from your own address. The agents read only the replies to their own requests and you can disconnect any time"],
      ["Daily cap", "No more than 40 emails go out in a day so a university mailbox is never flagged for sending too much"],
    ],
  },
  agents: {
    title: "Live agent view",
    lead: "Every step the agents take, as it happens, with the reason behind it",
    parts: [
      ["The five lamps", "One for each agent. A lamp lights up when that agent does something and the number counts its steps"],
      ["Paper finder", "Searches for papers on your topic, reads the abstracts and adds the ones that fit with a reason for each"],
      ["Orchestrator", "Looks after each paper and decides what happens next"],
      ["Contact finder", "Finds who to write to in the paper, the author's newer papers or their university page, and saves the line where the address was found. An address it cannot show in a text is refused"],
      ["Correspondence", "Writes the emails and reads the replies"],
      ["Data checker", "Opens files that arrive and checks them against what the paper reported without changing anything"],
      ["Filters", "Show one agent at a time. You shows the steps you took yourself like approving an email"],
      ["Sandbox clock", "In the sandbox one button moves time straight to the next thing that will happen, like an author's reply or a reminder that is due. The line beside it says what and when. The button is off while you need to approve an email or when nothing more will happen"],
    ],
  },
};

export const WORDS = [
  ["Systematic review", "A study that gathers every paper on one question and combines their results"],
  ["Meta-analysis", "The part of a review that pools the numbers from many papers. It works best with each study's own data, which is why asking authors matters"],
  ["Topic", "The question of your review in a few words, like zinc for childhood pneumonia. The paper finder searches with it"],
  ["Data available upon request", "A line in a paper saying the authors will share their data if someone asks. Often nobody does because asking takes so long"],
  ["Data statement", "The short section of a paper that says where its data can be found or how to ask for it"],
  ["Public data", "Data already put online by the authors, in a repository like Zenodo, Dryad or Figshare, or in the paper's supplementary files"],
  ["Repository", "A website that keeps research data and gives each dataset a permanent link"],
  ["Dataset", "The file or set of files with the measurements behind a paper, usually a table with one row per person, farm, school or sample"],
  ["Supplementary files", "Extra files published with a paper on the journal's website, sometimes holding the data"],
  ["Anonymised data", "Data with names and anything else that could identify a person taken out. The agents only ever ask for this kind"],
  ["Abstract", "The short summary at the top of a paper. The paper finder reads it to decide if a paper fits your topic"],
  ["Open access", "A paper anyone can read for free"],
  ["Free full text", "A legal free copy of a paper, for example from PubMed Central or a university repository"],
  ["DOI", "Digital Object Identifier, the permanent ID of a paper like 10.12669/pjms.41.4.11718. Put https://doi.org/ in front of it to open the paper"],
  ["PROSPERO", "The international register where systematic reviews are recorded before they start, run by the University of York. Each review gets an ID like CRD420260001234. It shows authors your review is real"],
  ["ORCID", "A free 16 digit ID that belongs to one researcher for life, like 0000-0002-1825-0097. Get yours at orcid.org. Authors can look you up with it and see your real name, papers and institution"],
  ["Institution", "The university, hospital or organisation you work or study at. It goes into every email"],
  ["Supervisor", "The senior researcher who guides your review. Some authors want to know who is responsible for the data. You can leave it empty"],
  ["PRISMA", "PRISMA 2020, the checklist most journals ask systematic reviews to follow when they report what they did"],
  ["Item 9", "The PRISMA item about how data were collected, including asking study authors. The Report page fills it in for you"],
  ["Agent", "A piece of AI that does one job and explains why it chose each step"],
  ["Paper finder", "The agent that searches for papers on your topic and adds the ones that fit"],
  ["Orchestrator", "The agent in charge of each paper who decides the next step and calls the others"],
  ["Contact finder", "The agent that finds who to write to and keeps the line where it found the address"],
  ["Correspondence", "The agent that writes the emails and reads the replies"],
  ["Data checker", "The agent that compares a received file with what the paper reported, without changing it"],
  ["Corresponding author", "The author named in the paper as the one to contact"],
  ["Co-author", "Anyone else who wrote the paper. Asked when the first author does not answer"],
  ["Journal editor", "The person who runs the journal. Written to once, only when the journal has a data policy and nobody else answered"],
  ["Data policy", "A journal's rule that authors must share their data when asked"],
  ["Reminder", "A second, short email to the same author 14 days after the first one"],
  ["Bounce", "An automatic message saying an email address no longer works. The agents then look for a newer address"],
  ["Out of office", "An automatic reply saying the author is away. The agents wait and send the reminder when it is due"],
  ["Data use agreement", "A form some authors want signed before they share data. Only you or your supervisor can sign it"],
  ["Protocol", "The plan of your review. Some authors ask to see it first"],
  ["Approve", "Reading the first email of a review and allowing it to be sent. Nothing leaves your mailbox before that"],
  ["Daily cap", "At most 40 emails a day, so a university mailbox is never flagged for sending too much"],
  ["Checksum", "A fingerprint of a file. If even one letter changes the fingerprint changes so it proves the file was not altered"],
  ["Live", "The real mode. Real papers, real authors and emails from your own Gmail"],
  ["Sandbox", "A test lab with made-up papers in eight fields and made-up authors who reply in every way a real author might. Nobody real is emailed and the clock jumps to the next step so 14 days pass in minutes"],
];

export const STEPS = [
  ["You start a review", "Give a topic and the paper finder searches for papers, or paste your own list of DOIs"],
  ["The agents read each paper", "They find the data statement and sort the paper. Public data goes to Data found with its link, papers that offer data on request go to Upon request and the rest to No data offered"],
  ["They find who to ask", "From the paper, the author's newer papers or their university page, and keep the line where the address appears"],
  ["You read the first email", "Nothing goes out until you approve it on the Emails page or the paper's page"],
  ["They follow up", "A reminder after 14 days, then a co-author, then the journal editor once"],
  ["Replies come in", "Each reply is sorted. Anything unclear or that needs a signature comes to you"],
  ["Files are checked", "Each file gets a checksum when it arrives and the data checker compares it with the paper. Nobody changes the data"],
  ["You get the report", "PRISMA item 9 numbers and a methods paragraph made from the record"],
];

export function guideBody(guide) {
  return el("div", { class: "guide-body", tabindex: "0" },
    el("p", { class: "guide-lead" }, guide.lead),
    el("dl", {}, guide.parts.map(([t, d]) => [el("dt", {}, t), el("dd", {}, d)])));
}

// A card that is closed by default, opens in place and scrolls inside itself.
// Open or closed is remembered for each card.
export function foldCard(key, title, body, extraClass = "") {
  let open = false;
  try { open = localStorage.getItem(`rh_guide_${key}`) === "open"; } catch {}
  const card = el("details", { class: `side-panel guide ${extraClass}`.trim(), open },
    el("summary", {}, el("span", {}, title), el("span", { class: "chev", "aria-hidden": "true" })), body);
  card.addEventListener("toggle", () => { try { localStorage.setItem(`rh_guide_${key}`, card.open ? "open" : "closed"); } catch {} });
  return card;
}

export function guideCard(page) {
  const guide = GUIDES[page];
  return guide ? foldCard(page, "About this page", guideBody(guide)) : null;
}
