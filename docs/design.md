# Design

## Agents

One orchestrator, three specialists and a paper finder, built with Google ADK. All run in one process; the orchestrator calls the specialists through `AgentTool`. The paper finder runs once per topic review, before the cases start. Everything else is plain tools the agents choose to call.

| Agent | Job | Decides |
|---|---|---|
| Paper finder | For a topic review: searches with its own queries, reads titles and abstracts, adds the papers that fit with a reason, stops at the number asked for or when good results run out. | Which queries to run and which papers fit the topic. It can only add DOIs its own searches returned. |
| Orchestrator | Owns each paper's case. Takes the input, reads the paper to find the "upon request" statement, picks the specialist, plans the next step, builds the report from the event log. | Which paper needs work, who handles it, when to wake up next, when to move to reminder, co-author, editor, or close. |
| Contact-finder | Finds the corresponding author's published email (PMC, PubMed, open access PDF), a new address after a bounce (institution page, ORCID), co-authors, the journal editor and the journal's data policy. | Which address is trustworthy. |
| Correspondence | Drafts each email with the trust details, sends it after approval, reads replies and labels them: yes, refusal, partial data, bounce, DUA needed, protocol needed, out of office, ask co-author. | What the reply means and what to answer. DUA and protocol cases go to the researcher. |
| Data-checker | Reads arriving files, stores a checksum, compares the file with what the paper reports and lists gaps. | What is missing. It never edits data. |

## Checking the agents' work

The orchestrator never accepts a specialist result without a check.

- Contact-finder: code confirms the email appears in the source text it came from. Invented addresses are rejected.
- Correspondence: before sending, code confirms the trust details are present, there is no link or attachment, and the recipient is the right person. Low-confidence reply labels go to the researcher.
- Data-checker: checksums and file checks are done in code. The model only reports gaps.
- Every decision is written to the event log with its evidence and shown in the live view.

## Rules enforced in code

Rules live in the tools, not only in prompts, so a wrong agent decision is stopped.

- Contact only published professional addresses.
- Cadence: one request, one reminder after 14 days, then a co-author, then the editor once. No more.
- Daily email limit.
- Each email carries the researcher's name, ORCID and institution (and the PROSPERO ID and supervisor when given), a clear purpose, an opt-out line, and asks only for anonymised data.
- No links or attachments in outgoing mail.
- The researcher approves the first email.
- Data is never changed. Legal papers (DUA) are never signed by an agent. Protocols are only what the researcher supplied.
- The PRISMA report is built only from the event log, and the researcher reviews it.

## Input

1. A topic. The paper finder agent searches OpenAlex with its own queries, reads the abstracts and adds the papers that fit, up to the number the researcher asks for. Every search and every added paper is logged with a reason.
2. A list of papers (DOIs). The orchestrator checks each paper really says data is available upon request.
3. The same list marked by the researcher as "upon request" (they have read the papers). The orchestrator does not close a case because the sentence is missing from the text we could read.

Each case keeps its origin (topic, dois, marked) and the agents read it with the paper.

All research fields are in scope.

## Models per agent

Each agent can run on its own model, set in `.env` as `MODEL_<AGENT>=gemini:<id>` or `openai:<id>`. Gemini stays the
main model (the orchestrator, the paper finder and the contact-finder, which needs Google Search). OpenAI models are
reached through the Responses API with plain HTTP (no LiteLLM: its PyPI package was taken over twice in 2026), and
nothing is stored at OpenAI. Every model call's tokens are counted per agent, so `scripts/run_sandbox.py` prints the
cost of a run and model choices are made from measured numbers.

## Paper sources

Every source is turned into one paper record (title, authors, full text, data statement, and a list of the texts we fetched, each with its address), so the agents see the same shape whatever the field.

| Source | Gives | Fields |
|---|---|---|
| OpenAlex | Paper details, corresponding author flag, topic search | All |
| Crossref | Paper details when OpenAlex has no record | All |
| Europe PMC / PMC | Full text XML with the corresponding email | Biomedical open access |
| CORE | Full text from university and subject repositories | All |
| Unpaywall and CORE discover | Links to legal free PDFs; the PDF is downloaded safely (public hosts only, 25 MB cap, every redirect checked) and read as text | All |
| OpenAlex copy | OpenAlex's own parsed copy (TEI XML) of 50M+ open access papers, also when the publisher blocks downloads. Paid from the daily OpenAlex budget, so tried last | All |
| PubMed | Author affiliations, which often hold an email even for paywalled papers | Biomedical |

Full text is tried in that order (Europe PMC, CORE, free PDF, OpenAlex copy) and stops at the first that works. The data availability statement is read from the XML section, or from the text under its heading in PDFs and repository text. Every attempt and its result is kept with the paper. A contact is only saved when its address appears in one of these texts, and the matching address is kept as evidence.

## Storage

SQLite on the backend server, behind its own module so it can be swapped later.

- `cases`: one row per paper, its state and next wake-up time
- `contacts`: people and addresses with their source
- `messages`: outgoing and incoming email
- `files`: received files with checksums
- `events`: every agent decision with evidence (feeds the live view and the PRISMA report)

## Scheduler

A small loop checks for cases whose wake-up time has passed and wakes the orchestrator. The orchestrator sets the wake-up time itself.

## Sandbox demo

Real authors are never emailed for the demo. Sandbox mode uses test inboxes as fake authors that reply in every expected way (yes, refusal, partial data, bounce, DUA, out of office, "send the protocol first"), and a clock that can be moved forward so the 14-day flow runs in minutes. It ends with the PRISMA report.

The sandbox is a test lab of 56 made-up papers in nine fields (health, AI, agriculture, economics, education, environment, engineering, social science, transport). Every field has papers that offer data on request, one with public data and one that offers none, and each data file has columns that fit its field. A topic search matches titles and fields; a topic that matches nothing still returns two papers from every field with a note, so any topic a judge gives shows a working demo. A DOI list review in the sandbox uses the ten health papers, which cover every reply scenario. The transport papers show the harder replies: an author who points to a data manager not named in the paper, data that was lost, a question before sharing, a promised date, a delay notice that is not a bounce, a machine delivery report, an out of office with a return date, a long reply with our email quoted below it, and a reply with text that tries to give the agents orders.

## Deployment

- Backend (agents, API, SQLite): a local ARM64 server, reached through Cloudflare Tunnel. No open ports.
- Frontend: a Cloudflare Worker on a `faahtech.pk` subdomain, plus a live view of agent decisions behind login.
- Gemini API: several keys tried in order, the paid key last.
- Email: its own module (Gmail first, other providers later).
