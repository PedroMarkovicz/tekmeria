# tekmeria: evidence server with cite-by-handle (spec 1)

- **Date:** 2026-10-06
- **Status:** design approved section by section; written spec awaiting review
- **Name:** `tekmeria` since 2026-10-13; the project had two earlier names (see 16.8 and 16.21)
- **Contract version introduced:** 0.1.0

## 1. Context

### 1.1 Where this comes from

This rewrites an unfinished project, `healthcare_mcp_codespaces`. That project is a FastAPI REST service with nine tools over public biomedical APIs. Its MCP surface is limited to an `echo` tool. Its outputs are not reliable enough for downstream retrieval or clinical-reasoning agents:

- **Inconsistent shapes.** Article shapes differ between sources, and some tools return an object or a list depending on how many matches they find.
- **Wrong or misleading values.** Structured abstracts are truncated. Evidence grades are guessed from title substrings. Gene fields always come back as empty lists. Preprint search uses exact substrings. ICD-10 chapters are wrong.

The rewrite keeps the old project's ideas: one adapter per upstream source, explicit provenance states (from its PubTator fallback), PubTator3 entity normalization, and public non-PHI data only. It does not reuse code wholesale.

### 1.2 Why this direction

These findings were checked on 2026-10-05:

- **Source coverage is commoditised.** BioMCP (MIT) reaches roughly 70 biomedical sources. Adding sources does not differentiate a project.
- **Better retrieval barely moves accuracy.** A 2026 study (Nourbakhsh et al., *When Retrieval Doesn't Help*, arXiv 2606.04127) found that retrieval improves biomedical QA by only 1–2 points over no retrieval. The backbone model matters far more.
- **Citations are the open failure.**
  - Ahmed et al. (arXiv 2604.17114) report that the best of five frontier models produced 15.3% relevant PMIDs when asked to cite.
  - Chen et al. (arXiv 2608.30676) report citation fabrication rising from 16.5% to 31.8% under outcome-only training.
- **The MCP spec now favours stateless servers.** The 2026-07-28 revision removes sessions and recommends "explicit, server-minted handles passed as ordinary tool arguments".

### 1.3 Thesis

**Cite by handle.** The server mints a short handle for every passage it returns. Agents cite only handles. A deterministic audit then shows, on any model:

- whether each cited handle was really issued by the server
- whether the cited text still exists
- whether quoted spans are verbatim

Whether a passage *supports* a claim is a separate, semantic question. It is out of scope here and is reported as `not_checked`.

### 1.4 The intended outcome

| | |
|---|---|
| **What the user said** | Build an agnostic protocol layer that can feed later RAG systems and diagnostic or treatment agents. Maximise novelty and relevance; effort is not a constraint. Build a portfolio piece first, with academic novelty later. Spend nothing at first; later, API-only on a small budget. The headline result is faithfulness on evidence-grounded clinical question answering. |
| **Assumed, not yet challenged by the user** | Python. Free public APIs only. No patient data ever. A single developer. A fresh repository, not the old one. No hosted public server in spec 1. |
| **Success for spec 1** | A visitor can install the server with one command, or open a public page, and watch a fabricated citation get caught, with no keys, no network and no LLM. The contract is documented and stable enough for spec 2's agent and evaluation to build on. |

## 2. Scope

### 2.1 In scope

- One MCP server (MCP Python SDK v2, `MCPServer`). It targets protocol 2026-07-28 and still serves 2025-11-25 clients.
- Seven tools, two resource templates, one UI resource and one prompt (section 6).
- Sources:
  - PubMed
  - Europe PMC: search, preprints, and open-access full text
  - PubTator3 entities
  - Crossref retraction status
  - ClinicalTrials.gov v2
  - openFDA drug labels
- A deterministic citation audit (section 7).
- An audit view in React and TypeScript, served as an MCP App and as a static GitHub Pages site (section 10).
- A reproducible offline demo, CI, and `CONTRACT.md`.

### 2.2 Out of scope (later specs)

- The agent loop, model evaluation, and any LLM calls.
- Semantic support judging and stance (supports or contradicts).
- Retrieval over a fetched corpus: hybrid lexical and dense search, graph retrieval.
- Binding handles to a run.
- Further sources: GDC, cBioPortal, NCBI Gene, ICD-10 and other terminologies, guidelines.
- Diagnosis workflows.
- Hosting the server remotely, and authentication. The HTTP transport binds to localhost only.

## 3. Architecture

```
any MCP client ── stdio  or  Streamable HTTP on 127.0.0.1 ──▶ tekmeria server
src/tekmeria/
  contract/   evidence model, handle codec, normalization, audit logic. Pure: no I/O, imports nothing from tekmeria
  sources/    one adapter per upstream; maps raw responses into contract types
  infra/      HTTP clients, per-host rate limiters, retries, SQLite cache, settings, logging
  server/     MCP tool, resource and prompt definitions only; thin
  demo/       offline demo runner and fixture wiring
web/          React + TypeScript audit view (Vite single-file build)
```

Dependencies point inward only: `server → sources → contract`. `infra` is used by `sources` and `server`, never by `contract`.

The server keeps **no session state**:

- Handles verify themselves (section 4).
- Pagination cursors are opaque, server-minted, and encode everything needed to continue.
- The cache speeds things up and preserves passage text as issued (section 9.2). It is never needed to decide whether a handle is genuine.

## 4. Handles

### 4.1 Grammar

```
handle   = locator "~" check
locator  = scheme ":" id [ "@" version ] "/" path
scheme   = "pmid" | "pmcid" | "ppr" | "nct" | "setid"
check    = 5 characters of lowercase Crockford base32 (0-9 a-h j k m n p-t v-z)
```

The regular expression used for validation:

```
^(pmid|pmcid|ppr|nct|setid):([A-Za-z0-9-]+)(?:@([A-Za-z0-9.-]+))?/([a-z0-9_]+(?:\.[a-z0-9_]+)*)~([0-9a-hjkmnp-tv-z]{5})$
```

Examples:

```
pmid:38421676/abstract.2~7hq3k
pmcid:PMC10012345/body.methods.p3~m2c9x
setid:1d2e3f40-aaaa-bbbb-cccc-123456789abc@14/boxed_warning.1~p0c8m
nct:NCT04368728@2025-11-02/outcome.primary.1~a91tz
```

### 4.2 Versions

| Scheme | Version | Meaning |
|---|---|---|
| `pmid`, `pmcid`, `ppr` | none | Treated as stable. |
| `nct` | `YYYY-MM-DD` | The trial's last-update post date. |
| `setid` | integer | The SPL label version. |

The public ClinicalTrials.gov and openFDA APIs serve only the current version. A version in a handle therefore records what was cited; it does not guarantee that the same text can be fetched again (section 7.3).

### 4.3 Passage paths

Path segments are lowercase. Indices are 1-based and follow document order.

| Kind | Paths |
|---|---|
| Article (PubMed) | `title`, `abstract.N` (an unlabelled abstract is `abstract.1`) |
| Full text (Europe PMC JATS) | `body.<section_slug>.pN`, plus `abstract.N` and `title` |
| Trial | `summary.1`, `eligibility.inclusion.N`, `eligibility.exclusion.N`, `outcome.primary.N`, `outcome.secondary.N`, `arm.N`, `results.outcome.N` |
| Drug label | `<section_key>.N`, where `section_key` is the openFDA field name (for example `boxed_warning`, `indications_and_usage`, `contraindications`, `drug_interactions`) and `N` is the paragraph |

### 4.4 Check code

- **Computation:** `check = crockford32(HMAC-SHA256(key, utf8(locator)))[:25 bits]`, lowercased.
- **What it covers:** the locator only, not the passage text. The check code answers "did this server issue this handle?". The content checks in section 7 answer "does the cited text still say this?".
- **How strong it is:** a guessed handle passes about once in 33.5 million tries. That is enough to catch fabrication. It is not meant to stop a determined attacker.
- **Key:** 32 random bytes generated on first run and stored in the platform user data directory (`platformdirs`) as `tekmeria/handle.key`.
  - `TEKMERIA_HANDLE_KEY` (hex) overrides the stored key.
  - The demo uses a fixed, published demo key, which is accepted only when the server is started with `--demo`.
- **Consequence:** handles issued by one installation do not verify on another.

### 4.5 Text normalization

Applied to passage text when it is issued, and to quotes before they are compared:

1. Unicode NFC.
2. Collapse all whitespace runs to a single space, and trim.
3. **For comparison only:** fold typographic variants and remove invisible characters. Curly quotes, the modifier letter apostrophe and the prime become straight quotes; figure dash, en dash, em dash, horizontal bar, minus sign and fullwidth hyphen become a hyphen; non-breaking space becomes a space; ellipsis becomes three dots; soft hyphens and zero-width characters are removed.

Normalization must be idempotent.

## 5. Evidence model

All types are Pydantic v2 models in `contract/`. JSON Schemas (2020-12) are generated from them, and those schemas are the source of the MCP `outputSchema`s and the frontend's TypeScript types.

### 5.1 Signal state

Every quality signal or enrichment that might be missing is wrapped:

```
Signal[T] = { state: "known" | "unknown" | "not_checked", value: T | null, sources: [str] }
```

- `known`: the value was determined, and `sources` lists where it came from.
- `unknown`: it was checked, but the upstream does not say. For example, an article not yet MEDLINE-indexed has no publication types.
- `not_checked`: the server did not look in this call. For example, search results do not query Crossref.

An empty list inside a `known` signal means "checked, none found". An empty list never stands in for "not loaded".

### 5.2 Record

```
Record {
  record_id: str                 # canonical, e.g. "pmid:38421676", "nct:NCT04368728@2025-11-02", "setid:…@14"
  kind: "journal_article" | "preprint" | "trial_registration" | "drug_label"
  ids: { pmid?, pmcid?, doi?, ppr?, nct?, setid? }
  title: str
  published: { date: str, precision: "day" | "month" | "year" } | null
  venue: str | null              # journal name, preprint server, or label manufacturer
  provenance: { source: str, endpoint: str, retrieved_at: datetime, upstream_version: str | null }
  quality: {
    study_designs: Signal[list[StudyDesign]]
    publication_types: Signal[list[str]]           # MEDLINE publication types, verbatim
    peer_reviewed: Signal[bool]
    retraction: Signal[{ retracted: bool, notice_doi: str | null }]
    medline_indexed: Signal[bool]                  # articles only
    open_access_full_text: Signal[{ available: bool, license: str | null }]
  }
  links: [ { rel: "results_of" | "has_results_in" | "retracted_by" | "preprint_of" | "published_as" | "erratum_in", target: str } ]
  extras: dict                   # kind-specific fields: MeSH terms, trial status/phase/enrolment, label routes/RxCUI/pharm class
}
```

`StudyDesign` is mapped **only** from MEDLINE publication types, never from title or abstract text. Its values:

- `meta_analysis`
- `systematic_review`
- `randomized_controlled_trial`
- `clinical_trial`
- `observational_study`
- `case_report`
- `review`
- `guideline`
- `other`

There is no evidence-level grade. Ranking evidence is the agent's job.

### 5.3 Passage

```
Passage {
  handle: str
  record_id: str
  path: str                      # e.g. "abstract.2"
  section_label: str | null      # e.g. "RESULTS", "Boxed Warning"
  text: str                      # normalized (section 4.5 steps 1–2)
  entities: Signal[list[Entity]]
}
Entity { id: str, type: "gene" | "disease" | "chemical" | "species" | "mutation" | "cell_line", text: str, span: [int, int] }
```

- **Entity spans** are offsets into `Passage.text`.
- **Entity IDs** use PubTator3's namespaces (for example `NCBIGene:672`, `MESH:D001943`).
- **Alignment:** if PubTator offsets cannot be mapped onto the normalized passage text exactly, that passage's `entities` is `unknown`. Spans are never approximated.

## 6. MCP surface

### 6.1 Conventions

- **Outputs.** Every tool declares an `outputSchema` and returns `structuredContent` that validates against it. It also returns a compact text rendering: one line per item, handle first, for clients that only pass text to the model.
- **Ordering.** Results are deterministic for a given input and upstream state.
- **Pagination.** Uses an opaque `cursor`: base64url JSON of the normalized query plus upstream offsets, with an HMAC under the handle key. A tampered cursor returns `invalid_input`.
- **Errors.** Errors are tool results with `isError: true` and this body:

  ```
  ToolError { code: "invalid_input" | "not_found" | "upstream_unavailable" | "upstream_error" | "rate_limited" | "deadline_exceeded" | "internal",
              message: str, retryable: bool, hint: str | null }
  ```

- **Partial failures.** These are not errors. Each result carries `source_status: { <source>: "ok" | "degraded" | "unavailable" }`, and the affected fields are marked `not_checked` or `unknown`.
- **Tool annotations.**
  - Search and fetch tools: `readOnlyHint: true`, `openWorldHint: true`.
  - `audit_answer` and `resolve_handles`: `readOnlyHint: true`, `idempotentHint: true`.
  - `describe_contract`: `readOnlyHint: true`.
- **Tool order.** `tools/list` returns tools in a fixed order, which the 2026-07-28 spec recommends so clients and LLM prompt caches can reuse it.

### 6.2 Tools

| Tool | Input | Output |
|---|---|---|
| `search_literature` | `query` (PubMed syntax accepted), `sources` (`pubmed`, `europepmc`; default both), `date_from`/`date_to` (`YYYY` or `YYYY-MM-DD`), `study_designs`, `peer_reviewed_only`, `open_access_only`, `exclude_retracted`, `limit` 1–50 (default 10), `cursor` | `hits[]`: record summary (`record_id`, `kind`, `title`, `title_handle`, `preview` of at most 300 characters, `published`, `venue`, `study_designs`, `peer_reviewed`, `retraction`, `open_access_full_text`, `ids`), plus `next_cursor` and `source_status`. Duplicates are merged by PMID, then PMCID, then DOI. |
| `search_trials` | `condition`, `intervention`, `terms`, `statuses`, `phases`, `has_results`, `limit` 1–50, `cursor` | `hits[]`: trial summary (`record_id` with version, `title`, `status`, `phase`, `enrollment`, `conditions`, `interventions`, `has_results`, `linked_pmids`), plus `next_cursor` and `source_status` |
| `search_drug_labels` | `drug` (brand, generic or substance name), `limit` 1–50, `cursor` | `hits[]`: label summary (`record_id` as `setid:…@version`, `brand_names`, `generic_names`, `manufacturer`, `effective_date`, `routes`, `rxcui`, `has_boxed_warning`), plus `next_cursor` and `source_status`. Returns every matching label, not just the first. |
| `fetch_passages` | `record_ids` (1–20), `sections` (optional path prefixes), `full_text` (default false; open-access only), `include_entities` (default true), `max_passages` (default 60 across the call), `cursor` | `records[]`: full `Record` and `passages[]`, plus `next_cursor` and `source_status`. Runs the Crossref retraction check for records with a DOI. |
| `resolve_handles` | `handles` (1–50) | For each handle: `status` (the same values as the audit verdicts in section 7.3, except `quote_mismatch`), `passage` when resolvable, and `flags` |
| `audit_answer` | Exactly one of `answer_text` or `claims` (section 7.1), plus optional `fail_on` | `AuditReport` (section 7.4). Declares the audit view UI resource (section 10). |
| `describe_contract` | none | `contract_version`, the handle grammar, verdict and flag definitions, metric definitions, and the `cite_by_handle` instruction text |

Inputs that MEDLINE publication types and other upstream filters support are pushed upstream:

- PubMed publication-type filters for `study_designs`.
- Europe PMC `PUB_TYPE` and `OPEN_ACCESS`.
- PubMed's `Retracted Publication` type for `exclude_retracted`.

In search results:

- **Retraction.** `retraction` is `known` when PubMed metadata states it. Otherwise it is `not_checked`, because Crossref is consulted only during fetch.
- **Study design.** `study_designs` is `known` or `unknown` from MEDLINE publication types, which are already in the search response.

### 6.3 Resources and prompt

- `evidence://record/{record_id}`: a resource template returning the `Record` as JSON.
- `evidence://passage/{handle}`: a resource template returning the `Passage` as JSON. An invalid handle returns the spec's not-found error (`-32602`).
- `ui://tekmeria/audit-view`: the audit view HTML as an MCP App resource (section 10).
- `cite_by_handle(question)`: a prompt that instructs a model to:
  - answer only from passages it has fetched
  - cite one to three handles per sentence, in the form `[handle; handle]`
  - quote verbatim spans as `[handle "span"]` when making specific numeric or dosing claims
  - never invent handles

## 7. Audit

### 7.1 Input

- **`answer_text`.** Free text with inline citation groups in square brackets.
  - A group holds handles separated by `;`.
  - Each handle can be followed by an optional quote: `[pmid:…~7hq3k "reduced mortality by 12%"]`.
  - A bracket group counts as a citation group if any of its tokens matches `^[a-z]+:\S+`. Other brackets, such as `[1]`, are left as plain text.
- **`claims`.** Structured input: `[{ sentence: str, citations: [{ handle: str, quote: str | null }] }]`.

### 7.2 Claims

For `answer_text`:

1. Citation groups are extracted with their character positions and replaced by placeholders.
2. The text is split into sentences with pySBD (deterministic and rule-based; English, clean mode off).
3. Each group is attached to the sentence that contains its placeholder.

In spec 1, one sentence is one claim. For `claims` input, sentences are taken exactly as given.

### 7.3 Citation verdicts

Checks run in this order, and the first failure decides the verdict:

| Order | Verdict | Condition |
|---|---|---|
| 1 | `malformed` | Does not match the grammar in section 4.1. |
| 2 | `forged` | The check code does not equal the HMAC of the locator. |
| 3 | `unavailable` | The handle is genuine but the upstream source cannot be reached, after retries and within the deadline. Marked `retryable: true`. Never counted as fabrication. |
| 4 | `withdrawn` | The record no longer exists upstream, or the passage path no longer exists in the current record. |
| 5 | `quote_mismatch` | A quote was given and is not a substring of the passage text after section 4.5 normalization and folding. |
| 6 | `ok` | Everything above passed. |

For a `quote_mismatch`, the report also includes `closest_match` (the most similar window of quote length) and its `similarity`, from 0 to 1. These are for diagnosis only and never change the verdict.

**Which text quotes are checked against:**

- If the cache holds the passage text as issued, quotes are checked against that.
- Otherwise they are checked against the current upstream text.
- The report records which one was used, in `checked_against: "issued" | "current"`.

**Flags.** Flags are attached to citations and do not change the verdict:

- `retracted`, with the notice's DOI.
- `preprint`: not peer-reviewed.
- `version_changed`: the upstream's current version differs from the version in the handle.

### 7.4 Report

```
AuditReport {
  contract_version: str
  audited_at: datetime
  claims: [ { index, sentence, status: "cited" | "uncited" | "invalid_only",
              citations: [ { handle, quote, verdict, flags, checked_against, resolved_version,
                             closest_match?, similarity?, passage?: Passage, support: "not_checked" } ] } ]
  summary: {
    sentences, cited_sentences, uncited_sentences, invalid_only_sentences,
    citations, by_verdict: { <verdict>: int }, quotes_checked, quotes_ok,
    citation_validity: float | null,   # ok / (citations - unavailable); null if the denominator is 0
    sentence_coverage: float | null,   # cited_sentences / sentences; null if sentences is 0
    quote_accuracy: float | null,      # quotes_ok / quotes_checked (excluding unavailable); null if 0
    fabricated: int,                   # = by_verdict.forged
    retracted_cited: int               # ok citations with the retracted flag
  }
  verdict: "pass" | "warn" | "fail" | "incomplete"
  fail_on: [str]
}
```

How a claim's `status` is decided:

- `cited`: at least one citation is `ok`.
- `uncited`: there are no citations.
- `invalid_only`: there are citations, but none is `ok`.

How the overall `verdict` is decided:

- `fail_on` defaults to `["forged", "malformed"]`. It may add any verdict, plus `uncited` and `retracted`.
- The verdict is `fail` if any item in `fail_on` occurs.
- Otherwise it is `incomplete` if any citation is `unavailable`.
- Otherwise it is `warn` if any sentence is uncited, any citation is not `ok`, or any `ok` citation is retracted.
- Otherwise it is `pass`.

**Reproducibility.** The same input, the same handle key and the same upstream content always produce the same report, apart from `audited_at`. Handle resolution is batched per source and goes through the cache.

## 8. Sources

| Source | Calls | Records and passages | Notes |
|---|---|---|---|
| PubMed (NCBI E-utilities) | ESearch (JSON) and EFetch (XML) | Article records. Passages are `title` and `abstract.N`, built with `itertext()` so inline markup keeps its text. | Extracts publication types, MEDLINE status (`MedlineCitation/@Status`), MeSH terms, ISO dates with precision, the ID crosswalk from `ArticleIdList`, NCT IDs from `DataBankList` (giving `results_of` links), and `CommentsCorrectionsList` `RetractionIn` and `ErratumIn` (giving links and the retraction signal). Sends `tool` and `email` as NCBI requires. |
| Europe PMC REST | `search` (`resultType=core`) and `{PMCID}/fullTextXML` | Search hits from MED, PMC and PPR. Full-text passages from JATS `<body>` sections and paragraphs, only when the article is in the open-access subset. | Records the licence per article. PPR records get `kind: preprint` and `peer_reviewed: known(false)`, plus `published_as` links where Europe PMC gives them. |
| PubTator3 | `publications/export/biocjson`, batched up to 100 PMIDs | Entity annotations on title and abstract passages | Offset alignment as in section 5.3. A PMID that is not indexed gives `entities: unknown`. Full-text entities are deferred. |
| Crossref REST | `works?filter=updates:{doi}` | Retraction signal | `update-type: retraction` from either the publisher or `retraction-watch`. Merged with PubMed's signal, and `sources` lists both. Uses the polite pool via `mailto`. |
| ClinicalTrials.gov v2 | `studies` (search) and `studies/{nct}` | Trial records. Passages as in section 4.3. | Version is `lastUpdatePostDate`. References of type RESULT give `has_results_in` links and `linked_pmids`. |
| openFDA | `drug/label.json` | Drug label records. One passage per paragraph of each label text section. | Extracts set ID, version, effective time, routes, RxCUI and pharmacologic class (EPC, then MOA). No regex extraction of pharmacokinetics. |

## 9. Infrastructure

### 9.1 HTTP, limits and retries

- **Clients.** One `httpx.AsyncClient` per upstream host. They are opened when the server starts and closed when it stops, with connection pooling and per-request timeouts of 10 s to connect and 30 s to read.
- **Rate limits.** An async token-bucket limiter per host. The table gives starting defaults. During implementation, each must be checked against the provider's current documentation and the documentation link recorded in code.

  | Host | Default limit |
  |---|---|
  | NCBI E-utilities and PubTator3 | 3 requests per second; 10 per second with `NCBI_API_KEY` (PubTator3 stays at 3) |
  | Europe PMC | 5 requests per second |
  | Crossref | 5 requests per second |
  | ClinicalTrials.gov | 50 requests per minute |
  | openFDA | 240 requests per minute |

- **Retries.** At most three, with exponential backoff and full jitter, only for 429, 5xx and network errors. `Retry-After` is honoured.
- **Deadline.** Every tool call has an overall deadline (default 45 s), after which it returns `deadline_exceeded`. Results already gathered from other sources are kept, with `source_status` set accordingly.

### 9.2 Cache

SQLite through `aiosqlite`, at a configurable path (default: the user cache directory). It has two tables:

- **`responses`.** Raw upstream responses keyed by method, URL and normalized parameters, each with a TTL:

  | Data | TTL |
  |---|---|
  | PubMed, Europe PMC and PubTator records | 7 days |
  | Crossref, trials and labels | 1 day |
  | Search result pages | 1 hour |

- **`issued_passages`.** For each handle issued: the passage text, its SHA-256, the record version and the time issued. It is used for `checked_against: "issued"` and for detecting `version_changed`. Rows do not expire.

Deleting the cache never changes a verdict when the upstream content is unchanged. When the upstream content has changed, the cache lets the audit check against what was originally issued.

### 9.3 Configuration and logging

- **Configuration.** Settings come from environment variables through `pydantic-settings`, and all are optional:
  - `NCBI_API_KEY`
  - `NCBI_EMAIL`
  - `OPENFDA_API_KEY`
  - `CROSSREF_MAILTO`
  - `TEKMERIA_HANDLE_KEY`
  - `TEKMERIA_CACHE_PATH`
  - `TEKMERIA_LOG_LEVEL`
- **Logging.** `structlog` writes JSON to **stderr**, because stdout belongs to the stdio transport. Each tool call produces one line recording the tool, duration, upstream calls with their status and cache hit, and `source_status`.
- **What is never logged:** API keys and the handle key.

## 10. Audit view (frontend)

- **Stack:** React with TypeScript, built by Vite with `vite-plugin-singlefile` into one self-contained `audit-view.html`. There is no component library, no Tailwind and no state manager; styling is plain CSS.
- **Shared types:** TypeScript types are generated with `json-schema-to-typescript` from `schemas/audit_report.schema.json`. That schema is exported from the Pydantic models by a script that CI runs. If the schema changes, the frontend build breaks.
- **What the view shows:**
  - The summary numbers and the verdict at the top.
  - The answer, sentence by sentence, with each citation as a chip.
  - Each chip shows its verdict with an icon *and* a text label, never colour alone.
  - Activating a chip, by hover or by keyboard focus and Enter, shows the cited passage with the quoted span highlighted. For a `quote_mismatch` it shows the closest match instead.
  - Flags (retracted, preprint, version changed) appear as badges.
  - Uncited sentences are visibly marked.
- **Inside a chat (MCP App):** `audit_answer` declares `ui://tekmeria/audit-view` in its tool metadata, as the MCP Apps extension `io.modelcontextprotocol/ui` (stable 2026-01-26) specifies. The view uses `@modelcontextprotocol/ext-apps` to receive the tool result. Hosts that do not negotiate the extension get the same `structuredContent` and text.
- **Standalone page:** the same HTML loads a report embedded at build time. A GitHub Pages workflow builds the site from the demo's report output.
- **Packaging:** the built HTML ships inside the Python wheel as package data. Running the server never requires Node.
- **Tests:** Vitest with Testing Library renders fixture reports, at least one per verdict, flag and claim status.

## 11. Testing

- **`contract/`.** Hypothesis property tests, which must show that:
  - handles round-trip through encode and parse
  - changing any single character of a valid handle makes it `malformed` or `forged`
  - normalization is idempotent
  - every substring of a normalized passage matches as a quote
  - an edited substring does not match unless the only change is a typographic fold

  A table-driven test pins the verdict precedence, and unit tests cover the metric definitions, including the `null` denominators.
- **Adapters.** Recorded upstream responses (fixtures under `tests/fixtures/<source>/`) are replayed with `respx`, and the parsed records and passages are compared against snapshots with `syrupy`. The fixtures must include:
  - a structured abstract with inline markup
  - an article not yet MEDLINE-indexed
  - a retracted article, with both PubMed and Crossref signals
  - a preprint with a published version
  - an open-access full-text article
  - a trial with posted results and a linked PMID
  - a drug label with a boxed warning and several versions in its metadata
  - a PubTator response whose offsets cannot be aligned
- **Server.** An in-process MCP client over the SDK's memory transport, against the fixtures. It must:
  - list the tools and check their order
  - call every tool
  - validate each `structuredContent` against its tool's `outputSchema`
  - check the text rendering
  - exercise the `ToolError` paths and partial `source_status`
- **CI (GitHub Actions).** Runs ruff, ruff format check, pyright (strict on `contract/`, basic elsewhere), pytest, and the web build, typecheck and test. CI uses no network and no keys.
- **Live smoke tests.** Tests marked `live` run weekly in a scheduled workflow and can also be run manually. They are not part of CI.

## 12. Demo, packaging and documentation

- **Running it.** `uvx tekmeria` starts the stdio server, and `uvx tekmeria --http` serves Streamable HTTP on 127.0.0.1.
- **The demo.** `uvx tekmeria demo` runs entirely offline, with the demo key and the fixtures: search, then fetch, then audit. The planted answer contains:
  - a valid citation with a correct quote
  - a genuine handle with a misquote
  - a real PMID with a forged check code
  - a malformed handle
  - a citation of a retracted article
  - an uncited sentence

  It prints the report as text, writes `demo-report.json` (which the GitHub Pages site uses), and with `--open` opens the audit view in a browser.
- **Packaging.** A uv project on Python 3.12 or later, licensed Apache-2.0. Publishing to PyPI is optional, since `uvx --from git+…` also works.
- **`docs/CONTRACT.md`.** Documents the handle grammar, the paths, the verdicts and their precedence, the flags, the metric definitions and the versioning policy (semver; a breaking change bumps the major version, or the minor version while still 0.x). A test checks that every verdict and flag value in the code is documented.
- **README.** Covers:
  - the problem, with the citations from section 1.2
  - the contract, in brief
  - a quickstart, with configuration snippets for Claude Desktop, VS Code and MCP Inspector
  - a recording of the demo and a link to the GitHub Pages audit view
  - a transcript of a real model citing by handle
  - the architecture
  - the limits: not medical advice; public data only; the audit checks integrity, not support

## 13. Acceptance criteria

1. Every item below is met on a clean machine with no API keys and no network, except criteria 6 and 7.
2. `uvx tekmeria demo` detects all six planted cases, with the expected verdicts, flags and claim statuses, and its summary metrics match hand-computed values.
3. `tools/list` returns the seven tools in a fixed order, each with an `outputSchema`, and every tool result in the server tests validates against its schema.
4. CI passes: lint, types, Python tests and web tests.
5. The audit view renders the demo report on GitHub Pages. Keyboard navigation reaches every citation chip.
6. The audit view renders inside at least one MCP Apps host (Claude Desktop). This is checked manually and documented with a screenshot in the README.
7. A live run in Claude Desktop or VS Code, using the `cite_by_handle` prompt, produces an answer whose audit is `pass` or `warn` with zero fabricated citations. The transcript goes in the README.
8. `docs/CONTRACT.md` matches the implementation, which is enforced by the test in section 12.

## 14. Risks

| Risk | Mitigation |
|---|---|
| Upstream APIs change shape | Snapshot tests catch parser changes, and the weekly live smoke tests catch upstream drift. |
| PubTator offsets do not align with normalized text | Mark the passage's entities `unknown` instead of guessing, and keep a fixture for the case. |
| JATS full-text structure varies widely | Fall back to coarser paragraphs under `body.pN`, and record unsupported structure in logs. |
| Models copy handles imperfectly | Keep the check code short (5 characters). Report `malformed` separately from `forged`, so copy errors are not counted as fabrication. |
| MCP Apps behaves differently across hosts | Text and `structuredContent` always carry the full report, and the view is an enhancement. |
| Sentence splitting fails on biomedical text | Use fixture tests with abbreviations, decimals and units. `claims` input avoids splitting entirely. |
| Full-text licensing | Serve only the open-access subset and record the licence for each record. |
| NCBI usage policy | Send `tool` and `email`, and respect the rate limits. |

## 15. Later specs (for orientation, not commitments)

1. **Spec 2: agent and evaluation.** An agent that cites by handle, and an evaluation with models.
2. **Spec 3: workspace retrieval.** A just-in-time corpus over fetched passages, with hybrid lexical and dense retrieval and graph retrieval over `links` and entities.
3. **Spec 4: coverage.** Terminology normalization (ICD-10 and others), genomics sources, guidelines, and a diagnosis slice.
4. **Hosting** a remote server, with auth and abuse protection.

## 16. Amendments

Decisions made while implementing the project, stage by stage, and after the first live run. Where they differ from the sections above, these win.

### 16.1 Core server

- **7.1 Citation syntax.** Entries in a citation group may be separated by `;` or `,`. Backticks, asterisks and underscores around a handle are removed. A quote runs from the first quote mark after the handle to the last one, so it may contain straight quotes and brackets. A handle-shaped token outside any bracket group still counts as a citation, so no handle can vanish from the audit.
- **7.2 Placement.** A citation group that opens a sentence (`Claim one. [h] Claim two.`) belongs to the previous sentence.
- **7.3 Which text a quote is checked against.** A quote is verbatim if it matches the passage text as first issued or the passage as it is now. `checked_against` reports which one matched. The closest-match diagnostic uses the current text and is bounded: the first 200 characters of the quote, at most 120 windows.
- **7.3 Deadline.** Handle resolution gets 80% of the tool deadline. When upstream does not answer in time, the affected citations are `unavailable` and the rest of the report is still returned.
- **5.2 `peer_reviewed`.** This means "published in a journal, not a preprint". It does not promise that every article type (letters, editorials) was formally peer-reviewed.
- **6.2 Limits.** An `answer_text` whose sentences exceed the claim limits (10 citations per sentence, 1,000-character quotes, 4,000-character sentences) returns `invalid_input` with a hint naming the limits.
- **9.1 Response validation.** Each upstream response is validated before it is cached: the expected JSON shape, or the expected XML root such as `PubmedArticleSet` or a JATS `article`. An invalid body is an `upstream_error` and is never cached.
- **9.3 Settings.** `TEKMERIA_TOOL_DEADLINE_S` sets the tool deadline (default 45). An empty `TEKMERIA_HANDLE_KEY` counts as unset.
- **11 Testing tools.** Recorded responses are replayed by an httpx transport (`FixtureTransport`) and written by `RecordingTransport`, instead of `respx`. Parser tests use explicit assertions instead of syrupy snapshots.

### 16.2 Literature sources

- **6.2 `search_literature` sources.** `sources` defaults to both `pubmed` and `europepmc`.
  - **Merging.** Results are interleaved one at a time from each source. An item sharing a PMID, PMCID, DOI or preprint ID with an item already chosen is skipped.
  - **Paging.** The cursor records each source's position: an offset for PubMed, and a cursor mark plus items already consumed for Europe PMC.
  - **Counts.** `totals` gives the match count per source. `total` is the largest of them, because the sources overlap.
- **6.2 Partial failure.** If one source fails, the other's hits are returned and `source_status` marks the failed source `unavailable`. Only when every requested source fails is the result an `upstream_unavailable` error.
  - **Time budgets.** Sources are queried side by side, each within 40% of the tool deadline. Each follow-up step (fetching PubMed records for the hits, PMC companions, PubTator, Crossref) gets 15%. A source that overruns its share is reported like one that failed, so a hanging source never costs the others their results.
  - **PubMed records.** If PubMed answers the search but its records cannot be fetched, PubMed is `unavailable` and the cursor does not advance past its hits, so nothing is skipped.
  - **PubMed field tags.** A query with tags such as `[tiab]` or `[MeSH]` is sent to PubMed only, and Europe PMC is reported as `degraded`. With `sources=["europepmc"]` alone, such a query is `invalid_input`.
  - **Citable sources only.** Europe PMC is searched with `(SRC:MED OR SRC:PMC OR SRC:PPR)`, and results from other sources (patents, theses, Agricola) are dropped, because no record id scheme can cite them.
  - **Paging.** Europe PMC is read in fixed pages of 25. The cursor stores the page's `cursorMark` and the position within it.
- **8 Who is the source of record.**
  - **`pmid:` records always come from PubMed,** including hits that Europe PMC found. If PubMed cannot be reached, such hits are still listed, with `title_handle: null`, because a `pmid:` passage is only citable with PubMed's text. Europe PMC's open-access status is copied onto these hits, since PubMed does not report it.
  - **`pmcid:` and `ppr:` records come from Europe PMC search metadata,** which supplies the title and abstract sections (split on `<h4>` and `<title>` headings).
  - **Full text** for open-access articles comes from the JATS `fullTextXML` endpoint, as `body.<section>[.<subsection>].pN` passages. A section's slug is its `sec-type`, or else up to three words of its title with numbering removed. Sibling sections with the same slug get `_2`, `_3` and so on.
- **6.2 `fetch_passages`.**
  - **`full_text=true` on a `pmid:` record** adds its open-access PMC version as a second record (`pmcid:…`) right after it. It also copies Europe PMC's open-access status onto the `pmid:` record.
  - **The `unavailable` field** lists requested records whose source did not answer.
  - **A full text that fails** (an error, a body that is not a JATS article, or no answer in time) leaves that record with its metadata passages, marks `europepmc` as `degraded` and lists the article in `full_text_unavailable`. The other records are unaffected. In an audit, a `body.*` citation of such a record is `unavailable`, not `withdrawn`.
  - **`source_status`** covers `pubmed`, `europepmc`, `pubtator` and `crossref`. An enrichment failure (entities or retraction status) is reported as `degraded`, and the affected fields stay `not_checked`.
- **8 PubTator3.** Entities are attached only to PubMed title and abstract passages. Gene IDs become `NCBIGene:…` and species IDs `NCBITaxon:…`. Annotations without an identifier are skipped.
- **8 Crossref.** A record is retracted when any Crossref notice updates its DOI with type `retraction`; the newest notice gives `notice_doi`. The status is merged with PubMed's, and `sources` lists both. Audits merge Crossref's status too. DOIs are looked up side by side, and every answer that arrives within Crossref's share of the deadline is merged; Crossref is `degraded` if any is missing.
- **11 Recording fixtures.** `tekmeria record-fixtures` fails if any source reported `degraded` or `unavailable`. The recorder has already written the responses it received by then, so delete the fixture files and re-run it; otherwise a transient upstream error could stay in the fixtures.
- **15 Later stages.** The work is now delivered in five stages:
  1. Core server (done)
  2. Literature sources (done)
  3. ClinicalTrials.gov and openFDA, with `search_trials` and `search_drug_labels` (section 16.3)
  4. The audit view, as an MCP App and on GitHub Pages (section 16.4)
  5. `CONTRACT.md`, the README, the licence and the manual acceptance checks (section 16.5)

### 16.3 Trials and drug labels

- **6.2 `search_trials`.**
  - **Input.** At least one of `condition`, `intervention` or `terms` is required; otherwise the call is `invalid_input`. `statuses`, `phases` and `has_results` are filtered upstream: `filter.overallStatus`, plus `AREA[Phase](…)` and `AREA[HasResults]…` in `filter.advanced`.
  - **Hits.** A hit gives `phases` as a list instead of `phase`, because a trial can be in phases 2 and 3 at once. Hits carry no handles; citable passages come from `fetch_passages`.
  - **Paging.** ClinicalTrials.gov is read in fixed pages of 50 that hold only the hit fields. The cursor stores the page token, the position within the page, and the total, which the registry sends with the first page only.
  - **Status.** `source_status` is `{"clinicaltrials": "ok"}`. If the registry fails, the call is an `upstream_unavailable` error, since it is the only source.
- **6.2 `search_drug_labels`.**
  - **Matching.** `drug` matches openFDA's brand, generic or substance name as an exact phrase. About two thirds of labels have no harmonized `openfda` block, so for those the phrase is matched in the SPL product data elements, which name the product and its ingredients. A name containing a double quote or a backslash is `invalid_input`.
  - **Order and paging.** Labels come newest first (`effective_time` descending). Paging uses an offset, up to openFDA's skip limit of 25,000.
  - **No matches.** openFDA answers "No matches found!" with a 404, which becomes an empty result. Because openFDA has answered this for a query that does have matches, the answer is believed only when a second attempt, one second later, agrees.
- **4.3 Trial paths.** These are as specified, with two additions:
  - **`eligibility.other.N`** holds statements outside the inclusion and exclusion lists. Criteria are split on numbered or bulleted lines, and indented sub-bullets join their item, separated by "; ". Markdown escapes such as `\>` are removed.
  - **Posted results are split,** so each passage can be cited precisely:
    - `results.outcome.N` says what was measured: title, description, time frame, unit, measure type and the number analysed per group.
    - `results.outcome.N.values.M` is the Mth row of values per group.
    - `results.outcome.N.analysis.M` is the Mth statistical analysis: estimate, confidence interval and p-value.

    All of them use the outcome's title as their section label.
- **4.3 Label paths.** openFDA returns each section as one long string, so `<section_key>.N` is the Nth chunk of about 1,000 characters at most, split at sentence ends. A single longer sentence stays whole, and the chunks joined with single spaces give back the section exactly. `*_table` fields, packaging text and SPL data elements are skipped. Sections are listed in prescribing-information order.
- **5.2 Trial records.**
  - `venue` is "ClinicalTrials.gov" and `published` is the first-posted date.
  - `extras` holds status, phases, enrolment, conditions, interventions, `has_results`, `linked_pmids`, study type, official title, sponsor, and start and completion dates.
  - Study design, peer review and retraction stay `not_checked`.
- **5.2 Label records.**
  - `title` is "Brand (generic)", `venue` is the manufacturer and `published` is the effective date. A label without harmonized names is titled with the product name that opens its SPL product data elements.
  - `extras` holds brand and generic names, routes, RxCUIs, pharmacologic class (EPC, then MOA), product type, effective date, `has_boxed_warning` and the SPL document ID.
  - Study design, peer review and retraction stay `not_checked`.
- **6.2 Record IDs.**
  - **Format.** An `nct:` ID must be `NCT` plus eight digits, and a `setid:` ID must be a UUID; anything else is `invalid_input` before any request is made.
  - **Case.** IDs are matched case-insensitively and returned as the upstreams spell them: NCT, PMC and PPR IDs in upper case, set IDs in lower case.
  - **Merged trials.** An obsolete NCT ID that ClinicalTrials.gov merged into another study (listed in `nctIdAliases`) returns that study, under its current ID.
  - **Versions.** A version in a requested record ID is ignored and the current version is fetched. The audit's `version_changed` flag reports any difference.
- **9.1 Hosts.** ClinicalTrials.gov is limited to 50 requests per minute and openFDA to 240 per minute. Without `OPENFDA_API_KEY`, openFDA also allows only 1,000 requests per day. Trial records request only the modules they use, leaving out locations, baseline data and adverse events.
- **9.2 Cache.** Trial and label records are cached for 1 day and search pages for 1 hour.

### 16.4 Audit view

- **10 Shared types.** `python -m tekmeria.contract.schemas` writes `schemas/audit_report.schema.json` from the Pydantic models. A Python test fails while the committed schema is stale, and another checks that the view's test fixtures are valid reports. The view generates its TypeScript types from the schema before every type-check, test run and build. The generated file is not committed, so a model change the view does not follow breaks `tsc`.
- **10 One HTML file, committed.** `npm run build` writes `src/tekmeria/ui/audit-view.html` (about 630 KB, 170 KB gzipped, mostly React and the ext-apps client). The file is committed, so the package works without Node, and `uvx --from git+…` installs it too. CI rebuilds it and fails if the committed file differs; the build is reproducible.
- **10 Embedding a report.** The page holds an empty `<script type="application/json" id="tekmeria-report">`. For a standalone page, Python fills it with a report: `tekmeria.ui.standalone_page()` escapes every `<` in the JSON so no string can close the tag. "Embedded at build time" therefore means when the site is built, not when Vite runs. This keeps one HTML file for both uses.
- **10 Where the view gets its report:**
  - an embedded report is shown first;
  - inside a frame, the view connects to the MCP Apps host and shows the `audit_answer` result, or the tool's error text;
  - a top-level page without a report explains how to get one.
- **10 Showing a citation.** Details open below the chip, in the page flow. Hovering opens them after a short pause (200 ms), so sweeping the mouse across the answer does not move the page under the cursor. A click, or focus and Enter, pins them open; the next click closes them, and so does Escape. The marked quote is scrolled into view inside a long passage. They do not float: inside a chat the view is an iframe sized to its content, so a floating popover would be clipped. The quote is marked in the passage using the same whitespace and typographic folding as the audit; for a `quote_mismatch`, the closest match is marked instead. When an accepted quote matched only the text as first issued, a note says the current text has changed, rather than showing the passage unmarked without explanation.
- **10 Flags and failures.** Flags (retracted, preprint, version changed) show an icon and a label on a solid badge, with retracted in the strongest tone, so a retracted source never reads as a plain OK. A report the view cannot draw (for example, one with a verdict from a newer server) shows an error message instead of an empty frame.
- **10 Inside a chat.** The server uses the SDK's `Apps` extension to serve `ui://tekmeria/audit-view` as `text/html;profile=mcp-app` and to advertise `io.modelcontextprotocol/ui`. `audit_answer` keeps its place in the fixed tool order and carries `_meta.ui.resourceUri`, plus the older flat `_meta["ui/resourceUri"]` key that some hosts still read. Hosts without the extension get the same structured content and text.
- **12 Demo output.** `tekmeria demo` writes files only when asked:
  - `--json-out PATH` writes the report as JSON;
  - `--html-out PATH` writes the audit view with the report embedded;
  - `--open` opens the view in a browser, using a temporary file when no `--html-out` is given.

  Writing `demo-report.json` unasked would drop a file in whatever directory `uvx` runs from.
- **11 CI and Pages.**
  - CI gains a `web` job (type-check, Vitest, build and the drift check above) and a check that the wheel contains `tekmeria/ui/audit-view.html`.
  - A `pages` workflow publishes `tekmeria demo --html-out site/index.html` and the JSON report to GitHub Pages on every push to `main`. It needs Pages set to "GitHub Actions" in the repository settings.

### 16.5 Documentation and acceptance

- **12 Where it lives.** The repository is `github.com/PedroMarkovicz/tekmeria`. The README installs from it with `uvx --from git+https://github.com/PedroMarkovicz/tekmeria tekmeria`, and the Pages site is `pedromarkovicz.github.io/tekmeria`. Publishing to PyPI stays optional. While the repository is private, the `pages` workflow runs only on demand (`workflow_dispatch`): Pages needs a public repository or a paid plan.
- **12 Licence.** Apache-2.0, with `LICENSE` (the unmodified Apache text) and a `NOTICE` naming the copyright holder. Both ship in the wheel (`dist-info/licenses/`) and in the sdist, and `pyproject.toml` declares them with `license-files`.
- **12 `docs/CONTRACT.md`.** The test checks every value the code can produce, not only verdicts and flags: schemes, passage paths, claim statuses, overall verdicts, `fail_on` values and metric names. It also checks that the handle regular expression is quoted verbatim, that verdicts are listed in precedence order, and that the default `fail_on` is stated.
- **12 The README's demo "recording".** This is the demo's audit text, verbatim, plus a screenshot of the standalone audit view (`docs/assets/audit-view.png`). A test fails if the text no longer matches what `tekmeria demo` prints. Other README tests check the tools table, the documented settings, the CLI flags it mentions and the files it links to. Every reference the README cites (spec 1.2) was checked against its source on 2026-10-07.
- **13 `docs/ACCEPTANCE.md`.** It lists each acceptance criterion with the test or workflow that checks it, and a test fails if a named test disappears. Criteria 6 and 7 (the view inside a real MCP Apps host, and a live model run) are manual. They follow the checklist in that file and are marked done only with real material: a screenshot and a transcript from an actual run, never a reconstruction.

### 16.6 After the first live run (2026-10-07)

The first live run of acceptance check B (`docs/live-run.md`) failed its audit with one forged citation. All 13 real citations were genuine and all 5 quotes verbatim. Two changes followed, and the second run met the criterion (`warn`, 16 of 16 citations genuine, none fabricated):

- **6.3 No example handles in instructions.** The `cite_by_handle` prompt and the server instructions showed a real-looking handle, `pmid:30831578/abstract.7~7hq3k`. The model repeated it in its answer, and the audit counted it as forged, because a handle-shaped token anywhere in the text is a citation (16.1). The instructions now show the pattern `pmid:<id>/abstract.<n>~<code>`, which cannot be read as a handle, and a test keeps every instruction text free of handle-shaped tokens.
- **7.2 Markdown layout.** Bold lead-ins such as `**Danish nationwide cohort (2019).**` split badly: their closing `**` was left on the next sentence, and a label without a full stop merged with the text after it.
  - **The rule now.** Headings and bold runs that open a line are sentences of their own, and the `#`, `**` and `__` markers are removed from sentence text.
  - **Nothing is dropped.** A first version of this fix dropped such lines as layout. The second run's answer showed the loophole: it opened with `**No.**`, its actual answer. Dropping bold text would let a model hide an uncited claim from the audit, so these lines stay sentences and count as uncited unless they carry a citation.
  - **The cost.** Answers with headings get `warn` more often; that is the conservative side. On the first run's answer, the result is 19 sentences, 7 uncited and 14 citations, now cleanly split.
  - **Line breaks.** A line break also ends a sentence, as before, which keeps list items apart.
- **Contract version.** It stays `0.1.0`: nothing has been released, and both changes narrow what counts as a claim without changing any field, verdict or metric definition.

### 16.7 Cleanup pass

This pass closed the minor findings that the reviews of 16.1 to 16.5 deferred.

- **7.2 Reading free text.**
  - Citations written after a full stop now count towards the earlier sentence's limit of 10; before, they could exceed it.
  - A quote may be in single or curly quotes, or follow the handle without a space. Punctuation right after a handle is ignored.
  - A bracketed web address is plain text, not a `malformed` citation.
  - An answer with no sentences is `invalid_input`; before, it audited as `pass`.
- **6.2 Text output.**
  - Search and fetch text names any source that is not `ok`.
  - A search hit without a handle says to fetch it before citing.
  - A record requested twice, in another case or version, comes back once.
  - A PubMed record's full-text companion adds only body passages; title and abstract come once, from PubMed.
- **8 Registries.**
  - A query ClinicalTrials.gov rejects (HTTP 400) is `invalid_input`, with the registry's own message.
  - Set IDs are lower case everywhere.
  - A malformed study entry is an `upstream_error`, not `internal`.
- **9 Infrastructure.**
  - Two first runs racing to create the handle key agree on one key.
  - Settings come from the environment only. A `.env` file made the key depend on the starting folder, so handles issued under another key would read as `forged`.
  - The cache uses WAL with a 5-second busy timeout, and purges expired responses when it opens; passages as issued are kept.
  - Each tool call logs one line with its upstream calls (host, status, cache hit) and `source_status`, as 9.3 always asked. Errors carry their traceback.
  - Logs go to stderr even before configuration.
- **10 Audit view.**
  - Percentages show 100% or 0% only when exact.
  - Quote highlighting uses Python's whitespace set and works on text not stored in NFC.
  - A cancelled audit says so instead of waiting.
  - The verdict is the page's `h1`. An empty `fail_on` reads "nothing", and a report without sentences says so.
  - `--open` says when no browser opened.
- **CI.**
  - Every workflow declares `contents: read`.
  - The `pages` workflow never cancels a deployment mid-way. When it is turned back on, it runs after CI passes on `main` (`workflow_run`), not on every push (this replaces 16.4).
- **Not changed, by decision.**
  - **Cross-page duplicates.** The cursor would have to carry every key already shown. Documented in the README's limits.
  - **PubMed book chapters.** They need a new record kind, a contract change for a later spec. Documented in the README's limits.
  - **`peer_reviewed` for letters and editorials.** Its meaning was settled in 16.1 and is now stated in `docs/CONTRACT.md`.
  - **Documentation tests.** They already pin table rows and quoted values; stricter placement checks would cost more than they catch.
- **Already fixed earlier.**
  - PMCID and preprint ID case (`canonical`, 16.3).
  - The `checked_against` wording and the `results.outcome` paths (16.5).
- **Contract version.** It stays `0.1.0`: nothing has been released, and no field, verdict or metric changed meaning.

### 16.8 The name (2026-10-07)

The project was called medcite until the cleanup pass (16.7). A paper of the same name, *MedCite: Can Language Models Generate Verifiable Text for Medicine?* (Wang et al., Findings of ACL 2025), works on medical citation generation, the same field. Keeping the name would confuse readers and searches, so the project is now **tekmerion**: Aristotle's *tekmerion* is a conclusive sign, evidence that cannot be otherwise (*Rhetoric* I.2).

- **What changed.**
  - The package, the command and the repository are `tekmerion`.
  - Settings are `TEKMERION_*`, and the audit view is `ui://tekmerion/audit-view`.
  - The key and cache folders are named `tekmerion`.
  - The public demo key is `tekmerion-demo-key-public-not-secret`, so every demo handle in the documents was re-issued under it.
- **What did not change.** The handle grammar, the verdicts, the flags, the metrics and the contract version (`0.1.0`).
- **History kept as written.** The transcripts in `docs/live-run.md` keep the old name. A test checks that it appears nowhere else.
- **Existing installations.** A key created under the old name sits in the old folder. Move the folder (the user data folder named medcite, for example `%LOCALAPPDATA%\medcite` on Windows) to the new name, or handles issued before the rename read as `forged`.

### 16.9 Pre-release pass

- **4.4 The key file.** The handle key and its temporary file are created readable by their owner only (mode `0o600` on POSIX), also on a drive without hard links. Before, the fallback used the default permissions, and the temporary file was briefly readable by others.
- **9.3 What the logs keep.** A `tool_error` line keeps the error's message only for `upstream_unavailable`, `deadline_exceeded` and `internal`. Other messages can echo the request (a query, a record ID) or an upstream URL, so their lines keep only the code.
- **CI.** The dormant Pages trigger deploys only after CI passed on a push to `main`, and checks out the commit CI tested. The old-name guard (16.8) reads every tracked file and skips binary ones. Every CI job has a 20-minute time limit, so a hung step fails instead of running for hours.

### 16.10 Planted-error evaluation

`tekmeria evaluate` measures the audit's decisions offline and reproducibly, for the technical note.

- **Records.** Seven real records: a cohort study, a retracted paper, an open-access article with its full text, a preprint, a trial and a drug label.
  - They hold 178 passages: the drug label has 101, the trial 49 and the literature records 28 (16.15 replaced the open-access article: 213 passages, 63 from the literature).
  - They are fetched once through the evidence service from the demo's recorded responses, then served from memory, so every case is independent of how the audit batches its lookups.
- **Ground truth.** A reference oracle, `evaluation/oracle.py`, decides what each case plants. It is written from sections 4.1, 4.4 and 4.5 and shares no code with the audit:
  - it issues and forges handles;
  - it checks the grammar;
  - it decides whether a planted quote is in its passage.

  A bug in the audit's comparator or codec therefore cannot reshape the cases that would expose it. A misreading of the spec itself would be shared by both.
- **Cases.** 17 categories, each planting one kind of error or none, generated from a seed:
  - genuine citations, with verbatim quotes and with quotes reformatted (extra spaces, typographic dashes);
  - quotes with a changed number, an inserted "not" or a swapped word;
  - forged check codes, paths and record IDs;
  - malformed handles;
  - passages and records that do not exist, and a source that is down;
  - retracted papers, preprints and older record versions;
  - a forged handle hidden inside an unclosed quote.

  **How draws work.** Draws go through each pool without replacement, so a category repeats a case only when its pool is smaller than the number of cases. With 25 per category:
  - the preprint has 2 distinct cases;
  - the retracted paper has 5;
  - the unavailable source has 9.

  **Made-up citations.** The withdrawn and unavailable cases cite made-up paths, made-up records and a record treated as unreachable (`pmid:40881072`).
- **Two modes.** Each case is audited as structured claims, and as answer text in a random citation style from section 7.2: brackets, quote styles, Markdown wrapping, citations after the full stop.
  - The hidden-handle case runs on answer text only.
  - The two audits of a case use the same planted citations, so they are not independent observations.
- **Scoring.**
  - A case is correct only when every citation gets its planted verdict and exactly its planted flags.
  - The report gives, per category, the results and the number of distinct cases.
  - Its confusion matrix sets planted against given verdicts. The column "missed" counts planted citations the audit never reported; the row "unplanted" counts citations the audit invented.
  - It also gives precision and recall per verdict, and the planted citations per record.
  - The command exits 1 if any case fails, and CI runs it.
- **What it does not exercise.**
  - **Resolution.** The withdrawn and unavailable categories get their resolution from the evaluation's own resolver. They check only how the audit maps a resolution to a verdict. The evidence service's own resolution is covered by the server tests and the demo.
  - **Text as first issued.** Quotes are checked against the current passage text only: the resolver gives no text as first issued, so `checked_against: issued` is never reached.
  - **Support and model behaviour.** Nothing here measures support, or how often models make these errors; those need model runs.
- **Sensitivity.** Tests break the audit as a real bug would, and require the evaluation to fail:
  - a comparator that reads only the first 40 characters of a quote, also put where the generator could share it;
  - a check code that ignores the path;
  - dropped flags;
  - a resolver whose sources never answer;
  - an audit that loses a citation.

  A category that cannot be planted at all stops the run with an error instead of looping. Before the reference oracle, the shared comparator bug scored 825/825.

### 16.11 A stronger evaluation

A review of the technical note found that the 16.10 evaluation missed two kinds of fault. A comparator that ignored letter case passed every case, and so did one that ignored punctuation, because no planted edit touched either. Nothing scored claim status, metrics or the overall verdict either. This stage closes both gaps and measures what remains.

- **Ten more categories (27 in all).**
  - Edits that change one biomedical detail and keep almost every character: a moved decimal point (97.6 to 9.76), a flipped comparison sign, a changed unit (mg to g), an added minus sign, and a changed letter case.
  - Verbatim quotes written in typographic variants that section 4.5 folds back: the other apostrophe, other double quote marks (structured claims only, since answer text cannot carry them inside a quote), and accents in decomposed form.
  - A forged handle written outside brackets (answer text only), and a note written inside a citation entry (`[handle (Table 2)]`), which is not a handle and so is `malformed`.

  The ten categories rest on the same seven records. Their pools are smaller than the older categories': 13 passages carry an apostrophe, 10 double quote marks and 13 a comparison sign. Only one passage has an accented letter (the "ï" of "naïve" in the trial record), so the decomposed-accent category rests on that single character.
- **Whole answers.** The cases that can be written as text are also put, four at a time, into multi-sentence answers. An answer may open with a Markdown heading, give a claim a bold lead-in, and end with an uncited sentence. Answers of genuine citations only, without that layout, also cover the `pass` verdict.
  - The oracle derives the expected result from the contract's sections 7 to 9: each sentence's status, every citation's verdict and flags, the five metrics and the overall verdict (with the default `fail_on`).
  - An answer is correct only when all of these match. Faults in claim status, metrics or the overall verdict leave every citation right, so only whole answers catch them. Tests show three such faults (an overall verdict that never warns, a wrong claim status, a wrong metric) that pass every planted case and fail whole answers.
  - The report adds a "whole answers" line and table, with the overall verdicts planted. The command fails if any answer is wrong.
- **Mutation score.** `python -m tekmeria.evaluation.mutants` measures how much of the audit the evaluation exercises.
  - It changes one thing at a time inside the functions of `contract/audit.py`, `citations.py`, `handles.py` and `normalize.py`: a comparison negated or moved across its boundary, `and` and `or` swapped, a `not` removed, a boolean flipped, an integer increased by one.
  - It runs the evaluation against each change in its own process. A change is killed when the evaluation then fails.
  - Out of scope, so never changed: the diagnostic `closest_match`, the `check_handles` tool, the key-length check, the cursor signature, and `parse_record_id` and `RecordRef.at`. The last two serve only the evidence service when it issues handles; a change there breaks the loading of the snapshot, not a planted case.
  - A change counts as killed whether the evaluation reports a wrong result or crashes inside the audit.
  - Result: 72 of 79 changes killed. Three survivors change nothing for any record the sources can build:
    - two changes to the `preprint` rule (`record.kind == "preprint" or peer_reviewed is known False`): one turns the `or` into `and`, the other makes its second half unsatisfiable. Both parsers set the kind and `peer_reviewed` from the same fact, so the two signals never disagree. Both changes would be faults only for a record whose signals disagree;
    - a bold marker that is removed later anyway.
  - The four others are faults the evaluation misses, and they are listed as such:
    - `checked_against`, which it does not score (16.10);
    - an empty quote (two changes);
    - the sentence text around a plain `[1]` bracket.
  - The `mutants` workflow runs it on request; at about 80 runs of the evaluation, it is too slow for every push.
- **Check codes against OpenSSL.** A test computes the HMAC-SHA256 of the four documented locators with the `openssl` command, then takes the first 25 bits as five base-32 digits, and compares the result with the documented check codes and the oracle's. The HMAC comes from an implementation that shares no code with this project. The truncation and encoding of section 4.4 are written again in the test, by the same author, so they are confirmed only against the documented examples. The test is skipped where `openssl` is missing.
- **Contract wording.** Section 5 said copy errors land in `malformed`, so they are never counted as fabrication. That holds only for a copy error that breaks the grammar. A copy error that keeps it, such as one changed check-code character, reads as `forged`: the server cannot tell it from a made-up handle. Section 5 now says so. Behavior is unchanged.

### 16.12 A second review of the evaluation

The note's second review found that every fault the evaluation was shown to catch had been chosen by hand, and that others of the same kind passed unseen: a comparator that used NFKC, one that ignored accents, one that ignored whitespace, and one that had lost the fold of the minus sign, the em dash or a quote mark. It also found that Table 3 of the note could not be reproduced from the repository, and that the mutation score counted crashes and failed loads as kills without saying so.

- **Five more categories (32 in all).**
  - `ok_quote_folded` writes one of the five dashes that section 4.5 folds (U+2010, U+2011, U+2013, U+2014, U+2212) in place of a hyphen, each case taking the next dash in turn.
  - `ok_quote_folded_marks` does the same for the eight quote marks (U+2018, U+2019, U+201A to U+201D, U+201E, U+201F). It runs on structured claims only, since answer text cannot carry quote marks inside a quote.
  - `quote_accent_added`, `quote_compatibility_form` and `quote_space_removed` each change one detail that a lenient comparator would accept: a vowel given an accent, a digit written as a superscript (NFKC would read it as the digit), and a space removed between two words.
  - A variant category now draws again when its rewrite leaves the quote unchanged, so it can never plant a plain verbatim quote.
- **Paired answers.** Besides mixed and clean answers, each category's first text case is put between two genuine citations. The own effect on the overall verdict of every category that can be written as answer text (30 of 32; the two quote-mark categories run on structured claims only) is then scored at any size, and all four overall verdicts are reached even with few cases per category. With the default `fail_on`, a mismatched or withdrawn citation alone still gives `pass`, as section 9 said then (16.13 changed this: it now gives `warn`).
- **Injected faults, committed.** `python -m tekmeria.evaluation.faults` holds the faults, each defined exactly in code: six lenient or truncating comparators, the removal of 14 folds of the oracle's table, a no-break space not read as whitespace (deleting its fold entry changes nothing, since whitespace normalization already reads it as a space), a check code that ignores the path, dropped flags, and four wrong report rules. It checks that the evaluation passes before injecting anything, restores each fault afterwards, and prints a table of planted cases and whole answers still correct. A fault the snapshot cannot show is listed with its reason (`NOT_EXERCISED`): today only the ellipsis fold, since no passage holds an ellipsis. The command exits 1 if any other fault goes uncaught, and CI runs it with 8 cases per category, enough for every dash and quote mark to appear.
- **Mutation outcomes by kind.** Each mutant's child process reports what happened: survived, wrong result, crash, or not loaded (the snapshot itself failed to load, so the evaluation never judged the mutant). A timeout is a kill too. The score leaves unloaded mutants out and splits kills by kind: 71 of 78, 52 by a wrong result and 19 by a crash; one more mutant (the check code's mask) is not evaluated. Before any mutant runs, every target is reloaded unchanged and must still pass. String and regular-expression constants are not mutated, which the report states.
- **One evaluation entry point.** `evaluate_snapshot` in `evaluation/run.py` generates and audits the cases for a loaded snapshot; the command, the fault harness and the mutant runner all use it.

