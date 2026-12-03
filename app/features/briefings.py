"""Private drafting, separate review, and explicitly published public snapshots."""

import re
import sqlite3
from urllib.parse import parse_qsl
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, UUID4, ValidationError
from starlette.concurrency import run_in_threadpool

from app import (
    civic_access,
    civic_ai,
    civic_briefing_workflow,
    civic_briefings,
    civic_budget_policy,
    civic_limits,
    civic_refresh,
    security,
)
from app.features.accounts import render

router = APIRouter()
BODY_LIMIT = 160_000
BRIEFING_QUESTION = (
    "Prepare a short Draft briefing for this selected Newark Municipal Council "
    "meeting. Give its listed scheduled date, time and location when supplied, "
    "then summarize the selected linked agenda passages. This is only a partial "
    "selection. Preserve introduced/proposed/held status and uncertainty. An "
    "agenda or schedule does not establish occurrence, votes or final passage. "
    "Do not invent missing details. Cite only the supplied source passages."
)


class Creation(BaseModel):
    """A form may select a saved meeting, never credentials or retrieval URLs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    meeting_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._-]+$")
    mode: str = Field(default="source", pattern=r"^(source|ai)$")
    reviewer_username: str = Field(default="", pattern=r"^(?:[a-z0-9_]{3,32})?$")
    request_token: UUID4


class Edit(BaseModel):
    """Owners edit prose/sharing, while source snapshots remain immutable."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=12_000)
    reviewer_username: str = Field(default="", pattern=r"^(?:[a-z0-9_]{3,32})?$")
    revision: int = Field(ge=1, le=2_147_483_647)


