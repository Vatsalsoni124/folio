# API contract

Routes are prefixed with `/api`. Protected routes use a Supabase bearer token or a local account’s HTTP-only session cookie. Local signup and sign-in are enabled only in local mode. JSON validation errors return an HTTP status and `detail`. Private responses use `Cache-Control: no-store`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Liveness |
| GET | `/auth/session` | Read the active local account |
| POST | `/auth/signup`, `/auth/signin`, `/auth/signout` | Create a local account, start a session, or revoke a session |
| GET, POST | `/resumes` | List or upload multipart file |
| POST | `/resumes/build` | Create a clean resume from confirmed text |
| GET, DELETE | `/resumes/{id}` | Fetch or remove an original and associated analyses and revisions |
| GET | `/resumes/{id}/opportunities` | Suggest roles from an owned resume, with public employer openings via `?openings=true` |
| GET | `/resumes/{id}/export?format=pdf` | Original file or clean conversion |
| GET, POST | `/analyses` | List or analyze a resume |
| GET | `/analyses/{id}` | Retrieve saved evidence and estimates |
| POST | `/resumes/{id}/revise` | Propose source-backed edits and questions |
| POST | `/resumes/{id}/compare` | Reparse a selected export format and compare |
| GET, POST | `/resumes/{id}/versions` | List or create immutable versions |
| GET | `/versions/{id}/export?format=docx` | Download an export |
| GET, POST | `/jobs` | List or save jobs |
| POST | `/jobs/import` | Import a public Greenhouse or Lever posting |
| GET, DELETE | `/jobs/{id}` | View or remove a job |
| GET, PUT | `/profile` | Self-confirmed details and preferences |
| GET, POST | `/applications` | List or add an application |
| PATCH, DELETE | `/applications/{id}` | Edit or remove an application |
| GET | `/applications/{id}/timeline` | Read status history |
| GET, POST | `/email-events` | Read or import recruitment updates |
| POST | `/email-events/{id}/resolve` | Confirm or dismiss an ambiguous update |
| GET | `/calendar`, `/notifications` | Read interview dates and reminders |
| PATCH | `/notifications/{id}` | Mark a notification read |
| GET | `/connections` | Read provider capabilities and health |
| POST | `/connections/{provider}/start`, `/complete`, `/sync` | Separate consent, PKCE exchange, and explicit refresh |
| PATCH, DELETE | `/connections/{provider}/link`, `/connections/{provider}` | Manage links and disconnect |
| GET | `/account/export` | Export workspace records |
| DELETE | `/account?confirm=delete` | Permanently remove account data and identity where configured |

Analysis input contains `resume_id`, optional `title`, optional `job_description`, and optional `weights`. Compare and version creation take `title`, `text`, `format` and optional `analysis_id`. The response includes both reports and the signed point delta. Original downloads return bytes locally or a short-lived `signed_url` for private hosted storage.