### 16.13 A third review: misquoted answers and invisible characters

The note's third review found two gaps in the audit itself, not only in its evaluation.

- **9 A sentence cited only by invalid citations warns.** Before, `warn` came only from uncited sentences and retracted sources, so an answer whose every citation was misquoted or withdrawn, with a sentence coverage of 0, got `pass` under the default `fail_on`. A sentence whose citations are all invalid (`invalid_only`) is now a reason for `warn`, like an uncited one. `fail_on` is unchanged: forged and malformed citations still fail, and a misquote or a withdrawn record still does not, unless a deployment adds them.
- **4.5 Invisible characters and five more variants.** For comparison only:
  - The soft hyphen (U+00AD), the zero-width space (U+200B), the word joiner (U+2060) and the zero-width no-break space (U+FEFF) are removed. Publisher full text and drug labels can carry soft hyphens and zero-width characters that a quote naturally omits, and none of the source parsers strips them, so a verbatim quote of such a passage would have been a mismatch. None of these characters appears in the seven recorded records, so the evaluation plants them only in quotes; the passage side is pinned by a unit test.
  - The figure dash (U+2012), the horizontal bar (U+2015) and the fullwidth hyphen-minus (U+FF0D) become a hyphen. The modifier letter apostrophe (U+02BC) and the prime (U+2032) become an apostrophe.
  - Passage text is still issued as it was; only the comparison changes, and it stays idempotent.
