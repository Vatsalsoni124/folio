# Security

Folio processes private career documents and optional recruiting email. Report suspected issues privately to your deployment operator with the affected route, date, and reproducible symptoms. Remove resume text, credentials, and mailbox content from reports.

## Trust boundaries

- FastAPI validates access tokens using Supabase Auth and forwards only the user’s token to Postgres and private Storage. The service key is server-only and used for account removal. Owner-scoped SQL policies enforce tenant isolation.
- SQLite development mode requires an explicit flag. Local accounts store salted scrypt password hashes and hashed session tokens. Browsers use HTTP-only session cookies, and mutating requests reject cross-site browser fetches. An existing browser workspace key can transfer ownership at signup. Use local mode on loopback and disable both local flags in production.
- PDF and DOCX are signature-checked, bounded to 8 MB, and extracted by a child process with a smaller environment, a timeout, and Linux resource limits. Docker runs the API without root. Treat OS and parser patching as operational requirements.
- URL imports construct requests to official Greenhouse and Lever API origins. User-provided destinations are never fetched directly. Redirects are disabled and responses are bounded.
- Model calls receive operation identifiers and bounded skill signals. They can choose only changes produced from source evidence.
- Mail and calendar permissions are separate from login. OAuth state is short-lived, encrypted, bound to the owner, and single-use. Provider credentials are Fernet-encrypted and absent from account exports.
- Logs omit request bodies and use route templates for application warnings. Keep access logs disabled where OAuth or signed query strings could appear. Keep Redis private, authenticated, and TLS-protected outside the local network.

## Deployment review

Provision HTTPS, private API and Redis networking, backup and deletion procedures, storage and auth logging retention, and a registered OAuth callback. Set edge-level request limits and quotas alongside the per-account limits. Test authorization with two real Supabase users before go-live. See [the test plan](docs/TEST_PLAN.md).
