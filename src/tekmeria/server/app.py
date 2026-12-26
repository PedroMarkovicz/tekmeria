"""The MCP surface: tools, resources and the prompt (spec section 6). Thin by design."""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import anyio
from mcp.server.apps import Apps
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from tekmeria import __version__
from tekmeria.contract.audit import audit, check_handles
from tekmeria.contract.audit_models import AuditReport, ClaimIn, FailOn
from tekmeria.contract.citations import parse_answer_text
from tekmeria.contract.descriptions import CITE_BY_HANDLE_INSTRUCTIONS, contract_description
from tekmeria.contract.models import StudyDesign, ToolError
from tekmeria.contract.tool_models import (
    ContractDescription,
    FetchResult,
    LabelSearchResult,
    LiteratureSearchResult,
    ResolveResult,
    TrialSearchResult,
)
from tekmeria.infra.http import (
    UpstreamNotFoundError,
    UpstreamResponseError,
    UpstreamUnavailableError,
    record_upstream_calls,
)
from tekmeria.infra.logging import get_logger
from tekmeria.server import render
from tekmeria.server.cursor import decode_cursor, decode_offset, encode_cursor
from tekmeria.server.runtime import AppContext, RuntimeConfig, open_runtime
from tekmeria.sources.clinicaltrials import TrialPhase, TrialQuery, TrialStatus
from tekmeria.sources.errors import InvalidInputError
from tekmeria.sources.pubmed import LiteratureQuery
from tekmeria.sources.service import LITERATURE_SOURCES, SearchState, TrialSearchState
from tekmeria.ui import AUDIT_VIEW_URI, audit_view_html

log = get_logger("tekmeria.server")

INSTRUCTIONS = (
    "tekmeria returns biomedical evidence (articles, preprints, trial registrations and drug "
    "labels) as passages with handles such as pmid:<id>/abstract.<n>~<code>. Search, then "
    "fetch_passages for citable text. Cite only handles you received, in square brackets "
    "after each claim, and check drafts with audit_answer. See the cite_by_handle prompt."
)
DATE = r"^\d{4}(-\d{2}-\d{2})?$"
AUDIT_LIMITS_HINT = (
    "Limits: at most 10 citations per sentence, quotes up to 1000 characters, sentences up "
    "to 4000 characters. Split long sentences or shorten quotes."
)
LiteratureSource = Literal["pubmed", "europepmc"]
READ_ONLY = ToolAnnotations(read_only_hint=True)
READ_ONLY_OPEN = ToolAnnotations(read_only_hint=True, open_world_hint=True)
READ_ONLY_IDEMPOTENT = ToolAnnotations(read_only_hint=True, idempotent_hint=True)
# MCP Apps (io.modelcontextprotocol/ui): hosts render the audit in this view. The flat
# "ui/resourceUri" key is the older form, still read by some hosts.
AUDIT_VIEW_META = {"ui": {"resourceUri": AUDIT_VIEW_URI}, "ui/resourceUri": AUDIT_VIEW_URI}

Work = Callable[[AppContext], Awaitable[tuple[BaseModel, str]]]


def _app(ctx: Context[Any, Any]) -> AppContext:
    app = ctx.request_context.lifespan_context
    if not isinstance(app, AppContext):
        raise RuntimeError("server lifespan did not provide an AppContext")
    return app


def _error(code: str, message: str, *, retryable: bool, hint: str | None = None) -> ToolError:
    return ToolError.model_validate(
        {"code": code, "message": message, "retryable": retryable, "hint": hint}
    )


# Error codes whose message never echoes the request. Other messages can carry a query, a
# record ID or an upstream URL, so their log line keeps only the code.
_LOGGED_MESSAGES = frozenset({"upstream_unavailable", "deadline_exceeded", "internal"})


def _ms_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


