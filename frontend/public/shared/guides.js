// Plain explanations of every page, used by the "About this page" cards and the About page.
// One idea per line, everyday words, no trailing full stops.
import { el } from "./api.js";

export const GUIDES = {
  dashboard: {
    title: "Dashboard",
    lead: "Your review at a glance and the way into everything else",
    parts: [
      ["The four cards", "Each card counts papers in one situation: emails waiting for you, authors who have not replied, data ready to download and papers that need you. Click a card to see exactly those papers"],
      ["The coloured bar", "One block for each paper, coloured by where it stands. Striped means part of the data came in and part is missing. Point at a block to see the paper and click to open it"],
      ["Recent", "The last ten things that happened in this review with the newest on top"],
      ["Agents at work", "Which agent worked on which paper, how long it took and why it started. Every step inside each run is in the live agent view"],
      ["Sandbox clock", "Only in the sandbox. Each new sandbox review starts on today's real date and time. One button moves time to the next thing that will happen, like an author's reply or a reminder that is due"],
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
      ["Review title and PROSPERO ID", "The title goes into every email. The PROSPERO ID is optional: give it if your review is registered there, and it goes into every email too so authors can check it. Only reviews with a health outcome can be registered on PROSPERO"],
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
      ["The steps", "Every request moves the same way. First the request, a reminder after 14 days, then a co-author, then the journal editor once when the journal has a data policy, then closed"],
      ["Waiting", "The author has not replied yet"],
      ["Needs you", "The author asked for something only you can give, like a signed data use agreement or your review protocol, or the data checker wants you to look at the files. Open the paper to answer the author with your file from your own Gmail, say you answered them yourself, or close the request. You also get a short email about it"],
      ["Partial data", "Part of the data came in. The agents ask the same author for the missing part, then a co-author and the editor. If the author gives a real reason, like consent or ethics rules, they stop and the reason goes in your report"],
      ["Address no longer works", "The email bounced. That address is never used again and the agents write to a newer address or another author straight away"],
      ["Next check", "The day the agents look at a paper again. Nothing happens to it before then unless a reply comes in"],
      ["Opening a paper", "Shows the data statement, the links to public data, the email waiting for you, every email sent and received, who was contacted and where their address was found, the files that came in with the data checker's verdict and every decision the agents made"],
      ["Something missing", "When the data has arrived but a part is missing, write what it is under \"Is something missing?\" and press Ask for the missing part. The agents write to the author for exactly that and follow up as usual. Not possible after an author said no"],
    ],
  },
  emails: {
    title: "Emails",
    lead: "Requests the agents wrote and are holding until you read them",
    parts: [
      ["Why you approve", "Nothing goes out until you have read it. You decide how much to trust the agents for this review"],
      ["Approve and send this one", "Sends only that email. The other emails still wait for you, and so will the next new one"],
      ["Approve and send all", "Sends every waiting email of this review. After that, later emails of this review follow the same rules without asking again. The 14 day wait for a reply starts when an email is sent"],
      ["Checked again on approval", "Just before an approved email goes out, every rule is checked again. If something changed meanwhile, for example the author said no or the address bounced, it is not sent, shows \"not sent, a rule stopped it\" and the agents look at the paper again"],
      ["The ticks", "They confirm each email has your review title, your name, ORCID and institution (and your supervisor and PROSPERO ID when given), asks only for anonymised data, lets the author say no and has no links"],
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
      ["The bottom row", "What the authors who replied did. Sent complete or partial data, said no, need you (an agreement, a protocol, or a reply the agents could not read for sure), or replied without deciding yet"],
      ["The table", "One row per study with every email and its date, the outcome and a note, such as what part of the data is missing or why an author said no"],
      ["Methods text", "A paragraph made from the same numbers that you can paste into the Methods section of your paper. Read it first"],
      ["Download and print", "Download the table as a CSV file that opens in Excel, with the checksums of every file. Print saves the whole page as a PDF"],
    ],
  },
  account: {
    title: "Account",
    lead: "Who the agents write as and the mailbox they write from",
    parts: [
      ["Your details", "Your name, ORCID and institution, and your supervisor when you give one, go into every request so authors can see a real researcher is asking. The code refuses an email without them. The last digit of an ORCID iD is a check digit, so a mistyped iD is caught when you save it"],
      ["Edit details", "Change your name, ORCID, institution or supervisor and press Save. Every new email uses the saved details. Your email is your login and stays the same"],
      ["Mailbox", "Connect Gmail so approved emails go out from your own address. The agents read only the replies to their own requests and you can disconnect any time. The key Google gives us is stored encrypted"],
      ["Notes to you", "When a paper needs you or data arrives, a short note goes from your Gmail to your own address. Nobody else gets it"],
      ["Daily cap", "No more than 40 emails go out in a day so a university mailbox is never flagged for sending too much"],
      ["Delete my account", "Removes everything at once: your reviews, emails, files, the agents' records, your sandbox and your Gmail connection. Type your email to confirm, so it never happens by mistake. It cannot be undone"],
    ],
  },
  agents: {
    title: "Live agent view",
    lead: "How the agents work, step by step, for anyone who wants to see inside",
    parts: [
      ["The five lamps", "One for each agent. A lamp lights up when that agent takes a step and the number counts its steps"],
      ["A run", "Each card is one run: an agent woken for one paper, or the paper finder searching. It shows why it started, how long it took and how many steps it took"],
      ["Input it was given", "The exact message the agent started with: the paper, the reason it was woken and your details for the emails"],
      ["Thinks", "A short summary of the model's own thinking before it acts, given by the model itself"],
      ["Calls tool", "A tool the agent chose to use and what it passed to it, like reading the paper, saving a contact or sending an email"],
      ["Result", "What the tool answered. Open it to read it. A refused result means the code stopped the agent, for example an email without your ORCID or to an address that bounced"],
      ["Asks the contact finder", "The orchestrator handing a job to a specialist agent. The specialist's own steps follow under its name"],
      ["Decides", "The orchestrator's decision for the paper, the reason and when it will look again"],
      ["Filters", "Show one agent at a time, with only the runs it took part in"],
      ["Paper finder", "Searches for papers on your topic, reads the abstracts and adds the ones that fit with a reason for each"],
      ["Orchestrator", "Looks after each paper and decides what happens next"],
      ["Contact finder", "Finds who to write to in the paper, the author's newer papers, their university page or the journal's own website, and saves the line where the address was found. An address it cannot show in a text is refused"],
      ["Correspondence", "Writes the emails and reads the replies"],
      ["Data checker", "Opens files that arrive and checks them against what the paper reported without changing anything"],
    ],
  },
};

