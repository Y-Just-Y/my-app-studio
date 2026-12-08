"""Read-only public civic retrieval and an explicitly configured AI gateway."""

from datetime import datetime
from decimal import Decimal
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    UUID4,
    ValidationError,
    field_validator,
    model_validator,
)
from starlette.concurrency import run_in_threadpool

from app import (
    civic_ai,
    civic_access,
    civic_assistant,
    civic_briefings,
    civic_budget_policy,
    civic_conversation,
    civic_documents,
    civic_etl,
    civic_followup,
    civic_free_answers,
    civic_limits,
    civic_live,
    civic_refresh,
    civic_schedule_answer,
    civic_store,
    civic_vectors,
    security,
)
from app.features.accounts import api_csrf
from app.features.conversation import check_owner

router = APIRouter()


@router.get("/group-plan", include_in_schema=False)
def group_plan_page(request: Request):
    """Serve the reviewed public team draft without requiring workspace access."""
    public = request.app.state.settings.database.parent / "public"
    reviewed = public / "group-plan.html"
    if not public.is_symlink() and not reviewed.is_symlink() and reviewed.is_file():
        return FileResponse(reviewed, media_type="text/html")
    return FileResponse(
        Path(__file__).resolve().parents[1] / "data" / "group-plan.html",
        media_type="text/html",
    )


class Question(BaseModel):
    """A question never chooses an upstream URL, model, credentials or SQL."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=1000)
    mode: str = Field(default="search", pattern=r"^(search|ai)$")
    request_token: UUID4 | None = None
    reply_to: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$", max_length=32)
    context_source_id: str | None = Field(
        default=None, pattern=r"^newark-meeting-[1-9][0-9]{0,12}$", max_length=100
    )
    context_source_version: int | None = Field(
        default=None, strict=True, ge=1, le=2147483647
    )

    @model_validator(mode="after")
    def valid_context(self):
        """A follow-up may select one versioned public meeting, never a URL."""
        if (self.context_source_id is None) != (self.context_source_version is None):
            raise ValueError("Supply both saved meeting reference fields.")
        return self

    @field_validator("question")
    @classmethod
    def valid_unicode(cls, value):
        """Reject escaped lone surrogates before hashing or sending any input."""
        value.encode("utf-8")
        return value


class SummaryRequest(BaseModel):
    """A signed-in click can select only an opaque operation token."""

    model_config = ConfigDict(extra="forbid")
    request_token: UUID4


def status(request):
    """Only public counts and configuration flags may reach the browser."""
    database = request.app.state.civic_database
    source_status = civic_store.snapshot(database, limit=5)
    provider = civic_ai.configuration_status()
    provider["enabled"] = request.app.state.civic_allow_ai and provider["configured"]
    budget = civic_documents.budget_snapshot(database)
    if budget["available"]:
        budget["display"] = {
            key: f"${Decimal(budget[key]):,.2f}"
            for key in (
                "total_general_exclusive",
                "reserve",
                "total_general_including_reserve",
                "municipal_taxation",
            )
        }
    return {
        **source_status,
        "provider": provider,
        "vectors": civic_vectors.index_status(database, provider["embedding_model"]),
        "budget": budget,
        "refresh": civic_refresh.refresh_status(database),
        "coverage": (
            "Selected official council records and reviewed introduced-budget "
            "extracts, when imported. This is not a complete calendar or an "
            "adopted-budget record."
        ),
    }


@router.get("/ask", include_in_schema=False)
def ask_page(request: Request):
    """Make evidence and the current AI connection state visible before asking."""
    return request.app.state.templates.TemplateResponse(
        request=request,
        name="civic_chat.html",
        context={
            "civic": status(request),
            "ai_access": civic_access.allowance(request),
            "live": civic_live.snapshot(request.app.state.civic_database),
        },
    )


@router.get("/api/civic/allowance")
def civic_allowance(request: Request):
    """A private uncached status read never initiates paid work."""
    return civic_access.allowance(request)


@router.get("/research", include_in_schema=False)
def research_page(request: Request):
    """Publish the project methods, primary research and measured limits."""
    return request.app.state.templates.TemplateResponse(
        request=request, name="civic_research.html", context={"civic": status(request)}
    )


@router.get("/portfolio/lab", include_in_schema=False)
def lab_alias():
    """Preserve the draft record's proposed lab link while using a clear label."""
    return RedirectResponse("/ask", status_code=307)


@router.get("/api/civic/status")
def civic_status(request: Request):
    """Return snapshot coverage without exposing runtime paths or secrets."""
    return status(request)


@router.get("/api/civic/search")
def civic_search(request: Request, q: str = Query(min_length=3, max_length=1000)):
    """This transparent keyword baseline never calls a model."""
    return {
        "mode": "keyword",
        "sources": civic_store.search(request.app.state.civic_database, q, limit=5),
    }


