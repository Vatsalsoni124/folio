# Folio product requirements

Folio is a private career sketchbook for people revising a resume and managing job applications. It starts with a document and gives the user control over every revision, application record, and provider connection.

| Workflow | Acceptance |
| --- | --- |
| Resume workshop | A valid PDF or DOCX produces a structured extraction, diagnostics, and deterministic estimate. Standalone health checks work with no job description. |
| Target role | Users can paste a job description or import a supported listing. A resume can be analyzed against up to three roles in a pass. |
| Revision studio | Users can see source-backed changes, review and edit the draft, undo or redo edits, compare exact-format output, and save an immutable version. |
| Library and builder | Users can download original and revised documents in PDF or DOCX, create a clean ATS-readable resume, and compare saved versions. |
| Opportunity notebook | Manual applications, statuses, versions, notes, timelines, reminders, calendar, and notifications are owner-scoped. |
| Connections | Only supported read-only provider workflows run with explicit consent. Restricted providers offer existing-account links or manual email import. |
| Career tools | Preferences, confirmed profile details, saved jobs, statistics, gap-based learning prompts, and interview preparation use workspace data. |
| Account | Supabase users can authenticate, export workspace data, link a login identity where configured, and permanently delete their account. |

Job listings come from manual entry or authorized public listing APIs. Estimates describe the evidence in a document against a given description. Candidate decisions remain with the employer.
