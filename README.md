# Research Helper

**Available Upon ~~Request~~ Click**

Many research papers say their data is "available upon request". Getting that data means emailing authors, waiting, sending reminders, finding a working address when emails bounce, contacting co-authors and sometimes the journal editor, then keeping a record for the PRISMA report. Most review teams skip it because there is no time.

Research Helper hands this work to a team of AI agents. The researcher gives a topic or a list of papers and approves the emails, and the agents do the rest. The agents only ask for data. They never create, change or clean it. What the author sends is what the researcher gets.

## What it does

- **Finds and sorts papers.** The paper finder searches OpenAlex for a topic, or the researcher pastes DOIs. Each paper is read (Europe PMC, PubMed Central, CORE, Unpaywall, Crossref, PubMed) and sorted: data already public (with its link, also from DataCite), data on request, or no data offered.
- **Finds who to ask, with proof.** Addresses come only from a text the agents read: the paper, the author's newer papers, a university page found with Google Search, or the journal's own website. The line where each address appears is kept.
- **Writes and follows up.** Emails go from the researcher's own Gmail after approval (one by one, or once for a whole review): request, one reminder after 14 days, one co-author, then the journal editor once, only when the journal's data policy was found on its website. Every rule is checked again just before an approved email leaves, so a "no" or a bounce that came in meanwhile stops it.
- **Handles every kind of reply.** A bounce closes that address and a newer address or another author is written to straight away. A "no" stops every email for that paper. Out of office waits for the reminder. Partial data is followed up for the missing part, unless the author gives a reason such as consent or ethics rules.
- **Brings the researcher in when needed.** A request for a signed data use agreement or the review protocol, a reply the agents are not sure how to read, or a paper the agents stopped on twice goes to the researcher in code, with a short email. They answer the author from the paper's page with their file, say they answered themselves, or close the request.
- **Asks again when something is missing.** On a paper whose data has arrived, the researcher can name a missing part; the agents ask the same author for exactly that and follow up as usual (never after a "no").
- **Checks the data.** Every file is stored unchanged with a SHA-256 checksum. Every file must be what its name says: a program renamed as data.csv, or a file whose content does not match its type, is refused. The data checker reads CSV, TSV, text tables, Excel (.xlsx, every sheet), Word tables (.docx), JSON and the files inside a zip, compares them with what the paper reports and gives a verdict: complete, partial or needs a look. Files it cannot open (PDF, old Excel .xls, SPSS, Stata, SAS) are kept and handed to the researcher, never guessed.
- **Writes the PRISMA item 9 record.** Counts, dates in your own time zone, a table of every study and a methods paragraph, built only from the database. The one-line note on some studies is the agents' own summary of a reply or of the data check and is labelled as such. Downloadable as CSV (formula-safe) or printable as PDF.
- **Shows its work.** The live agent view shows every run: the input, the model's thinking summary, each tool call and result, and the decision.

## Safeguards

- Rules live in code, inside the tools: no links, the researcher's name, ORCID, institution, supervisor and PROSPERO ID (each when given; PROSPERO only registers health reviews) in every email, anonymised data only, an opt-out line, no stock machine phrases, at most 40 emails a day, one reminder only after 14 days, one co-author, no email to a bounced or refusing address, no editor without a data policy (whatever kind of email is used), a reply only to a message that was read, and a cap on paper searches (4 in the sandbox, 8 live). Tools that check a count take turns, so parallel calls cannot slip past a rule.
- A run that ends without a decision is tried again in an hour, then handed to the researcher, so a failing paper never loops.
- The agents read only the replies to their own emails. The Gmail token is stored encrypted (AES-GCM).
- Downloads only from public addresses, every redirect checked, 25 MB at most.
- Each researcher's reviews, files and sandbox are kept apart and checked on every request.
- ORCID iDs checked with their check digit (typing mistakes are refused). Sign-up and login behind Cloudflare Turnstile (checked on the server before the password), passwords hashed with Argon2, five wrong passwords lock that sign-in for 15 minutes, sessions last 12 hours in an HttpOnly cookie, security headers (CSP, HSTS, no framing) on every page, and CORS limited to the site's own addresses.
- A researcher can delete their account from the Account page: reviews, emails, files, the agents' records, the sandbox and the Gmail connection go at once, and the Gmail permission is revoked with Google.
- A sandbox test lab: 56 made-up papers in nine fields with made-up authors who reply in every way a real author might. Nobody real is emailed.

