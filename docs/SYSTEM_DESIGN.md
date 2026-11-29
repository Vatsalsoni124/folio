# System design

```mermaid
flowchart LR
  Browser --> Web[Next.js application]
  Browser --> Auth[Supabase Auth]
  Web --> API[FastAPI modular monolith]
  API --> Parser[Bounded document parsing process]
  API --> DB[Supabase Postgres or local SQLite]
  API --> Files[Private Supabase Storage or local SQLite]
  API --> Redis[Redis rate limits and optional RQ]
  API --> Providers[Official posting, mail, calendar APIs]
  API --> Model[Optional configured revision model]
```

The web app proxies `/api` to FastAPI. The API routes form modules within a single deployable application. A hosted user’s access token determines the owner, then RLS scopes database and file requests. SQLite implements the same store contract for development.

Upload limits are enforced before native parsing. PyMuPDF uses extracted text and geometry, with Tesseract as a bounded fallback. DOCX parsing handles text runs and ordered body content and flags risky layout features. Original bytes are private. Failed record creation triggers object cleanup.

Reports preserve job text, weight overrides, evidence and warnings. New revisions are a sequence of source-backed operations and user edits. When comparing or saving a revision, FastAPI exports the requested format, reparses it, scores it independently, and computes the real difference.

Applications and integration events use stable IDs and compare-and-swap updates for status changes. Evidence from inbound email is conservative. The original message is handled only for extraction, with limited message evidence retained in the event records. Connection secrets and OAuth state use distinct storage kinds.

Mail and calendar synchronization is explicitly triggered in the application. Provider failures surface with health information. Operational scheduling can be built on the same provider adapters after external approval and verification.

## Official references

- [Next.js installation](https://nextjs.org/docs/app/getting-started/installation)
- [Supabase server-side Auth](https://supabase.com/docs/guides/auth/server-side/creating-a-client?queryGroups=framework&framework=nextjs)
- [FastAPI file requests](https://fastapi.tiangolo.com/tutorial/request-files/)
- [PyMuPDF Page reference](https://pymupdf.readthedocs.io/en/latest/page.html)
- [python-docx document API](https://python-docx.readthedocs.io/en/latest/api/document.html)
- [Sentence Transformers installation](https://sbert.net/docs/installation.html)
- [RQ worker connections](https://python-rq.org/docs/connections/)