class WorkflowAction(BaseModel):
    """Small decision forms cannot edit prose or choose publication metadata."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: str = Field(pattern=r"^(submit|request_changes|approve|publish|withdraw)$")
    revision: int = Field(ge=1, le=2_147_483_647)
    review_note: str = Field(default="", max_length=2000)
    sources_checked: str | None = Field(default=None, pattern=r"^yes$")
    ack_public: str | None = Field(default=None, pattern=r"^yes$")


def _path(request):
    return request.app.state.settings.database.parent / "briefings.sqlite3"


def _ai_enabled(request):
    return (
        request.app.state.civic_allow_ai
        and civic_ai.configuration_status()["configured"]
    )


def _list(request, user, *, form=None, error=None, status=200):
    values = {
        "meeting_id": "",
        "mode": "source",
        "reviewer_username": "",
        "request_token": str(uuid4()),
    }
    values.update(
        {
            key: value
            for key, value in (form or {}).items()
            if key in {"meeting_id", "mode", "reviewer_username"}
        }
    )
    return render(
        request,
        "briefing_list.html",
        {
            "user": user,
            "meetings": civic_briefings.meetings(request.app.state.civic_database),
            "drafts": (
                civic_briefings.drafts(_path(request), user["id"]) if user else []
            ),
            "ai_enabled": _ai_enabled(request),
            "ai_access": civic_access.allowance(request, user),
            "form": values,
            "error": error,
        },
        status=status,
    )


def _detail(request, user, draft, feedback=None):
    feedback = feedback or {}
    error, status = feedback.get("error"), feedback.get("status", 200)
    changed = civic_briefings.source_changes(
        request.app.state.civic_database, draft["sources"]
    )
    return render(
        request,
        "briefing_detail.html",
        {
            "draft": draft,
            "can_edit": draft["owner_id"] == user["id"],
            "source_changes": changed,
            "workflow_permissions": civic_briefing_workflow.permissions(
                draft, user["id"], stale=bool(changed)
            ),
            "public_url": (
                "/briefings/published/" + draft["workflow"]["public_id"]
                if draft["workflow"]["public_id"]
                else None
            ),
            "workflow_error": feedback.get("workflow_error"),
            "workflow_form": feedback.get("workflow_form") or {},
            "error": error,
            "form": feedback.get("form"),
            "conflict": status == 409 and not feedback.get("workflow_error"),
            "saved": request.query_params.get("saved") == "1" and error is None,
        },
        status=status,
    )


async def _form(request):
    """Bound streamed form bytes before parsing; no uploads or duplicate fields."""
    if request.headers.get("content-type", "").split(";")[0] != (
        "application/x-www-form-urlencoded"
    ):
        raise HTTPException(415, "Submit the briefing form without file uploads.")
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > BODY_LIMIT:
            raise HTTPException(413, "This briefing form is too large.")
    try:
        pairs = parse_qsl(
            body.decode("utf-8"),
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=6,
            errors="strict",
        )
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Submit each briefing field once.") from None
    security.require_csrf(request, values.pop("csrf_token", None))
    return values


def _source_result(chunks):
    return {
        "answer": "Draft briefing — saved source excerpts, not an AI summary.\n\n"
        + "\n\n".join(f"[{row['chunk_id']}]\n{row['text']}" for row in chunks),
        "citation_ids": [row["chunk_id"] for row in chunks],
        "model": None,
    }


def _ai_result(chunks):
    result = civic_ai.generate_answer(BRIEFING_QUESTION, chunks)
    failure = "The AI did not provide a supported briefing. No draft was saved."
    if not isinstance(result, dict):
        raise civic_ai.ModelServiceError(failure)
    citations = result.get("citation_ids")
    identifiers = {row["chunk_id"] for row in chunks}
    if (
        result.get("insufficient_evidence") is not False
        or not isinstance(result.get("answer"), str)
        or not result["answer"].strip()
        or not 1 <= len(result["answer"]) <= 6000
        or re.search(r"https?://", result["answer"], re.IGNORECASE)
    ):
        raise civic_ai.ModelServiceError(failure)
    if (
        not isinstance(citations, list)
        or not citations
        or any(
            not isinstance(item, str) or item not in identifiers for item in citations
        )
        or len(set(citations)) != len(citations)
    ):
        raise civic_ai.ModelServiceError(failure)
    if not isinstance(result.get("model"), str) or not 1 <= len(result["model"]) <= 120:
        raise civic_ai.ModelServiceError(failure)
    result = civic_budget_policy.guard_answer(BRIEFING_QUESTION, result, chunks)
    if result.get("insufficient_evidence"):
        raise civic_ai.ModelServiceError(failure)
    return result


def _create(request, user, values):
    """Reserve before optional paid work; never retry a failed/completed nonce."""
    path = _path(request)
    replay = civic_briefings.reserve(path, user["id"], values)
    if replay:
        return replay
    completed = False
    try:
        assigned = civic_briefings.reviewer(
            request.app.state.settings, values["reviewer_username"], owner_id=user["id"]
        )
        chunks = civic_briefings.evidence(
            request.app.state.civic_database, values["meeting_id"]
        )
        if values["mode"] == "ai":
            if not _ai_enabled(request):
                raise HTTPException(
                    503, "AI drafting is not connected. Use source mode."
                )
            with (
                civic_access.operation(
                    request,
                    user,
                    values["request_token"],
                    purpose="briefing",
                    values={
                        "meeting_id": values["meeting_id"],
                        "reviewer_username": values["reviewer_username"],
                    },
                ),
                civic_limits.one_request(),
            ):
                result = _ai_result(chunks)
        else:
            result = _source_result(chunks)
        if civic_briefings.source_changes(request.app.state.civic_database, chunks):
            raise civic_briefings.BriefingConflict(
                "Source records changed while preparing the briefing. No draft was "
                "saved. Start again from the current meeting record."
            )
        identifier = civic_briefings.complete(
            path,
            user["id"],
            values["request_token"],
            {
                "owner_username": user["username"],
                "reviewer_id": assigned["id"] if assigned else None,
                "reviewer_username": assigned["username"] if assigned else None,
                "title": "Briefing: " + chunks[0]["title"][:190],
                "body": result["answer"],
                "method": values["mode"],
                "model": result["model"],
                "sources": chunks,
                "citation_ids": result["citation_ids"],
            },
        )
        completed = True
        return identifier
    finally:
        if not completed:
            try:
                civic_briefings.fail_request(path, user["id"], values["request_token"])
            except (OSError, sqlite3.Error):
                # A pending nonce still blocks automatic replay if storage failed.
                pass


@router.get("/briefings", include_in_schema=False)
def briefing_list(request: Request):
    """Anyone can inspect imported choices; private drafts require an account."""
    return _list(request, security.authenticate(request))


@router.post("/briefings", include_in_schema=False)
async def briefing_create(request: Request):
    """The browser selects a meeting and explicitly chooses source or AI mode."""
    user = security.require_user(request)
    form = await _form(request)
    try:
        values = Creation.model_validate(form).model_dump(mode="json")
        identifier = await run_in_threadpool(_create, request, user, values)
        return RedirectResponse(f"/briefings/{identifier}", status_code=303)
    except ValidationError:
        error, status = "Check the selected meeting, mode and reviewer username.", 422
    except civic_briefings.BriefingConflict as failure:
        error, status = str(failure), 409
    except civic_ai.ModelServiceError:
        error, status = (
            "The AI did not provide a verified briefing. No draft was saved.",
            503,
        )
    except civic_ai.ModelNotConfigured:
        error, status = "AI drafting is not connected. Use source mode.", 503
    except ValueError as failure:
        error, status = str(failure), 422
    except HTTPException as failure:
        response = _list(
            request, user, form=form, error=failure.detail, status=failure.status_code
        )
        response.headers.update(failure.headers or {})
        return response
    except (OSError, sqlite3.Error):
        raise HTTPException(
            503, "Briefing storage is temporarily unavailable."
        ) from None
    form = {
        key: form[key]
        for key in ("meeting_id", "mode", "reviewer_username")
        if key in form
    }
    return _list(request, user, form=form, error=error, status=status)


@router.get("/briefings/published", include_in_schema=False)
def published_briefings(request: Request, q: str = ""):
    """List deliberately published summaries, optionally filtered by title."""
    query = q.strip()
    publications = civic_briefings.published(_path(request))
    if query:
        folded_query = query.casefold()
        publications = [
            publication
            for publication in publications
            if folded_query in publication["title"].casefold()
        ]
    return render(
        request,
        "briefing_published_list.html",
        {
            "publications": publications,
            "query": query,
        },
    )


@router.get("/briefings/published/{public_id}", include_in_schema=False)
def published_briefing(request: Request, public_id: str):
    """Public snapshots expose no draft identifier, account name or review note."""
    publication = civic_briefings.published(_path(request), public_id)
    if publication is None:
        raise HTTPException(404, "Published briefing not found.")
    return render(
        request,
        "briefing_published_detail.html",
        {
            "publication": publication,
            "source_changes": civic_briefings.source_changes(
                request.app.state.civic_database, publication["sources"]
            ),
        },
    )


@router.post("/briefings/{identifier}/workflow", include_in_schema=False)
async def briefing_workflow(request: Request, identifier: str):
    """Decisions are current-account, CSRF-protected and revision checked."""
    user = security.require_user(request)
    draft = civic_briefings.get_draft(_path(request), identifier, user["id"])
    if draft is None:
        raise HTTPException(404, "Briefing not found.")
    form = await _form(request)
    try:
        values = WorkflowAction.model_validate(form).model_dump()
        await run_in_threadpool(
            civic_briefings.transition,
            _path(request),
            request.app.state.civic_database,
            identifier,
            user["id"],
            values,
        )
        return RedirectResponse(f"/briefings/{identifier}?saved=1", status_code=303)
    except PermissionError:
        raise HTTPException(404, "Briefing not found.") from None
    except civic_briefings.BriefingConflict as failure:
        error, status = str(failure), 409
    except ValidationError:
        error, status = "Check the decision, revision, note and confirmation.", 422
    except ValueError as failure:
        error, status = str(failure), 422
    except civic_refresh.RefreshBusy:
        error, status = "Source refresh is in progress. No decision was saved.", 409
    except (OSError, sqlite3.Error):
        error, status = "Briefing storage is temporarily unavailable.", 503
    draft = civic_briefings.get_draft(_path(request), identifier, user["id"])
    if draft is None:
        raise HTTPException(404, "Briefing not found.")
    return _detail(
        request,
        user,
        draft,
        {
            "workflow_error": error,
            "workflow_form": form,
            "status": status,
        },
    )


@router.get("/briefings/{identifier}", include_in_schema=False)
def briefing_detail(request: Request, identifier: str):
    """Sharing is explicit per draft; no administrator-wide draft access exists."""
    user = security.authenticate(request)
    if user is None:
        return RedirectResponse("/login", status_code=303)
    draft = civic_briefings.get_draft(_path(request), identifier, user["id"])
    if draft is None:
        raise HTTPException(404, "Briefing not found.")
    return _detail(request, user, draft)


@router.post("/briefings/{identifier}", include_in_schema=False)
async def briefing_edit(request: Request, identifier: str):
    """A reviewer cannot edit, reassign or replace evidence through a direct POST."""
    user = security.require_user(request)
    draft = civic_briefings.get_draft(_path(request), identifier, user["id"])
    if draft is None or draft["owner_id"] != user["id"]:
        raise HTTPException(404, "Briefing not found.")
    form = await _form(request)
    try:
        values = Edit.model_validate(form).model_dump()
        assigned = civic_briefings.reviewer(
            request.app.state.settings,
            values.pop("reviewer_username"),
            owner_id=user["id"],
        )
        values.update(
            reviewer_id=assigned["id"] if assigned else None,
            reviewer_username=assigned["username"] if assigned else None,
        )
        if not civic_briefings.update(_path(request), identifier, user["id"], values):
            draft = civic_briefings.get_draft(_path(request), identifier, user["id"])
            return _detail(
                request,
                user,
                draft,
                {
                    "error": "A newer revision was saved. Your unsaved text is below. "
                    "Reload the current version before editing again.",
                    "form": form,
                    "status": 409,
                },
            )
        return RedirectResponse(f"/briefings/{identifier}?saved=1", status_code=303)
    except (ValidationError, ValueError):
        return _detail(
            request,
            user,
            draft,
            {
                "form": form,
                "error": "Check the title, body and reviewer.",
                "status": 422,
            },
        )
    except (OSError, sqlite3.Error):
        raise HTTPException(
            503, "Briefing storage is temporarily unavailable."
        ) from None