- **Evaluation.** The fold categories now cycle through the eight dashes and the ten quote marks. A new category, `ok_quote_invisible`, writes each removed character, in turn, inside a word of a verbatim quote (33 categories in all). The fault harness adds a fault for each new fold, one for each removed character, and one for the earlier rule under which invalid-only sentences did not warn (37 faults; 36 caught, the ellipsis fold still the one that cannot be planted). CI runs the harness with 10 cases per category, so every dash and quote mark appears.
- **Contract version.** It stays `0.1.0`: nothing has been released (16.8). The change to section 9 would otherwise be breaking, since a client that treated `pass` as final would now see `warn` for answers it used to accept.

### 16.14 Any invalid citation warns

The final review of 16.13 found that a sentence citing a genuine passage and, beside it, a misquote still gave `pass`: the sentence counted as cited, and section 9 only warned on sentences, never on citations. A made-up quote could therefore sit next to a genuine citation in an answer that passes.

- **9 Any citation that is not `ok` warns.** After `fail` and `incomplete`, an answer is `warn` if any sentence is uncited, any citation is not `ok`, or any `ok` citation is retracted. `pass` now means what a reader would assume: every sentence is cited, and every citation is genuine, still present upstream, verbatim if quoted, and not from a retracted record. The rule covers misquotes and withdrawn records, and also forged or malformed citations when a deployment removes them from `fail_on`. An `invalid_only` sentence is one case of it, so the code no longer needs its own clause. `fail_on` is unchanged.
- **Evaluation.** A new category, `invalid_beside_valid`, cites a genuine passage and, in the same sentence, a misquote or a withdrawn record, in turn (34 categories in all). At seed 0, its paired answer is the one whole answer whose verdict the new rule changes. The fault harness keeps the rule before 16.13 as a fault and adds the rule of 16.13 as another (38 faults; 37 caught). With 10 cases per category, as CI runs it, only the paired answer of the new category catches the second: a mixed answer reaches `pass` under that rule only if its other cases are all genuine and it has no uncited line, and the draws for seed 0 give none.
- **Contract version.** It stays `0.1.0`: nothing has been released (16.8).

