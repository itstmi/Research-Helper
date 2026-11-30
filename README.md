# Research Helper

**Available Upon ~~Request~~ Click**

Many research papers say their data is "available upon request". Getting that data means emailing authors, waiting, sending reminders, finding a working address when emails bounce, contacting co-authors and sometimes the journal editor, then keeping a record for the PRISMA report. Most review teams skip it because there is no time.

Research Helper hands this work to a team of AI agents. The researcher gives a topic or a list of papers and approves the emails, and the agents do the rest. The agents only ask for data. They never create, change or clean it. What the author sends is what the researcher gets.

## What it does

- **Finds and sorts papers.** The paper finder searches OpenAlex for a topic, or the researcher pastes DOIs. Each paper is read (Europe PMC, PubMed Central, CORE, Unpaywall, Crossref, PubMed) and sorted: data already public (with its link, also from DataCite), data on request, or no data offered.
- **Finds who to ask, with proof.** Addresses come only from a text the agents read: the paper, the author's newer papers, a university page found with Google Search, or the journal's own website. The line where each address appears is kept.
- **Writes and follows up.** Emails go from the researcher's own Gmail after approval (one by one or all at once): request, one reminder after 14 days, one co-author, then the journal editor once, only when the journal's data policy was found on its website.
- **Handles every kind of reply.** A bounce closes that address and a newer address or another author is written to straight away. A "no" stops every email for that paper. Out of office waits for the reminder. Partial data is followed up for the missing part, unless the author gives a reason such as consent or ethics rules.
- **Brings the researcher in when needed.** A request for a signed data use agreement or the review protocol goes to the researcher with a short email. They answer the author from the paper's page, with their file, from their own Gmail.
- **Checks the data.** Every file is stored unchanged with a SHA-256 checksum. The data checker compares all the files with what the paper reports and gives a verdict: complete, partial or needs a look.
- **Writes the PRISMA item 9 record.** Counts, a table of every study and a methods paragraph, built only from the database, never written by the AI. Downloadable as CSV or printable as PDF.
- **Shows its work.** The live agent view shows every run: the input, the model's thinking summary, each tool call and result, and the decision.

## Safeguards

- Rules live in code, inside the tools: no links, the researcher's ORCID, institution and PROSPERO ID in every email, anonymised data only, an opt-out line, at most 40 emails a day, no email to a bounced or refusing address, no editor without a data policy.
- The agents read only the replies to their own emails. The Gmail token is stored encrypted (AES-GCM).
- Downloads only from public addresses, every redirect checked, 25 MB at most.
- Each researcher's reviews, files and sandbox are kept apart and checked on every request.
- A researcher can delete their account from the Account page: reviews, emails, files, the agents' records, the sandbox and the Gmail connection go at once, and the Gmail permission is revoked with Google.
- A sandbox test lab: 45 made-up papers in eight fields with made-up authors who reply in every way a real author might. Nobody real is emailed.

## How it is built

Five agents with Google ADK (paper finder, orchestrator, contact finder, correspondence, data checker), each with its own model (Gemini, or OpenAI through the Responses API) and its token use counted. FastAPI and SQLite on a small server behind a Cloudflare Tunnel; the website is a Cloudflare Worker.

## Status

Built for the DevFest Pakistan 2026 Buildathon (theme: Agents of Change).
