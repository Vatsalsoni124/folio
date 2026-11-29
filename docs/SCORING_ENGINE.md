# Scoring engine

| Category | Base weight | Evidence |
| --- | ---: | --- |
| Required skills | 30 | Terms classified as required and verified with exact or curated synonym evidence |
| Experience relevance | 25 | Distinct responsibility terms with evidence in experience and project contexts |
| Keyword coverage | 15 | Distinct role terms, excluding terms already represented in other categories |
| Parsing and formatting | 15 | Diagnostics about OCR, layout, extraction, and reading order |
| Resume quality | 10 | Contact details, structure, action-led writing, outcomes, readability, repetition |
| Qualifications | 5 | Explicitly requested and source-supported credentials |

The estimate uses the weighted mean of applicable categories. Undefined and zero-weight categories are excluded from the denominator. Scores use deduplicated evidence. Curated aliases are bounded by word/phrase matching and checked against negated evidence. An optional local embedding model surfaces candidates for manual review. Those candidates receive no score credit until supported by exact or curated evidence.

Standalone analysis estimates resume health from the applicable document categories. Job-based analysis reports estimated compatibility for the submitted description. It exposes evidence, unresolved requirements, missing terms, and uncertainty. Time requirements and equivalent qualifications can require manual verification.

All four revision modes preserve the source facts. The configured runtime provider can select vetted operations through an OpenAI-compatible interface. The local engine works when AI is disabled and classifies model failures without leaking source text. The same parser and scoring configuration compare the original and the generated output. A revised score is tied to the chosen output format and can improve, stay the same, or decline.