### 16.15 Fixtures the repository may redistribute

A licence check before making the repository public found that the recorded fixtures held text the Apache License cannot cover.

- **The open-access article.** Its full text (PMC13425182, JAMA Network Open) was CC BY-NC-ND 4.0, whose notice forbids alteration and commercial use, including text and data mining. It is replaced by a CC BY 4.0 article: Jiao et al., PLoS Medicine 2025 (PMID 41187138, PMC12585062). The scenario's open-access search now asks Europe PMC for `LICENSE:"cc by"` and for 2020 to 2025, and its choice of hit requires a `cc by` licence. A 2026 article was the first candidate, but PubTator had not annotated it yet and the recorder refuses degraded results; an article from 2025 or earlier has also settled upstream. Only the open-access calls were re-recorded; every other fixture is unchanged.
- **Search abstracts.** The recorder removes, from Europe PMC search results, every abstract whose licence is not CC BY or CC0, except in lookups of one record by ID, which the demo and the evaluation fetch. Applied to the existing fixtures, this removed 53 abstracts and changed no test or evaluation result.
- **What stays.** The scrub covers Europe PMC search results only; PubMed and PubTator responses keep their abstracts. They hold 16:
  - 4 of records the demo, the tests and the evaluation fetch: the cohort study, the retracted paper and the in-process record, under their publishers' copyright, and the CC BY article;
  - 6 of search results Europe PMC lists as CC BY;
  - 6 of search results under publisher copyright, which the search tool completes from PubMed. Two of them are among the abstracts the scrub removed from Europe PMC results.

  Removing those six would need the recorder to tell a search's PubMed lookups from a fetch (16.16 removed them, with the other search results' PubMed abstracts). NOTICE lists every source and its terms, and attributes the CC BY works; a test checks that it names the recorded article and preprint.