export const WORDS = [
  ["Systematic review", "A study that gathers every paper on one question and combines their results"],
  ["Meta-analysis", "The part of a review that pools the numbers from many papers. It works best with each study's own data, which is why asking authors matters"],
  ["Topic", "The question of your review in a few words, like zinc for childhood pneumonia. The paper finder searches with it"],
  ["Data available upon request", "A line in a paper saying the authors will share their data if someone asks. Often nobody does because asking takes so long"],
  ["Data statement", "The short section of a paper that says where its data can be found or how to ask for it. Also called the data availability statement"],
  ["Public data", "Data already put online by the authors, in a repository like Zenodo, Dryad or Figshare, or in the paper's supplementary files"],
  ["Repository", "A website that keeps research data and gives each dataset a permanent link"],
  ["Dataset", "The file or set of files with the measurements behind a paper, usually a table with one row per person, farm, school or sample"],
  ["Column description", "A short note from the author saying what each column of the data file means, also called a codebook or data dictionary. The agents ask for it and the data checker reads it"],
  ["Supplementary files", "Extra files published with a paper on the journal's website, sometimes holding the data"],
  ["Anonymised data", "Data with names and anything else that could identify a person taken out. The agents only ever ask for this kind"],
  ["Abstract", "The short summary at the top of a paper. The paper finder reads it to decide if a paper fits your topic"],
  ["Open access", "A paper anyone can read for free"],
  ["Free full text", "A legal free copy of a paper, for example from PubMed Central or a university repository"],
  ["DOI", "Digital Object Identifier, the permanent ID of a paper like 10.12669/pjms.41.4.11718. Put https://doi.org/ in front of it to open the paper"],
  ["PROSPERO", "The international register where systematic reviews with a health outcome are recorded before they start, run by the University of York. Free to register"],
  ["PROSPERO ID", "The number your review gets when it is registered on PROSPERO, starting with CRD, like CRD420260001234. Optional here. When you give it, it goes into every email so authors can check your review is registered. PROSPERO only takes reviews with a health outcome"],
  ["ORCID", "A free 16 digit ID that belongs to one researcher for life, like 0000-0002-1825-0097. Get yours at orcid.org. Authors can look you up with it and see your real name, papers and institution"],
  ["Institution", "The university, hospital or organisation you work or study at. It goes into every email"],
  ["Supervisor", "The senior researcher who guides your review. Some authors want to know who is responsible for the data. You can leave it empty"],
  ["PRISMA", "PRISMA 2020, the checklist most journals ask systematic reviews to follow when they report what they did"],
  ["Item 9", "The PRISMA item about how data were collected, including asking study authors. The Report page fills it in for you"],
  ["CSV", "A plain table file that opens in Excel or Google Sheets. The Report page can download its table as one"],
  ["Agent", "A piece of AI that does one job, chooses its own steps and explains why it chose each one"],
  ["Paper finder", "The agent that searches for papers on your topic and adds the ones that fit"],
  ["Orchestrator", "The agent in charge of each paper who decides the next step and calls the others"],
  ["Contact finder", "The agent that finds who to write to and keeps the line where it found the address"],
  ["Correspondence", "The agent that writes the emails and reads the replies"],
  ["Data checker", "The agent that compares the files received with what the paper reported, without changing them"],
  ["Tool", "A small piece of code an agent can use, like reading a paper or sending an email. The rules live inside the tools, so a wrong choice by an agent is stopped by the code"],
  ["Run", "One time an agent is woken to work, with everything it did until it stopped. The live agent view shows each run"],
  ["Thinking summary", "A short note from the AI model about what it was thinking before a step. Shown in the live agent view"],
  ["Corresponding author", "The author named in the paper as the one to contact"],
  ["Co-author", "Anyone else who wrote the paper. Asked when the first author does not answer or their address no longer works"],
  ["Journal editor", "The person or office that runs the journal. Written to once, only when the journal has a data policy and nobody else answered"],
  ["Data policy", "A journal's rule that authors must share their data when asked. The agents find it on the journal's own website before writing to the editor"],
  ["Reminder", "A second, short email to the same author 14 days after the first one"],
  ["Follow-up", "A short reply to an author who sent part of the data, asking for the missing part"],
  ["Bounce", "An automatic message saying an email address no longer works. The code closes that address and the agents look for a newer one or write to another author"],
  ["Out of office", "An automatic reply saying the author is away. The agents wait and send the reminder when it is due"],
  ["Said no", "An author who declined or asked not to be contacted. Nobody on that paper is written to again, and the code enforces it"],
  ["DUA", "Data use agreement, a form some authors want signed before they share data. It usually says the data is only for your review, is not passed on and is deleted later. Only you or your supervisor can sign it, never the agents"],
  ["Protocol", "The written plan of your review, made before the work starts (the one on PROSPERO, if your review is registered there). Some authors ask to see it first. You send it yourself from the paper's page"],
  ["Needs you", "A paper that waits for something only you can do, like signing a DUA, sending your protocol or looking at files that do not match the paper"],
  ["Partial data", "Only part of the data arrived, for example one of two groups. The data checker says exactly what is missing"],
  ["Data check verdict", "What the data checker found: complete (everything the paper reports is there), partial (something is missing) or needs your look (the files cannot be matched to the paper)"],
  ["Approve", "Reading an email and allowing it to be sent. Nothing leaves your mailbox before that"],
  ["Daily cap", "At most 40 emails a day, so a university mailbox is never flagged for sending too much"],
  ["Checksum", "A fingerprint of a file, made with SHA-256. If even one letter changes the fingerprint changes, so it proves the file was not altered after it arrived"],
  ["Evidence line", "The exact line from the paper or web page where an email address was found. Every contact shows one"],
  ["Encrypted", "Scrambled with a secret key so nobody who sees the stored text can use it. Your Gmail connection key is stored this way"],
  ["Live", "The real mode. Real papers, real authors and emails from your own Gmail"],
  ["Sandbox", "A test lab with made-up papers in eight fields and made-up authors who reply in every way a real author might. Nobody real is emailed. Each sandbox review starts on today's date and one button moves time to the next step, so 14 days pass in minutes"],
];