def _fusion(keyword, vector):
    """Combine rankings without pretending BM25 and vector scores share a scale."""
    scores, records = {}, {}
    for ranking in (keyword, vector):
        for rank, chunk in enumerate(ranking, start=1):
            identifier = chunk["chunk_id"]
            records[identifier] = chunk
            scores[identifier] = scores.get(identifier, 0) + 1 / (60 + rank)
    return [
        {**records[identifier], "fusion_score": scores[identifier]}
        for identifier in sorted(scores, key=lambda item: (-scores[item], item))[:5]
    ]


def _retrieval(request, question, provider):
    database = request.app.state.civic_database
    keyword = civic_store.search(database, question, limit=5)
    index = civic_vectors.index_status(database, provider["embedding_model"])
    if not index["compatible"] or not index["indexed_chunks"]:
        return keyword, "keyword"
    vector = civic_ai.embed_texts([question])[0]
    keyword = _current_chunks(database, keyword)
    semantic = civic_vectors.search_vectors(
        database, vector, provider["embedding_model"], limit=5
    )
    return _fusion(keyword, semantic), "hybrid"


def _current_chunks(database, chunks):
    """Reject a changed evidence version instead of silently citing stale text."""
    current = civic_store.get_chunks(database, [row["chunk_id"] for row in chunks])
    if len(current) != len(chunks) or any(
        fresh["content_hash"] != old["content_hash"]
        for fresh, old in zip(current, chunks)
    ):
        raise HTTPException(
            409,
            "The source records changed while answering. "
            "Please submit the question again.",
        )
    return current


def _schedule_prompt(request, question):
    text = question.question
    if (
        len(text) > 960
        or question.context_source_id
        or civic_schedule_answer.requested(text)
    ):
        return text, None
    if civic_schedule_answer.requested(text, meeting_context=True):
        turn = civic_conversation.previous(request, question.reply_to)
        if turn and turn["result"].get("retrieval") == "council_schedule":
            return text + " (council meeting)", turn["id"]
    return text, None


def _answer(request, question, user=None):
    """Explicit paid requests are authenticated, nonce-bound and quota-scoped."""
    database = request.app.state.civic_database
    prior = None
    if civic_followup.requested(question.question):
        prior = civic_conversation.previous(request, question.reply_to)
        if not prior and (question.reply_to or not question.context_source_id):
            return civic_assistant.declined(
                "Which answer would you like me to summarize? Ask about a Newark "
                "record first, then ask me to shorten or explain my reply.",
                reason="no_previous_answer",
            )
    prompt, referenced_turn = _schedule_prompt(request, question)
    if prior:
        referenced_turn = prior["id"]
    if question.mode == "search":
        if prior:
            return civic_followup.answer(question.question, prior)
        return civic_free_answers.answer(
            database,
            prompt,
            context_source_id=question.context_source_id,
            context_source_version=question.context_source_version,
        )
    user = user or security.require_user(request)
    if question.request_token is None:
        raise HTTPException(422, "Refresh the form before requesting AI assistance.")
    provider = civic_ai.configuration_status()
    if not request.app.state.civic_allow_ai or not provider["configured"]:
        raise HTTPException(
            503,
            "AI answers are not connected yet. Source search works while the "
            "operator configures the API key privately.",
        )
    refusal = civic_assistant.preflight(database, question.question)
    if refusal:
        return refusal
    context = question.model_dump(
        include={"context_source_id", "context_source_version"}, exclude_none=True
    )
    try:
        with (
            civic_access.operation(
                request,
                user,
                question.request_token,
                purpose="assistant",
                values={
                    "question": question.question,
                    "mode": question.mode,
                    **context,
                    **({"reply_to": referenced_turn} if referenced_turn else {}),
                },
            ),
            civic_limits.one_request(),
        ):
            if prior:
                return civic_followup.answer(question.question, prior, use_ai=True)
            result = civic_assistant.answer(
                database,
                prompt,
                retriever=lambda query: _retrieval(request, query, provider)[0],
                **context,
            )
    except civic_assistant.EvidenceChanged:
        raise HTTPException(
            409,
            "The source records changed while answering. "
            "Please submit the question again.",
        ) from None
    except (civic_ai.ModelNotConfigured, civic_ai.ModelServiceError) as error:
        raise HTTPException(503, str(error)) from None
    except civic_vectors.VectorIndexUnavailable:
        raise HTTPException(
            503, "The search index is temporarily unavailable. Try source search."
        ) from None
    return result


async def _question(request):
    """Bound bytes before JSON parsing, including requests without Content-Length."""
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > 4096:
            raise HTTPException(413, "Submit a question of at most 1,000 characters.")
    try:
        return Question.model_validate(json.loads(body))
    except (ValidationError, ValueError, UnicodeDecodeError):
        raise HTTPException(
            422, "Submit a question of 3 to 1,000 characters."
        ) from None