- **Tests.** Every recorded full text must carry a CC BY or CC0 licence, and no recorded search may keep an abstract the recorder would remove. The contract's example handles must name passages of the snapshot.
- **Evaluation.** The snapshot grows from 178 to 213 passages, 63 of them from the literature instead of 28, so the label and the trial weigh less. Every planted case and whole answer is still scored correct.

### 16.16 PubMed abstracts only of fetched records

16.15 left 16 PubMed abstracts in the fixtures, 6 of them search results under publisher copyright, which the search tool had completed from PubMed. They are removed.

- **The rule.** Recorded PubMed responses keep an abstract only for the records the demo, the tests and the evaluation fetch: the cohort study, the retracted paper, the in-process record and the open-access article (`fetched_pmids`). PubMed carries no licence, so a rule by licence cannot be applied while recording; a rule by use can. It also removes the abstracts of 6 search results Europe PMC lists as CC BY (16.17 brought those back).
- **The recorder.** `record-fixtures` ends with `strip_abstracts`, which rewrites the recorded PubMed fetches and leaves the rest of each record intact. Applied to the existing fixtures, it changed 6 files and removed 15 copies of 12 abstracts. No test, evaluation or `tekmeria demo` result changed. The server run with `--demo` does change: a search hit's preview is the first passage of its PubMed abstract, so the 12 search hits whose abstracts were removed now show no preview there (16.17 restored the six that are CC BY).
- **Tests.** A test reads every recorded PubMed fetch with an XML parser, independently of the recorder's step, and requires that only fetched records carry an abstract or another-language abstract, in journal and book records alike; PubTator responses, which carry the abstract's text too, may cover only fetched records.
- **What stays.** 4 PubMed abstracts (10 since 16.17): three under their publishers' copyright (the cohort study, the retracted paper and the in-process record), which the demo and the evaluation need, and the CC BY article.

