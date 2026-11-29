# Working on Folio

Folio is a Next.js client and one modular FastAPI application. Commands and environment setup are in [README.md](README.md). The [execution plan](docs/PLANS.md) tracks verified work and release gates.

- Use `web/lib/api.ts` for authenticated API calls. Owner identity comes from the verified session on the API.
- Keep calculations in `api/folio/engine.py`. Treat model selections, file text, email text, and imported descriptions as untrusted data.
- Keep resume versions immutable. Compare both versions against the same description and weights and reparse final output before scoring.
- Keep provider API access, approval requirements, and fallback behavior in [INTEGRATIONS.md](docs/INTEGRATIONS.md).
- Preserve the paper palette and accessibility requirements in [DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md). Keep Figma assets local.
- Exercise affected behavior with the existing Pytest, Vitest, and Playwright entry points.