async def _run(ctx: Context[Any, Any], tool: str, work: Work) -> CallToolResult:
    """Run a tool body under the deadline and turn failures into ToolError results.

    Each call logs one line: the tool, its duration, every upstream call (host, status,
    cache hit) and the source status, or the error with its traceback (spec 9.3).
    """
    app = _app(ctx)
    started = time.perf_counter()
    failure: Exception | None = None
    with record_upstream_calls() as calls:
        try:
            with anyio.fail_after(app.deadline_s):
                model, text = await work(app)
        except TimeoutError:
            error = _error(
                "deadline_exceeded", f"{tool} took longer than {app.deadline_s:g}s", retryable=True
            )
        except InvalidInputError as exc:
            error = _error("invalid_input", str(exc), retryable=False, hint=exc.hint)
        except UpstreamUnavailableError as exc:
            error = _error(
                "upstream_unavailable", str(exc), retryable=True, hint="Retry in a moment."
            )
        except UpstreamNotFoundError as exc:
            error = _error("not_found", str(exc), retryable=False)
        except UpstreamResponseError as exc:
            error = _error("upstream_error", str(exc), retryable=False)
        except Exception as exc:
            failure = exc
            error = _error("internal", f"{type(exc).__name__}: {exc}", retryable=False)
        else:
            status = getattr(model, "source_status", None)
            log.info(
                "tool_ok", tool=tool, ms=_ms_since(started), upstream=calls, source_status=status
            )
            return CallToolResult(
                content=[TextContent(type="text", text=text)],
                structured_content=model.model_dump(mode="json"),
            )
    # A crash is an error, kept even when the log level is ERROR; other failures are warnings.
    (log.error if failure is not None else log.warning)(
        "tool_error",
        tool=tool,
        ms=_ms_since(started),
        upstream=calls,
        code=error.code,
        exc_info=failure,
        **({"message": error.message} if error.code in _LOGGED_MESSAGES else {}),
    )
    return CallToolResult(
        content=[TextContent(type="text", text=render.render_error(error))],
        structured_content=error.model_dump(mode="json"),
        is_error=True,
    )