### 16.17 PubMed abstracts of open-licence search results

16.16 left the `--demo` server's search previews empty for 12 search hits. Six of them are articles Europe PMC lists as CC BY, whose abstracts the fixtures already redistribute in the Europe PMC search results, so their PubMed abstracts come back.

- **The rule.** Recorded PubMed responses keep an abstract for the records the demo, the tests and the evaluation fetch, and for those the recorded Europe PMC searches list as CC BY or CC0 (`abstract_pmids`, from `fetched_pmids` and `open_licence_pmids`). The licence is read from Europe PMC, since PubMed carries none.
- **No re-recording.** The six PubMed fixtures that 16.16 changed were taken back from git as recorded (commit `8320ef4`) and stripped by the new rule. Two come back exactly as recorded; the other four are unchanged from 16.16. The abstracts of 40864500, 41021570, 41170572, 41441698, 42506649 and 42794267 return, the four CC BY hits of the open-access search show their previews again, and so do the two on the second page of the Europe PMC search for the demo question. The six search hits under publisher copyright still have none. 10 PubMed abstracts now stay: the 4 of fetched records and these 6.
- **Tests.** The guard test now also requires that every CC BY or CC0 search result whose Europe PMC record has an abstract keeps its PubMed abstract, reading the licences without the recorder's helpers; PubTator responses may still cover only fetched records.