## How it is built

Five agents with Google ADK (paper finder, orchestrator, contact finder, correspondence, data checker), each with its own model (Gemini, or OpenAI through the Responses API) and its token use counted. FastAPI and SQLite for the API; the website and the agent view are one Cloudflare Worker with static files.

## Setting it up on your own server

### What you need

- A Linux server with Python 3.14 that can stay on.
- A domain with three addresses, for example `rh.example.com` (website), `rh-agent.example.com` (agent view) and `rh-api.example.com` (API).
- A Cloudflare account for the website (Workers, free plan is enough) and Cloudflare Turnstile for the login check.
- Keys: a Gemini API key (Google AI Studio). For live mode also an OpenAlex API key and a Google Cloud OAuth client with the Gmail API turned on. An OpenAI key only if you set some agents to OpenAI.

### 1. Backend (API)

```
git clone https://github.com/itstmi/Research-Helper.git
cd Research-Helper/backend
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env
.venv/bin/python -m pytest -q
```

Fill `.env` (keys are never put in code):

| Setting | What to put |
|---|---|
| `GEMINI_API_KEYS` | One or more Gemini keys, comma separated. The sandbox needs only this. |
| `MODEL_*` | Model per agent: `gemini:<id>` or `openai:<id>`. Leave them empty to run every agent on `GEMINI_MODEL`. |
| `OPENAI_API_KEY` | Only if an agent is set to `openai:`. |
| `OPENALEX_API_KEY`, `CONTACT_EMAIL` | Paper search and the polite contact for Crossref, Unpaywall and NCBI. `CORE_API_KEY` is optional. |
| `SITE_URL`, `API_URL` | Your website and API addresses. |
| `ALLOWED_ORIGINS` | Your website and agent view addresses, comma separated. |
| `SIGNUP_CODE` | The code people type to create an account. Empty means nobody can sign up. |
| `TURNSTILE_SECRET` | The secret key of your Turnstile widget. Login and sign-up fail without it. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OAuth client of type Web application. Add `API_URL/api/gmail/callback` as its redirect URI. |
| `TOKEN_KEY` | `openssl rand -base64 32`. Encrypts the stored Gmail tokens; keep it safe. |
| `REPORT_UTC_OFFSET_HOURS` | Your time zone offset for report dates. |

Start the API:

```
.venv/bin/uvicorn research_helper.api:app --host 127.0.0.1 --port 8000
```

Keep it running with a systemd service (or any process manager) and put it behind HTTPS at your API address, for example with a Cloudflare Tunnel or a reverse proxy such as Caddy or nginx. The database and files live in `data/` (see `DATA_DIR`); back that folder up.

### 2. Website and agent view

1. In `frontend/public/shared/config.js` set `API`, `SITE`, `AGENT_SITE`, `TURNSTILE_SITEKEY`, `SUPPORT_EMAIL` and `TIMEZONE` to your own values.
2. In `frontend/wrangler.jsonc` set the two `routes` to your website and agent view addresses.
3. Put your own name and contact in `frontend/public/privacy.html` and `frontend/public/terms.html`.
4. Deploy:

```
cd frontend
npx wrangler deploy
```

For a quick local test you can use Cloudflare's Turnstile test keys (site key `1x00000000000000000000AA`, secret `1x0000000000000000000000000000000AA`), which always pass.

### 3. Day to day

- Forgotten password: `.venv/bin/python scripts/reset_password.py <researcher id>` in `backend/`.
- Delete an account by hand: `.venv/bin/python scripts/delete_account.py <researcher id>`.
- Every new account gets its own sandbox, so you can try the whole flow before any real email is sent.

## License

Research Helper is open source under the MIT License, so you are free to use it, change it, run it on your own server, share it with others or build something new on top of it, and that includes using it at work or inside a paid product. All we ask is that you keep the copyright line and the license text with every copy you share, so people can see where it came from.

The software comes as it is with no warranty of any kind and we are not responsible for anything that happens when you run it. Please try the whole flow in the sandbox first and read every email the agents write before you approve it, because those emails go out from your own Gmail to real researchers.

If you build on it or run into a problem we would be glad to hear from you at info@faahtech.pk. The full license text is in [LICENSE](LICENSE).