export const STEPS = [
  ["You start a review", "Give a topic and the paper finder searches for papers, or paste your own list of DOIs"],
  ["The agents read each paper", "They find the data statement and sort the paper. Public data goes to Data found with its link, papers that offer data on request go to Upon request and the rest to No data offered"],
  ["They find who to ask", "From the paper, the author's newer papers or their university page, and keep the line where the address appears"],
  ["You read the first email", "Nothing goes out until you approve it, one email at a time or all at once, on the Emails page or the paper's page"],
  ["They follow up", "A reminder after 14 days, then a co-author, then the journal editor once if the journal has a data policy. A bounced address is replaced straight away"],
  ["Replies come in", "Each reply is read and sorted. A no ends the requests for that paper. A request for a signed agreement or your protocol comes to you, with a short email to tell you"],
  ["Files are checked", "Each file gets a checksum when it arrives and the data checker compares all the files with the paper. If part is missing the agents ask for it, unless the author gave a real reason. Nobody changes the data"],
  ["You get the report", "PRISMA item 9 numbers, a table of every study and a methods paragraph made from the record, ready to download"],
];

// What protects the researcher and the authors, all of it enforced in code, not only asked of the AI.
export const SAFEGUARDS = [
  ["Rules in code", "The rules live in the tools the agents use. An email without your details, with a link, to an address that bounced or to an author who said no is refused by the code whatever the AI decides"],
  ["Addresses with proof", "An address is saved only when it is written in a text the agents actually read, and the line where it appears is kept as evidence"],
  ["Your own mailbox", "Emails go from your Gmail. The agents read only the replies to their own emails, nothing else in your mailbox. The key Google gives us is stored encrypted"],
  ["Files kept as they came", "Every file is stored unchanged with a SHA-256 checksum. A file must be what its name says, and programs are never accepted. The data checker only reads; PDF, SPSS, Stata and SAS files are kept for you to open"],
  ["Safe downloads", "Pages and files are opened only from public web addresses, every redirect is checked and nothing larger than 25 MB is taken"],
  ["Only you see your reviews", "Each researcher's reviews, files and sandbox are kept apart and checked on every request. A sign-in expires after 12 hours"],
  ["Every step on record", "Every decision, with its reason, and every step of every agent run is kept and shown in the live agent view. Very long texts are shortened there"],
  ["Yours to delete", "Delete your account on the Account page and everything goes at once, sandbox included, and Google is told to cancel the Gmail permission"],
  ["Right model for each job", "Each agent can use its own AI model, and the tokens each one uses are counted, so the cost of a review is known"],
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