### 16.18 Release preparation

- **Citation metadata.** `CITATION.cff` names the software, its version, licence and repository, and the author with an ORCID iD; Zenodo and GitHub's "Cite this repository" read it. A test keeps its title, version, licence and repository equal to `pyproject.toml`'s, and checks the ORCID iD's check character. The DOI is added once Zenodo has minted it.
- **Changelog.** `CHANGELOG.md` opens with the package version; its first entry is the 0.1.0 release notes.
- **Publishing.** A published GitHub release runs `release.yml`. The build job checks that the tag is `v` plus the package version, runs the tests and builds the package; the publish job, the only one with an identity token, waits in the `pypi` environment for the maintainer's approval and uploads to PyPI by trusted publishing. No PyPI password or token exists. On GitHub's free plan the environment's required reviewers need a public repository, so the environment is set up after the repository goes public. The order before the first release matters: create the `pypi` environment with the maintainer as required reviewer (with self-review allowed, and tags allowed to deploy), register the PyPI pending publisher, and turn on Zenodo's archiving; a release published before the environment exists would make GitHub create it unprotected, and Zenodo archives only releases published after it is turned on.
- **Wording.** The README's note on re-recording no longer says the fixtures hold only redistributable text: three fetched abstracts remain under their publishers' copyright (16.16).
- **Pinned actions.** Every workflow action is named by its commit hash, with the version in a comment: a tag can be moved to other code, a commit cannot. This matters most for the release workflow, which may publish. A test refuses an action named by tag.
- **Dependency updates.** They are applied by hand, prompted by GitHub's security alerts; there are no scheduled update pull requests. An update of the audit view's packages needs the bundled view rebuilt with it, and a pinned action needs its new commit checked.
- **Security policy.** `SECURITY.md` asks for private reports through GitHub, and says what is by design: the 25-bit check code, the public demo key, and that the audit does not check support.

### 16.19 The README as the project's front page

Before the first release, the README was rewritten in the layout the author uses across projects, in a plainer register for research software: no emoji in headings.

