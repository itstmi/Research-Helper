# Design

## Agents

One orchestrator and three specialists, built with Google ADK. All run in one process; the orchestrator calls the specialists through `AgentTool`. Everything else is plain tools the agents choose to call.

| Agent | Job | Decides |
|---|---|---|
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
- Each email carries the PROSPERO ID, ORCID and institution, a clear purpose, an opt-out line, and asks only for anonymised data.
- No links or attachments in outgoing mail.
- The researcher approves the first email.
- Data is never changed. Legal papers (DUA) are never signed by an agent. Protocols are only what the researcher supplied.
- The PRISMA report is built only from the event log, and the researcher reviews it.

## Input

1. A topic (search via OpenAlex).
2. A list of papers (DOIs).
3. A list already marked "upon request" (detection step is skipped).

All research fields are in scope.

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

## Deployment

- Backend (agents, API, SQLite): a local ARM64 server, reached through Cloudflare Tunnel. No open ports.
- Frontend: a Cloudflare Worker on a `faahtech.pk` subdomain, plus a live view of agent decisions behind login.
- Gemini API: several keys tried in order, the paid key last.
- Email: its own module (Gmail first, other providers later).
