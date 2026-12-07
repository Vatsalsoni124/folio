# folio. — The Career Sketchbook

Folio is a personal workspace for analyzing resumes, tailoring drafts, and keeping track of applications. It includes a Next.js web application, a FastAPI backend, and a Supabase schema for private, cross-device accounts.

## Run locally

Use Node.js 22 or newer and Python 3.12. Tesseract is optional for text-based resumes and required for OCR. Docker includes the English language data.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r api/requirements.txt
npm.cmd --prefix web ci
```

Start the API and web servers in separate terminals at the repository root.

```powershell
.\.venv\Scripts\python.exe -m uvicorn folio.main:app --app-dir api --no-access-log
npm.cmd --prefix web run dev
```

Open **https://folio-web-vatsalsoni124.onrender.com** With the example environment, create an email and password account. Local accounts and records are stored in SQLite. Sign in again from another browser pointed at the same instance to access that account. If you create the account from a browser with a previous local workspace, Folio transfers those records to the account. With Supabase configured, use the shared account options below.

Analyze a resume on its own to see its health report and suggested job searches. Open the optional target-role form to compare against a specific description.

On macOS or Linux, use `python3.12 -m venv .venv`, `.venv/bin/python`, and `npm`. Docker users can copy `.env.example` to `.env` and run `docker compose up --build`.

## Configure shared accounts

1. Apply the SQL migration in `supabase/migrations` to a Supabase project.
2. Set `FOLIO_LOCAL_MODE=0` and `NEXT_PUBLIC_FOLIO_LOCAL=0` in the root `.env`. Set the same project URL in `SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_URL` and the same publishable key in `SUPABASE_PUBLISHABLE_KEY` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. Set `WORKSPACE_ORIGIN` to the Folio web origin. Set the service-role key in the API environment for permanent account deletion.
3. In Supabase Auth **URL Configuration**, set **Site URL** to the deployed Folio origin, or `http://localhost:3000` for a development-only project. Add the exact `/auth/callback` and `/reset` URLs to **Redirect URLs** for each Folio origin you use. For local development with hosted Supabase, use `http://localhost:3000/auth/callback` and `http://localhost:3000/reset` and open Folio on that same host.
4. Use the `token_hash` and `type` parameters in Supabase confirmation, magic-link and recovery templates if the link must work across browsers. Point confirmation and magic links to `/auth/callback` and recovery links to `/reset`.
5. Enable email login and email confirmation as needed. Configure the optional Microsoft provider in Supabase and enable manual identity linking if you use the explicit linking action.
6. Restart the API and development web server after changing `.env`. Rebuild the deployed web app after changing `NEXT_PUBLIC_*` or `FOLIO_API_URL`. Terminate HTTPS at your deployment edge and expose only the web server.

See [Supabase Auth email templates](https://supabase.com/docs/guides/auth/auth-email-templates) and [Supabase identity linking](https://supabase.com/docs/guides/auth/auth-identity-linking).

### Enable Google sign-in

1. In Google Auth Platform, configure branding and the audience. Create a **Web application** OAuth client. Add the Folio origin such as `http://localhost:3000` under **Authorized JavaScript origins**.
2. In Supabase Auth **Sign In / Providers**, open **Google** and copy the displayed callback URL into Google's **Authorized redirect URIs**. For hosted Supabase it is `https://<project-ref>.supabase.co/auth/v1/callback`.
3. Enter the Google client ID and client secret in the Supabase Google provider, enable it, and save. The Supabase **Redirect URLs** allowlist from the shared account setup controls the separate return to Folio's `/auth/callback` page.
4. Start Folio, open **Sign in**, and select **Continue with Google**. After consent, confirm that Folio opens your workspace and that it remains accessible after refreshing.

See [Google sign-in setup](https://supabase.com/docs/guides/auth/social-sign-in/auth-google) and [Supabase redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls). Gmail and Calendar have separate provider credentials and consent in [Connected accounts](docs/INTEGRATIONS.md).

## Optional services

- Set `REDIS_URL` to share rate limits across API instances. To run document parsing through RQ, set `FOLIO_PARSE_QUEUE=1` and the same generated Fernet key in `FOLIO_QUEUE_KEY` on the API and worker. Leave `REDIS_URL` empty to use the private Compose Redis instance with `docker compose --profile queue up --build`. For an external Redis instance, run `python -m folio.worker` with the worker environment, access to Redis, and an `api` working directory.
- Install `api/requirements-semantic.txt` and set `FOLIO_EMBEDDING_MODEL` to a local checkpoint for semantic candidates. The deterministic score works without a model. Set the `FOLIO_LLM_*` values to enable Gemini job-specific rewrites or the legacy OpenAI-compatible operation selector. Gemini receives resume and job-description text only after the user requests a rewrite; Google API terms and pricing apply. Leave the provider disabled for local source-backed edits.
- Install Tesseract and add it to PATH or set `FOLIO_TESSERACT_CMD`. The embedded PyMuPDF fallback can use a directory containing English trained data via `TESSDATA_PREFIX`.
- Configure mailbox and calendar consent separately from sign-in. Provider approvals, OAuth setup and manual email import are documented in [Connected accounts](docs/INTEGRATIONS.md).

## Verify

```powershell
$env:PYTHONPATH = "api"
.\.venv\Scripts\python.exe -m pytest api/tests
npm.cmd --prefix web run lint
npm.cmd --prefix web run typecheck
npm.cmd --prefix web test
Push-Location web
npx.cmd playwright install chromium
$env:FOLIO_PYTHON = (Resolve-Path ..\.venv\Scripts\python.exe).Path
npm.cmd run test:e2e
npm.cmd run build
Pop-Location
```

See the [execution plan](docs/PLANS.md) for deployment gates and the [system design](docs/SYSTEM_DESIGN.md) for architecture and dependency references. The [security notes](SECURITY.md) explain production boundaries and data handling.
