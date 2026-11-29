# Execution plan

| Phase | Implemented | Verification or release gate |
| --- | --- | --- |
| Foundation | Next.js, FastAPI, paper design tokens, Supabase Auth, hosted RLS migration, SQLite development mode | Enable Google provider and verify live sign-in and auth templates |
| Ingestion and scoring | Signature validation, bounded PDF/DOCX parser, OCR fallback, deterministic evidence and estimates | Local scanned-PDF OCR passed. Verify the optional semantic model and container OCR in deployment |
| Reports | Score spread, detailed evidence, ATS X-Ray, multiple target descriptions | One Figma frame retrieved. Nine are blocked by Starter plan MCP limits |
| Revision | Four modes, review/edit, history, variant export and exact-format rescoring | Validate a configured model provider before enabling it |
| Career workspace | Applications, status history, notes, imported jobs, career profile | Verify authorized import sources against available postings |
| Connections | Mail and calendar consent, manual email fallback, review queue, calendar and reminders | Google/Microsoft OAuth credentials and any provider verification or approval |
| Career tools | Learning prompts, interview practice, statistics and personal notes | Verify accessibility and empty states on the deployment browsers |
| Release | Container definitions, GitHub Actions, unit and browser tests | Hosted infrastructure, a live Redis worker, and production credentials remain release gates |

Folio ships with local/manual paths for exercising the core application without external credentials. Provider links communicate current access and consent status. See [INTEGRATIONS.md](INTEGRATIONS.md) for prerequisites and limitations.

Local verification passed ESLint, TypeScript, 2 Vitest tests, 28 Pytest tests with 10 subtests, and 8 Playwright tests against the standalone production build. The browser suite covers email signup and return to analysis, standalone resume analysis, job searches, account export, and account deletion. The API suite includes scanned-PDF OCR with real Tesseract data. Local live verification also retrieved Greenhouse openings and imported a suggested posting. The revised homepage and upload layout were checked on desktop and mobile, including pointer hover feedback and the initial mobile placement of the analysis button.

The hosted Supabase project has the Folio migration. A transaction verified that an authenticated account can read its own record and cannot read or create a record for a second account. The test data was rolled back. An anonymous Data API request returned 401, and the resumes bucket is private.

Mailbox and calendar sync is user-initiated. Large provider snapshots or slow storage may need a smaller scope or queued synchronization before a public rollout. The Redis document queue has encrypted-payload coverage with controlled Redis responses. Live Google sign-in, optional AI services, and container execution remain deployment checks.
