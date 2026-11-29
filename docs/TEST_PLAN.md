# Test plan

Run the Python tests from `api` with `python -m pytest`. Run the web checks from `web` with `npm run lint`, `npm run typecheck`, `npm test`, `npm run test:e2e`, and `npm run build`.

| Area | Automated exercise |
| --- | --- |
| Parser | PDF and DOCX round trips, malformed inputs, archive boundaries, OCR where Tesseract is available |
| Scoring | Determinism, applicable weight normalization, keyword repetition, skill evidence and unfinished credentials |
| Revision | Evidence-preserving operations and malicious/unsupported provider selections |
| API | Owner isolation, upload, analysis, candidate reparsing, original download, account deletion |
| Career | Duplicate and conflicting email updates, owner boundaries, reminders, mocked OAuth consent, state, refresh, revocation and calendar handling |
| Browser | Desktop and mobile welcome, keyboard skip link, invalid upload, full resume workflow, application and email import, account export and deletion |

For score page visual QA, compare hierarchy, type, gutters, paper geometry and mascot layers against Figma frame `4:3682`. Check at 1440 px, tablet width, and phone width. Verify long document titles and visible errors can wrap without overflow.

Before a hosted release, use two real Supabase users to verify RLS, private signed-link expiry, account identity linking, account deletion, and the auth email templates. Verify real mailbox and calendar connections, expired credentials, scopes and revocation using approved test tenants. Recheck OCR with representative uploaded scans and the production container image.
