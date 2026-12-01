# Research Helper

**Available Upon ~~Request~~ Click**

Many research papers say their data is "available upon request". Getting that data means emailing authors, waiting, sending reminders, finding a working address when emails bounce, contacting co-authors and sometimes the journal editor, then keeping a record for the PRISMA report. Most review teams skip it because there is no time.

Live: [rh.faahtech.pk](https://rh.faahtech.pk) (a sandbox test lab is built in) and the live agent view at [rh-agent.faahtech.pk](https://rh-agent.faahtech.pk).

Research Helper hands this work to a team of AI agents. The researcher gives a topic or a list of papers and approves the emails, and the agents do the rest. The agents only ask for data. They never create, change or clean it. What the author sends is what the researcher gets.

## What it does

- **Finds and sorts papers.** The paper finder searches OpenAlex for a topic, or the researcher pastes DOIs. Each paper is read (Europe PMC, PubMed Central, CORE, Unpaywall, Crossref, PubMed) and sorted: data already public (with its link, also from DataCite), data on request, or no data offered.
- **Finds who to ask, with proof.** Addresses come only from a text the agents read: the paper, the author's newer papers, a university page found with Google Search, or the journal's own website. The line where each address appears is kept.
- **Writes and follows up.** Emails go from the researcher's own Gmail after approval (one by one, or once for a whole review): request, one reminder after 14 days, one co-author, then the journal editor once, only when the journal's data policy was found on its website. Every rule is checked again just before an approved email leaves, so a "no" or a bounce that came in meanwhile stops it.
- **Handles every kind of reply.** A bounce closes that address and a newer address or another author is written to straight away. A "no" stops every email for that paper. Out of office waits for the reminder. Partial data is followed up for the missing part, unless the author gives a reason such as consent or ethics rules.
- **Brings the researcher in when needed.** A request for a signed data use agreement or the review protocol, a reply the agents are not sure how to read, or a paper the agents stopped on twice goes to the researcher in code, with a short email. They answer the author from the paper's page with their file, say they answered themselves, or close the request.
- **Asks again when something is missing.** On a paper whose data has arrived, the researcher can name a missing part; the agents ask the same author for exactly that and follow up as usual (never after a "no").
- **Checks the data.** Every file is stored unchanged with a SHA-256 checksum. Every file must be what its name says: a program renamed as data.csv, or a file whose content does not match its type, is refused. The data checker reads CSV, TSV, text tables, Excel (.xlsx, every sheet), Word tables (.docx), JSON and the files inside a zip, compares them with what the paper reports and gives a verdict: complete, partial or needs a look. Files it cannot open (PDF, old Excel .xls, SPSS, Stata, SAS) are kept and handed to the researcher, never guessed.
- **Writes the PRISMA item 9 record.** Counts, dates (Pakistan time), a table of every study and a methods paragraph, built only from the database. The one-line note on some studies is the agents' own summary of a reply or of the data check and is labelled as such. Downloadable as CSV (formula-safe) or printable as PDF.
- **Shows its work.** The live agent view shows every run: the input, the model's thinking summary, each tool call and result, and the decision.

## Safeguards

- Rules live in code, inside the tools: no links, the researcher's name, ORCID, institution, supervisor and PROSPERO ID (each when given; PROSPERO only registers health reviews) in every email, anonymised data only, an opt-out line, no stock machine phrases, at most 40 emails a day, one reminder only after 14 days, one co-author, no email to a bounced or refusing address, no editor without a data policy (whatever kind of email is used), a reply only to a message that was read, and a cap on paper searches (4 in the sandbox, 8 live). Tools that check a count take turns, so parallel calls cannot slip past a rule.
- A run that ends without a decision is tried again in an hour, then handed to the researcher, so a failing paper never loops.
- The agents read only the replies to their own emails. The Gmail token is stored encrypted (AES-GCM).
- Downloads only from public addresses, every redirect checked, 25 MB at most.
- Each researcher's reviews, files and sandbox are kept apart and checked on every request.
- ORCID iDs checked with their check digit (typing mistakes are refused). Sign-up and login behind Cloudflare Turnstile (checked on the server before the password), passwords hashed with Argon2, five wrong passwords lock that sign-in for 15 minutes, sessions last 12 hours in an HttpOnly cookie, security headers (CSP, HSTS, no framing) on every page, and CORS limited to the site's own addresses.
- A researcher can delete their account from the Account page: reviews, emails, files, the agents' records, the sandbox and the Gmail connection go at once, and the Gmail permission is revoked with Google.
- A sandbox test lab: 45 made-up papers in eight fields with made-up authors who reply in every way a real author might. Nobody real is emailed.

## How it is built

Five agents with Google ADK (paper finder, orchestrator, contact finder, correspondence, data checker), each with its own model (Gemini, or OpenAI through the Responses API) and its token use counted. FastAPI and SQLite on a small server behind a Cloudflare Tunnel; the website is a Cloudflare Worker.

## Running it

These steps show how the prototype is set up, so judges can follow the code. Running or hosting it needs written permission (see LICENSE).

Backend (Python 3.14):

```
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
.venv/bin/python -m pytest -q
.venv/bin/uvicorn research_helper.api:app --host 127.0.0.1 --port 8000
```

Fill `.env` from `.env.example` (keys are never put in code). The sandbox needs only a Gemini key; live mode also needs an OpenAlex key, a Google OAuth client for Gmail and `TOKEN_KEY`.

Frontend: `frontend/` is a Cloudflare Worker with static assets (`npx wrangler deploy`). The API address is set in `frontend/public/shared/config.js`.

## Status

Built for the DevFest Pakistan 2026 Buildathon (theme: Agents of Change).

## License

Copyright (c) 2026 FAAH TECH. All rights reserved. The code is public only to be viewed and judged; using, copying or running it needs written permission. See [LICENSE](LICENSE).