@router.post("/api/civic/chat")
async def civic_chat(request: Request):
    """Keep successful turns in the browser-private conversation."""
    check_owner(request)
    api_csrf(request)
    question = await _question(request)
    if question.mode == "ai":
        user = security.require_user(request)
        if question.request_token is None:
            raise HTTPException(
                422, "Refresh the form before requesting AI assistance."
            )
    else:
        user = security.authenticate(request)
        if user is None or user["role"] != "admin":
            civic_limits.consume(
                request.app.state.civic_database, civic_access.peer_bucket(request)
            )
    identity = civic_conversation.start_turn(request)
    try:
        result = await run_in_threadpool(_answer, request, question, user)
    except HTTPException as failure:
        return JSONResponse(
            {"detail": failure.detail, "usage": civic_access.allowance(request, user)},
            status_code=failure.status_code,
            headers=failure.headers,
        )
    result["checked_at"] = datetime.now(ZoneInfo("America/New_York")).isoformat()
    result["usage"] = civic_access.allowance(request, user)
    result["request_token"] = (
        str(question.request_token) if question.request_token else None
    )
    result["turn_id"] = civic_conversation.finish_turn(
        request, identity, question, result
    )
    response = JSONResponse(result)
    if result["turn_id"]:
        civic_conversation.mark_cookie(request, response, identity)
    return response


SUMMARY_QUESTION = (
    "Summarize this selected Newark Municipal Council meeting record and its "
    "selected linked agenda passages in a short, readable preview. State its "
    "scheduled date, time and location when supplied, then the selected topics. "
    "Keep proposed/introduced/held status and explain the partial coverage. "
    "A schedule or agenda does not prove occurrence, votes or passage. "
    "Use only the supplied passages and cite their IDs."
)


def _meeting_summary(request, user, source_id, token):
    if not re.fullmatch(r"newark-meeting-[1-9][0-9]{0,12}", source_id):
        raise HTTPException(422, "Choose an imported council meeting.")
    if (
        not request.app.state.civic_allow_ai
        or not civic_ai.configuration_status()["configured"]
    ):
        raise HTTPException(
            503, "AI summarization is not connected. Source records remain available."
        )
    try:
        chunks = civic_briefings.evidence(request.app.state.civic_database, source_id)
    except ValueError:
        raise HTTPException(
            404, "The selected meeting is not in the imported collection."
        ) from None
    try:
        with (
            civic_access.operation(
                request,
                user,
                token,
                purpose="summary",
                values={"source_id": source_id},
            ),
            civic_limits.one_request(),
        ):
            result = civic_ai.generate_answer(SUMMARY_QUESTION, chunks)
            if civic_briefings.source_changes(request.app.state.civic_database, chunks):
                raise HTTPException(
                    409,
                    "The source records changed while summarizing. "
                    "Select the current meeting again.",
                )
            result = civic_budget_policy.guard_answer(SUMMARY_QUESTION, result, chunks)
    except (civic_ai.ModelServiceError, civic_ai.ModelNotConfigured) as failure:
        raise HTTPException(503, str(failure)) from None
    current = _current_chunks(request.app.state.civic_database, chunks)
    cited = set(result["citation_ids"])
    return {
        **result,
        "mode": "meeting_summary",
        "retrieval": "selected_meeting_packet",
        "sources": civic_assistant.source_cards(
            [row for row in current if row["chunk_id"] in cited]
        ),
        "coverage": "One saved meeting passage and up to four selected linked "
        "agenda passages; not full minutes or voting history.",
    }


@router.post("/api/civic/meetings/{source_id}/summary")
async def civic_meeting_summary(request: Request, source_id: str):
    """An authenticated click previews evidence without saving or publishing."""
    user = security.require_user(request)
    api_csrf(request)
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > 256:
            raise HTTPException(413, "Submit only the meeting summary request token.")
    try:
        values = SummaryRequest.model_validate(json.loads(body))
    except (ValidationError, ValueError, UnicodeDecodeError):
        raise HTTPException(
            422, "Refresh the meeting list before requesting a summary."
        ) from None
    try:
        result = await run_in_threadpool(
            _meeting_summary, request, user, source_id, values.request_token
        )
    except HTTPException as failure:
        return JSONResponse(
            {"detail": failure.detail, "usage": civic_access.allowance(request, user)},
            status_code=failure.status_code,
            headers=failure.headers,
        )
    result.update(
        usage=civic_access.allowance(request, user),
        request_token=str(values.request_token),
        checked_at=datetime.now(ZoneInfo("America/New_York")).isoformat(),
    )
    return result


@router.post("/api/civic/import")
async def civic_import(request: Request):
    """Only a current admin may refresh the fixed, bounded official feed."""
    security.require_admin(request)
    api_csrf(request)
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > 100:
            raise HTTPException(413, "Submit only a limit between 1 and 5.")
    try:
        values = json.loads(body)
        limit = values["limit"]
        if (
            set(values) != {"limit"}
            or isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 5
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise HTTPException(422, "Submit only a limit between 1 and 5.") from None
    today = datetime.now(ZoneInfo("America/New_York")).date()
    with civic_limits.one_request():
        try:
            return await run_in_threadpool(
                civic_etl.run_import, request.app.state.civic_database, today, limit
            )
        except civic_etl.CivicImportError:
            raise HTTPException(
                503,
                "The official feed could not be refreshed. Saved records were kept.",
            ) from None
