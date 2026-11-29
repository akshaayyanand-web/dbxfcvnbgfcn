# Spec: make Claude the research agent (no API keys, runs locally)

Status: built on branch `claude/research-worker` (29 November 2026), tested end to
end with invented fixtures. Still to do on the laptop: section 10's real research
runs (three demo cases, one real public company, an ambiguous common name).
See HANDOVER.md for what was built and where.

---

You're working on Sanctions+, my sanctions, PEP and beneficial-ownership screening tool. It's a Flask backend with a plain HTML/JS frontend and a JSON API. It uses NetworkX for the ownership graph, ReportLab for PDFs and SQLite for cases, the watchlist and the activity log. Adapters for OpenSanctions and OpenCorporates map records into one shared Node/Edge shape. Seven detectors score the graph. It runs on a built-in demo dataset when it has no keys. It's deployed at sanctions-plus.onrender.com, and /app/?demo=1 has three examples: Falcon Capital, Rishi Sunak and Sanjay Ajay.

Read the codebase first, then build what follows. Don't break the zero-key demo mode or the Render deploy.

## The goal

Add a Claude research worker. There's no Anthropic API key and no paid AI API. You, Claude, in this Claude desktop chat, are the research agent. You use your own web search and fetch tools, the browser and my connected connectors.

The site runs on my laptop and queues research jobs. You pick each job up, research the person or company across the open web, and send back a structured, cited result. The app then merges that result into the same graph, detectors, risk score, compliance briefing and documents it already produces. Everything stays one result, and nothing contradicts anything else.

Reference implementation. I already built this pattern for another app, Reelwright, at `C:\Users\DELL\Desktop\dukkan\studio`. Read these files before you design anything and mirror the pattern in Python/Flask:

- `scripts/worker.mjs`
- `src/app/api/worker/` (all routes)
- `src/lib/generation.ts` (workerStatus, touchWorker, the 24-hour timeout)
- `CLAUDE.md` (the playbook the worker session follows)

## What to build

### 1. Research job queue (SQLite)

Add a `research_jobs` table with these columns:

- id
- case_id
- subject (JSON): name, type (person/company), aliases, date or year of birth, nationality, country, identifiers such as registration or passport-type numbers, and text extracted from any uploaded document
- depth (standard or enhanced)
- status (queued, researching, completed, failed)
- result (JSON)
- error
- timestamps: created, claimed and completed

Jobs still queued after 24 hours fail with "Researcher offline".

### 2. Worker API

Add routes under `/api/worker/`. Each one requires the `X-Worker-Token` header to match `WORKER_TOKEN` in `.env`. Generate the token on first run if it's missing.

| Route | What it does |
| --- | --- |
| `GET jobs` | Lists queued jobs and the current research settings |
| `POST jobs/<id>/claim` | Claims a job |
| `GET jobs/<id>/input` | Returns the uploaded document, if any |
| `POST jobs/<id>/complete` | Sends back the result JSON; validate it against the schema in section 5 |
| `POST jobs/<id>/fail` | Fails the job with a reason |

Every worker call records `worker_last_seen`. The app shows "Claude researcher online" when that was within the last 2 minutes.

### 3. worker.py command-line tool

It reads `WORKER_TOKEN` and the site URL from `.env`, so it works against localhost or the Render deploy. Commands:

- `jobs`
- `wait`: polls until there's a job, prints `NEW RESEARCH JOB <id>`, then exits
- `claim <id>`
- `input <id> <file>`
- `complete <id> <result.json>`
- `fail <id> "<reason>"`

### 4. CLAUDE.md playbook

When I say "start the screener":

1. Run `python worker.py wait` in the background.
2. For each job, follow the research protocol below.
3. Write result.json and validate it.
4. Run complete, then start waiting again.

Research protocol (write this into CLAUDE.md):

**Identity.** Pin down exactly who this is using date of birth, nationality, role and company. List the namesakes you ruled out and why. If you can't separate the subject from a namesake, mark the match "possible, needs human review". Never merge two people.

**Sanctions and watchlists.** Check official sources directly:

- OpenSanctions entity pages
- OFAC SDN search
- UN Security Council consolidated list
- EU financial sanctions
- UK OFSI consolidated list
- UAE Local Terrorist List (Executive Office for Control & Non-Proliferation)

For jurisdictions, check the current FATF grey and black lists.

**PEP.** List the positions held, with dates, and relatives and close associates, using official sources first. Wikipedia and Wikidata are secondary only.

**Ownership and control.**