- **Layout.** A centred hero (banner, one-line thesis, a button to the demo's audit view, framework badges, section links, the audit view's screenshot), then: an overview that opens with what the software is and whom it is for, and ends with its status; a quickstart; a results table with its caveats; how a citation works; the architecture; the demo; the evaluation; usage; development; what the project cannot tell you; contributing and support; citing; data and licence.
- **What the layout follows.** Studies and guidelines for research software: a statement of need, an audience and a status (the items READMEs most often lack), a quickstart, results with the commands that reproduce them, how to report a problem, how to cite. In six research repositories read for comparison (AlphaFold, nnU-Net, scispaCy, ESM, PaperQA and BioMCP), the first sentence says what the software is and the first install or quickstart heading comes within the first 15% of the file; this README's was at line 502 of 696 and is now at line 69. None of the six uses emoji in headings or Mermaid diagrams.
- **What moved or folded.** The highlights grid is gone: it repeated the overview and the results. The three low-level diagrams (a question to an audited answer, the evaluation, a push to a release) are in `docs/DESIGN.md`; the README keeps the order of the audit's checks and the architecture. The evaluation's full output, the host configurations and the environment variables are in collapsed sections, which GitHub and PyPI both render. Diagrams are Mermaid, which GitHub renders; PyPI shows them as code.
- **Banner.** `docs/assets/banner.png` is a screenshot of `docs/assets/banner.html`, whose header gives the command; its fonts load from Google Fonts at render time. Its first handle is one of the contract's demo examples; the trial handle is shortened, and the forged one differs from the first by its last character.
- **Tests.** The README tests read HTML links and images as well as Markdown ones, so every target is still checked to exist and to be absolute; they also require the banner's source beside it, plain-text headings, and an explicit anchor for every section link, since PyPI gives headings no ids. The numbers the highlights and the results repeat are compared with the evaluation's output and the fault list, and the framework badges with the versions the project pins. The tools table, the settings table, the demo's output and the evaluation's output are still compared with the code.
- **Numbers no test derives.** Measured at this commit: seeds 1 to 10 at 25 cases per category are all correct, and seed 0 at 200 cases per category gives 12,800 audits and 1,832 whole answers, all correct (`tekmeria evaluate --seed N --per-category N`); the mutation analysis kills 71 of 78 mutants, 52 by a wrong result and 19 by a crash (`python -m tekmeria.evaluation.mutants`).
- **Related systems.** The overview names three systems that also put trust in the tool rather than the model (signed tool receipts, numbers checked against the records they name, a genome-writing tool layer over MCP) and says what tekmeria adds: the cited identifier itself is authenticated. The support note cites a study in which verbatim quotes often failed to support their claims. The README claims a design, not a first.
- **Register.** The thesis line says citations can be checked, not that they cannot be faked: the check code is sized against guessing, not against a determined attacker (CONTRACT section 1.2), and a genuine handle can still sit under a claim its passage does not support.
- **The demo link.** The README links the audit view on GitHub Pages, and a release freezes the README into the package page. The release workflow therefore requests that page and stops if it does not answer, so Pages is enabled before the first release (16.18).

### 16.20 The Pages trigger, switched on with the public repository

- **Trigger.** The `pages` workflow runs when the `ci` workflow completes on `main`, and still on request. Its job already required that CI had succeeded on a push, and already checked out the commit CI tested (16.9). This replaces the on-demand-only trigger of 16.5.
- **When.** The trigger was added only once the repository was public and Pages was set to "GitHub Actions". Before that, every push to `main` would have ended in a failed deployment.
- **By name.** `workflow_run` finds CI by its workflow name, so a test keeps `ci.yml` named `ci`: after a rename, the demo page would stop updating without any run failing.

### 16.21 The name, a second time (2026-10-13)

On the day the repository became public, an unrelated project published a package named `tekmerion` on PyPI, with a public repository of the same name. It is a framework for auditable AI-assisted research, a neighbouring field. `pip install tekmerion` installs that package, and its import name was this project's. Nothing had been released yet, so the project took the plural of the same word and is now **tekmeria** (*tekmeria*, sure signs).

- **What changed.**
  - The package, the command and the repository are `tekmeria`.
  - Settings are `TEKMERIA_*`, and the audit view is `ui://tekmeria/audit-view`.
  - The key and cache folders are named `tekmeria`.
  - The public demo key is `tekmeria-demo-key-public-not-secret`, so every demo handle in the documents was re-issued under it.
  - The demo page moved with the repository, to `https://pedromarkovicz.github.io/tekmeria/`.
- **What did not change.** The handle grammar, the verdicts, the flags, the metrics, the contract version (`0.1.0`) and every result of the evaluation.
- **History kept as written.** Section 16.8 keeps the name it gave. The old-name guard now covers both earlier names: the first may appear only in the transcripts and in 16.8, the second only in 16.8 and here.
- **Existing installations.** A key created under the old name sits in the old folder. Move the folder (the user data folder named `tekmerion`) to the new name, or handles issued before the rename read as `forged`.
- **Installing.** The README installs from the repository's address, which names its owner. `uvx tekmeria` alone is right only once the package is on PyPI under this name.

### 16.22 The first release (2026-10-13)

Version 0.1.0 was tagged `v0.1.0` and published the day the repository became public.

- **PyPI.** The release workflow uploaded the package as `tekmeria` by trusted publishing, after the maintainer's approval in the `pypi` environment. No token is stored. `uvx tekmeria` now runs the released version.
- **Archive.** Zenodo archived the release. `10.5281/zenodo.23353865` names all versions and always resolves to the latest; `10.5281/zenodo.23353866` names version 0.1.0.
- **Where the DOIs are written.** `CITATION.cff` carries the DOI of all versions, because the file cannot know the DOI of the release that will carry it. The README gives both, and its BibTeX entry, which names a version, uses that version's DOI. A test keeps the citation file and the README in agreement.
- **Installing.** The README and the manual checklist now install the released package from PyPI (`uvx tekmeria`). The repository's address stays in the README for the development version. This replaces the install route of 16.21.
- **After a release.** The DOI of a new version is added to the README's BibTeX entry in the commit that follows it.
- **The technical note (2026-10-14).** The note that describes the design and the evaluation is archived on Zenodo as a preprint under CC BY 4.0, linked to the software's record. `10.5281/zenodo.23374728` names all its versions; `10.5281/zenodo.23374729` names version 1, which reports the figures of release 0.1.0. The README links the note from its status line and gives a second BibTeX entry for it, with the version's DOI, as for the software.
- **Software Heritage (2026-10-14).** Software Heritage archived the repository's full history by a "Save code now" request. Release 0.1.0 is `swh:1:rel:9d852cbc58c0adc8919be14723b074d6dd5b7b45`, the identifier of the `v0.1.0` tag object, and the README links it beside the DOIs. Software Heritage revisits GitHub on its own schedule, so a "Save code now" request follows each release.

### 16.23 Release 0.1.1 (2026-10-14)

A maintenance release; the audit, the handles and the contract (0.1.0) do not change.

- **MCP Registry.** `server.json` describes the server for the official MCP Registry as `io.github.PedroMarkovicz/tekmeria`, the PyPI package run with `uvx` over stdio, with the four optional variables that raise or identify upstream access. The registry checks ownership by finding `mcp-name: io.github.PedroMarkovicz/tekmeria` in the package description, so the README carries that line in an HTML comment. Release 0.1.0 cannot be listed: its frozen description lacks the line. A test keeps the entry's version, package and name in agreement with `pyproject.toml` and the README, and every variable it names with the settings.
- **Release workflow.** The build job first checks through the API that CI passed on the tagged commit: it runs only some of CI's checks itself, and the rest (lint, types, the demo, the evaluation, the faults, the audit view's build) are trusted from that run. It validates `server.json` with the registry's publisher before anything is uploaded. After the PyPI upload, a third job lists the version in the registry, signing in with the workflow's identity token, and retries for a few minutes while PyPI's description catches up. The publisher is downloaded by version and checked against its published SHA-256.
- **Licence expression.** `pyproject.toml` declares `Apache-2.0 AND CC-BY-4.0`. The wheel ships the recorded responses, among them two CC BY 4.0 articles; the expression names both licences that grant rights to what ships, and NOTICE remains the full account, including the PubMed abstracts that stay under their publishers' copyright. `CITATION.cff` keeps `Apache-2.0`, the licence of the software it cites.
- **PubMed fetches.** `is_pubmed_fetch` parses the URL and requires the NCBI host, the efetch path and `db=pubmed` as the database. The old substring test also matched another host or another database whose name begins with `pubmed`. It selects the same 10 of the 39 recorded responses.
- **Preprint rule.** A test covers records whose kind and peer-review signal disagree. It kills the two mutants of the rule that the evaluation cannot (16.11): no source builds such a record, so the evaluation's planted cases never contain one. The mutation score, which counts only what the evaluation catches, does not change.
- **Line endings.** `.gitattributes` stores and checks out text with LF on every platform, so a file built on Windows compares equal to the one CI builds.
- **Contributing.** `CONTRIBUTING.md` gives the checks CI runs and what a change needs: tests, an evaluation case for a change to a verdict, the contract's versioning and the decision record.
- **Version.** A test now compares `__version__` with `pyproject.toml` instead of a fixed string.
- **Published.** PyPI has 0.1.1 with its licence expression and the ownership line; the registry lists `io.github.PedroMarkovicz/tekmeria` 0.1.1 as active; Zenodo archived it as `10.5281/zenodo.23376855`, which the README's BibTeX entry now gives.

### 16.24 A skill, a plugin and a new demo page (2026-12-26)

The audit, the handles and the contract (0.1.0) do not change.

- **Why a skill beside the server.** The server's instructions say how to cite; they do not say how to search, how to judge a study or what to do with each verdict. The skill (`skills/biomedical-evidence/`) does. It does not replace the server: a skill's scripts run where the model can read their files, so a key kept there would not separate issued handles from invented ones.
- **Support.** The audit does not check support, so the skill has the assistant reread each passage beside its sentence before the audit, and say in the answer that this part was its own reading.
- **Plugin.** `.claude-plugin/` makes the repository a Claude Code plugin and its own marketplace. It starts the released server with `uvx tekmeria`. The manifest states no version, so an installed copy follows the repository.
- **Test questions.** `evals/` holds three questions in the layout `claude plugin eval` reads. They call a paid model, so CI does not run them.
- **Demo page.** The standalone page showed the audit view alone, which assumes a reader who knows what a handle is. It now shows the planted answer first, checks it when asked, explains each result in plain words, and ends with the full audit view. Inside a chat, the audit view is unchanged.
- **Faking a citation.** The page checks an edited handle in the browser, under the public demo key. `web/src/handle.ts` repeats the check code of `contract/handles.py` for this; its tests compare it with handles the server issued.

### 16.25 A late full text no longer costs the abstract (2026-12-26)

The record and its full text shared one time limit, so a full text that took longer than the limit also discarded the title and abstract that had already arrived. `fetch_passages` then failed with `upstream_unavailable`, and an audit reported valid abstract citations of that article as `unavailable`.

The record is now kept whatever happens to its full text, as are the full texts of other articles that arrived before the limit. `fetch_passages` names the articles without their full text in a new field, `full_text_unavailable`. The time limits, the audit's rules and the contract (0.1.0) do not change.

### 16.26 Release 0.1.2 (2026-12-26)

The release carries 16.24 and 16.25; the audit's rules, the handles and the contract (0.1.0) do not change. PyPI has 0.1.2, the MCP Registry lists it as the latest version, and Zenodo archived it as `10.5281/zenodo.25668733`, which the README's BibTeX entry now gives.