def create_server(config: RuntimeConfig) -> MCPServer[AppContext]:
    @asynccontextmanager
    async def lifespan(_: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        async with open_runtime(config) as app:
            yield app

    # The view is served through the SDK's Apps extension, which also advertises the
    # extension. The tool stays registered below, so tools/list keeps its fixed order.
    apps = Apps()
    apps.add_html_resource(
        AUDIT_VIEW_URI,
        audit_view_html(),
        name="audit-view",
        title="tekmeria audit view",
        description="Shows an audit_answer report: verdicts, flags and the cited passages.",
        prefers_border=True,
    )
    server: MCPServer[AppContext] = MCPServer(
        name="tekmeria",
        version=__version__,
        instructions=INSTRUCTIONS,
        lifespan=lifespan,
        extensions=[apps],
    )

    # Registration order is the tools/list order (spec 6.1).
    @server.tool(annotations=READ_ONLY_OPEN)
    async def search_literature(
        query: Annotated[
            str,
            Field(
                min_length=1,
                max_length=500,
                description="Boolean terms. PubMed field tags such as [tiab] search "
                "PubMed only; Europe PMC is then skipped and reported as degraded.",
            ),
        ],
        ctx: Context[Any, Any],
        date_from: Annotated[
            str | None, Field(pattern=DATE, description="YYYY or YYYY-MM-DD")
        ] = None,
        date_to: Annotated[
            str | None, Field(pattern=DATE, description="YYYY or YYYY-MM-DD")
        ] = None,
        study_designs: Annotated[
            list[StudyDesign] | None, Field(description="From MEDLINE publication types")
        ] = None,
        peer_reviewed_only: bool = False,
        open_access_only: bool = False,
        exclude_retracted: bool = False,
        sources: Annotated[
            list[LiteratureSource] | None,
            Field(min_length=1, description="Default: both. Duplicates are merged."),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
        cursor: str | None = None,
    ) -> Annotated[CallToolResult, LiteratureSearchResult]:
        """Search PubMed and Europe PMC (including preprints). Returns record summaries;
        each citable hit has its title passage's handle."""
        chosen = list(dict.fromkeys(sources or LITERATURE_SOURCES))
        query_args: dict[str, object] = {
            "query": query,
            "sources": chosen,
            "date_from": date_from,
            "date_to": date_to,
            "study_designs": study_designs,
            "peer_reviewed_only": peer_reviewed_only,
            "open_access_only": open_access_only,
            "exclude_retracted": exclude_retracted,
        }

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            state = (
                SearchState.from_json(
                    decode_cursor(app.codec, "search_literature", query_args, cursor)
                )
                if cursor
                else SearchState()
            )
            page = await app.service.search_literature(
                LiteratureQuery(
                    query=query,
                    date_from=date_from,
                    date_to=date_to,
                    study_designs=tuple(study_designs or ()),
                    peer_reviewed_only=peer_reviewed_only,
                    open_access_only=open_access_only,
                    exclude_retracted=exclude_retracted,
                ),
                sources=chosen,
                state=state,
                limit=limit,
            )
            next_cursor = (
                encode_cursor(app.codec, "search_literature", query_args, page.next_state.to_json())
                if page.next_state is not None
                else None
            )
            result = LiteratureSearchResult(
                hits=page.hits,
                total=max(page.totals.values(), default=0),
                totals=page.totals,
                next_cursor=next_cursor,
                source_status=page.source_status,
            )
            return result, render.render_search(result)

        return await _run(ctx, "search_literature", work)

    @server.tool(annotations=READ_ONLY_OPEN)
    async def search_trials(
        ctx: Context[Any, Any],
        condition: Annotated[
            str | None, Field(min_length=1, max_length=300, description="e.g. heart failure")
        ] = None,
        intervention: Annotated[
            str | None, Field(min_length=1, max_length=300, description="e.g. dapagliflozin")
        ] = None,
        terms: Annotated[
            str | None,
            Field(min_length=1, max_length=300, description="Any other words, e.g. a sponsor"),
        ] = None,
        statuses: Annotated[
            list[TrialStatus] | None, Field(description="Overall status, e.g. COMPLETED")
        ] = None,
        phases: list[TrialPhase] | None = None,
        has_results: Annotated[
            bool | None, Field(description="Only trials with (true) or without (false) results")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
        cursor: str | None = None,
    ) -> Annotated[CallToolResult, TrialSearchResult]:
        """Search ClinicalTrials.gov registrations (give a condition, intervention or terms).
        Returns trial summaries; fetch nct: records for citable passages."""
        query_args: dict[str, object] = {
            "condition": condition,
            "intervention": intervention,
            "terms": terms,
            "statuses": statuses,
            "phases": phases,
            "has_results": has_results,
        }

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            state = (
                TrialSearchState.from_json(
                    decode_cursor(app.codec, "search_trials", query_args, cursor)
                )
                if cursor
                else TrialSearchState()
            )
            query = TrialQuery(
                condition=condition,
                intervention=intervention,
                terms=terms,
                statuses=tuple(statuses or ()),
                phases=tuple(phases or ()),
                has_results=has_results,
            )
            page = await app.service.search_trials(query, state=state, limit=limit)
            next_cursor = (
                encode_cursor(app.codec, "search_trials", query_args, page.next_state.to_json())
                if page.next_state is not None
                else None
            )
            result = TrialSearchResult(
                hits=page.hits,
                total=page.total,
                next_cursor=next_cursor,
                source_status={"clinicaltrials": "ok"},
            )
            return result, render.render_trials(result)

        return await _run(ctx, "search_trials", work)

    @server.tool(annotations=READ_ONLY_OPEN)
    async def search_drug_labels(
        drug: Annotated[
            str,
            Field(
                min_length=1,
                max_length=100,
                description="Brand, generic or substance name, e.g. warfarin",
            ),
        ],
        ctx: Context[Any, Any],
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
        cursor: str | None = None,
    ) -> Annotated[CallToolResult, LabelSearchResult]:
        """Search openFDA drug labels; returns every matching label, newest first. Fetch
        setid: records for citable passages (boxed_warning, contraindications, ...)."""
        query_args: dict[str, object] = {"drug": drug}

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            offset = (
                decode_offset(app.codec, "search_drug_labels", query_args, cursor) if cursor else 0
            )
            page = await app.service.search_labels(drug, offset=offset, limit=limit)
            next_cursor = (
                encode_cursor(app.codec, "search_drug_labels", query_args, page.next_offset)
                if page.next_offset is not None
                else None
            )
            result = LabelSearchResult(
                hits=page.hits,
                total=page.total,
                next_cursor=next_cursor,
                source_status={"openfda": "ok"},
            )
            return result, render.render_labels(result)

        return await _run(ctx, "search_drug_labels", work)

    @server.tool(annotations=READ_ONLY_OPEN)
    async def fetch_passages(
        record_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                max_length=20,
                description="e.g. pmid:30831578, nct:NCT04368728 or setid:<SPL set ID>",
            ),
        ],
        ctx: Context[Any, Any],
        sections: Annotated[
            list[str] | None, Field(description="Path prefixes to keep, e.g. ['abstract']")
        ] = None,
        full_text: Annotated[
            bool,
            Field(description="Add open-access full text (pmcid: records, body.* passages)"),
        ] = False,
        include_entities: Annotated[
            bool, Field(description="PubTator3 entities on PubMed passages")
        ] = True,
        max_passages: Annotated[int, Field(ge=1, le=200)] = 60,
        cursor: str | None = None,
    ) -> Annotated[CallToolResult, FetchResult]:
        """Fetch records (pmid:, pmcid:, ppr:, nct:, setid:) and their passages. Every passage
        carries a citable handle; articles with a DOI get Crossref's retraction status."""
        query_args: dict[str, object] = {
            "record_ids": record_ids,
            "sections": sections,
            "full_text": full_text,
            "include_entities": include_entities,
        }

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            offset = decode_offset(app.codec, "fetch_passages", query_args, cursor) if cursor else 0
            page = await app.service.fetch_passages(
                record_ids,
                sections=sections,
                max_passages=max_passages,
                offset=offset,
                full_text=full_text,
                include_entities=include_entities,
            )
            next_cursor = (
                encode_cursor(app.codec, "fetch_passages", query_args, page.next_offset)
                if page.next_offset is not None
                else None
            )
            result = FetchResult(
                records=page.records,
                not_found=page.not_found,
                unavailable=page.unavailable,
                full_text_unavailable=page.full_text_unavailable,
                next_cursor=next_cursor,
                source_status=page.source_status,
            )
            return result, render.render_fetch(result)

        return await _run(ctx, "fetch_passages", work)

    @server.tool(annotations=READ_ONLY_IDEMPOTENT)
    async def resolve_handles(
        handles: Annotated[list[str], Field(min_length=1, max_length=50)],
        ctx: Context[Any, Any],
    ) -> Annotated[CallToolResult, ResolveResult]:
        """Look up the exact passage behind each handle, and whether the handle is genuine."""

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            checks = await check_handles(handles, codec=app.codec, resolver=app.service)
            return ResolveResult(results=checks), render.render_checks(checks)

        return await _run(ctx, "resolve_handles", work)

    @server.tool(annotations=READ_ONLY_IDEMPOTENT, meta=AUDIT_VIEW_META)
    async def audit_answer(
        ctx: Context[Any, Any],
        answer_text: Annotated[
            str | None, Field(max_length=20000, description="Answer with [handle] citations")
        ] = None,
        claims: Annotated[list[ClaimIn] | None, Field(max_length=100)] = None,
        fail_on: list[FailOn] | None = None,
    ) -> Annotated[CallToolResult, AuditReport]:
        """Audit an answer's citations: genuine handle, record still exists, quotes verbatim."""

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            if (answer_text is None) == (claims is None):
                raise InvalidInputError(
                    "provide exactly one of answer_text or claims",
                    hint="Use answer_text for prose with [handle] citations.",
                )
            try:
                parsed = parse_answer_text(answer_text) if answer_text is not None else claims or []
            except ValidationError as exc:
                raise InvalidInputError(
                    f"answer exceeds a limit: {exc.errors()[0]['msg']}", hint=AUDIT_LIMITS_HINT
                ) from exc
            if not parsed:
                raise InvalidInputError(
                    "the answer has no sentences to audit",
                    hint="Pass the answer text, with its [handle] citations.",
                )
            report = await audit(parsed, codec=app.codec, resolver=app.service, fail_on=fail_on)
            return report, render.render_audit(report)

        return await _run(ctx, "audit_answer", work)

    @server.tool(annotations=READ_ONLY)
    async def describe_contract(
        ctx: Context[Any, Any],
    ) -> Annotated[CallToolResult, ContractDescription]:
        """The citation contract: handle grammar, verdicts, flags, metrics and instructions."""

        async def work(app: AppContext) -> tuple[BaseModel, str]:
            description = contract_description()
            return description, render.render_contract(description)

        return await _run(ctx, "describe_contract", work)

    @server.resource("evidence://record/{+record_id}", mime_type="application/json")
    async def record_resource(record_id: str, ctx: Context[Any, Any]) -> str:
        """A record as JSON."""
        app = _app(ctx)
        try:
            page = await app.service.fetch_passages(
                [record_id], sections=["title"], max_passages=1, offset=0, include_entities=False
            )
        except InvalidInputError as exc:
            raise ResourceNotFoundError(str(exc)) from exc
        if not page.records:
            raise ResourceNotFoundError(f"record {record_id} not found")
        return page.records[0].record.model_dump_json()

    @server.resource("evidence://passage/{+handle}", mime_type="application/json")
    async def passage_resource(handle: str, ctx: Context[Any, Any]) -> str:
        """The passage behind a handle, as JSON. Unknown or forged handles are not found."""
        app = _app(ctx)
        (check,) = await check_handles([handle], codec=app.codec, resolver=app.service)
        if check.status != "ok" or check.passage is None:
            raise ResourceNotFoundError(f"handle is {check.status}")
        return check.passage.model_dump_json()

    @server.prompt()
    def cite_by_handle(question: str) -> str:
        """Instructions for answering a question with handle citations."""
        return f"{CITE_BY_HANDLE_INSTRUCTIONS}\nQuestion: {question}"

    return server