- Use OpenCorporates pages and public registries such as UK Companies House and public UAE free-zone registers.
- Record directors, shareholders with percentages, registered addresses and parent/subsidiary links, 2 to 4 hops deep.
- Every edge carries the source URL it came from.

**Adverse media.**

- Search in English and Arabic, plus the subject's local language. Combine the name with: fraud, money laundering, bribery, corruption, sanctions, arrested, charged, convicted, investigation, lawsuit, regulator, fine, terrorism, tax evasion.
- Prefer credible outlets and official sources. Remove duplicate stories.
- For each item, record: category, severity, date, outlet, URL, a quote of 25 words or fewer, match confidence, and legal status (allegation, investigation, charge, conviction, acquittal or settled).

**Professional footprint.** Collect only what bears on risk: roles, companies and public business activity. Never collect health, religion, sexual orientation, family details of minors or private home addresses, unless an official registry lists that address as part of an ownership record.

Log every search query and every URL you open.

### 5. Result schema (validate it)

Return one JSON object with these keys:

- `subject_resolution`: { matched_identity, confidence, namesakes_excluded[] }
- `sanctions_hits[]`: { list, entry_name, listed_on, programme, url, match_confidence }
- `pep`: { is_pep, positions[], relatives_close_associates[] }
- `entities[]` and `relationships[]`: in the app's existing Node/Edge shape, plus source_url and source: "claude_research"
- `adverse_media[]`: the fields listed in protocol step 5
- `other_findings[]`
- `sources[]`: { url, title, accessed_at }
- `research_log[]`: the queries you ran
- `limitations[]`: what you couldn't verify
- `summary`: plain English, neutral, 120 words or fewer

### 6. Wiring it into the app

- **Graph.** Merge Claude's entities and relationships into the existing graph through the same entity-resolution step. Records that only look similar stay linked, not merged.
- **Detectors.** Run the same seven detectors over the merged graph. Add an eighth, Adverse media:
  - Conviction for financial crime, terrorism or sanctions evasion: High
  - Charge or investigation: Medium
  - Allegation only: Low
  - Acquittal: none, but list it
- **Score.** The deterministic detectors still produce the 0 to 100 score and the red/orange/green band. Claude adds evidence; it never sets the score.
- **Compliance briefing.** The "Autonomous Compliance Agent" briefing shows Claude's identity reasoning, the evidence with clickable citations, the adverse-media timeline, a draft SAR/STR clearly marked unfiled draft, needs human approval, and the full audit trail (queries and sources).
- **Human review.** Each finding gets Confirm and Dismiss buttons. Record who decided and when in the activity log.
- **Documents.** The PDF report, EDD checklist, MOU draft, goAML export and ZIP bundle all include the confirmed findings and the sources.
- **Adverse-media search.** The existing keyword search stays as the offline option. "Deep research by Claude" sits next to it.

### 7. UI and settings

- Search page: add a Deep research by Claude toggle (standard or enhanced) and a live status: queued, researching, done.
- Header: show a "Claude researcher online/offline" indicator.
- New Connectors settings page:
  - research depth
  - which sources are on
  - languages
  - maximum sources per job
  - how far back to search news (default 10 years)
  - the worker token (show and regenerate)
  - the queue, with a retry button for failed jobs

### 8. Rules for the research (put them in CLAUDE.md and the report footer)

- Every finding is a lead for a human, never a verdict. Don't state or imply guilt. Keep allegations separate from convictions.
- Every claim must cite a URL you actually opened in this job. Never invent sources, quotes or dates. If a page didn't load, say so in limitations.
- When unsure, use "possible match, needs review", not a confident claim.
- SAR/STR drafts are never filed by the app or by you.
- Purpose limitation: collect only what's needed for AML/CFT screening, in line with UAE PDPL and GDPR principles.

### 9. Running it on my laptop

- Add `Start Sanctions+.cmd`. It creates a venv, installs requirements, starts Flask, and opens the browser. *(Done in the cloud session: see the repo root.)*
- My Python is 3.15. If a package has no wheel for it, pin compatible versions, or say so and recommend Python 3.12. *(Done: rapidfuzz pinned to 3.14.6; see HANDOVER.md.)*
- Update the README with the daily steps: start the site, open Claude in this folder, say "start the screener".
- Keep the Render deploy working. Worker mode simply stays idle there unless WORKER_TOKEN is set.

### 10. Test it end to end

- Start the site and the worker.
- Run deep research on the three demo cases and one real public company, and show me the merged graph, the scores and a generated PDF.
- Run a deliberately ambiguous common name, to prove the namesake handling works.
- Report what passed, what failed and what you couldn't verify.

Work in a new git branch, commit in small steps, and don't push or deploy until I say so.
