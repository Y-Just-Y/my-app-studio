"""Save the Ask Newark composer and erase browser-specific chat history."""

import json
import sqlite3

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, UUID4, ValidationError

from app import civic_conversation
from app.features.accounts import api_csrf

router = APIRouter()


def check_owner(request):
    """Prevent a tab opened under a previous login from saving private input."""
    marker = request.headers.get("X-Civic-Chat-Owner")
    if marker is not None and marker != civic_conversation.owner_marker(request):
        raise HTTPException(409, "Your account changed. Reload the page to continue.")


class Meeting(BaseModel):
    """The composer can select a public, versioned meeting profile."""

    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(pattern=r"^newark-meeting-[1-9][0-9]{0,12}$")
    version: int = Field(strict=True, ge=1, le=2147483647)
    title: str = Field(max_length=500)
    profile_url: str = Field(pattern=r"^/meetings/newark-meeting-[1-9][0-9]{0,12}$")


class Composer(BaseModel):
    """No client-authored answer, source list or account selector is accepted."""

    model_config = ConfigDict(extra="forbid")
    draft: str = Field(max_length=1000)
    mode: str = Field(pattern=r"^(search|ai)$")
    meeting: Meeting | None = None
    retry_token: UUID4 | None = None


@router.post("/api/civic/conversation/draft")
async def save_draft(request: Request):
    """Save the draft only after validation of the active browser session."""
    check_owner(request)
    api_csrf(request)
    raw = bytearray()
    async for block in request.stream():
        raw.extend(block)
        if len(raw) > 8192:
            raise HTTPException(413, "Draft is too long.")
    try:
        values = Composer.model_validate(json.loads(raw))
        values.draft.encode("utf-8")
        if values.meeting:
            values.meeting.title.encode("utf-8")
    except (ValidationError, ValueError, UnicodeError, RecursionError):
        raise HTTPException(422, "Invalid conversation draft.") from None
    try:
        identity = civic_conversation.begin(request)
        civic_conversation.draft(request, identity, values)
    except (OSError, ValueError, sqlite3.Error):
        raise HTTPException(
            503, "Conversation saving is temporarily unavailable."
        ) from None
    response = JSONResponse({"saved": True})
    civic_conversation.mark_cookie(request, response, identity)
    return response


@router.post("/api/civic/conversation/clear")
def clear(request: Request):
    """Revoke the thread, including its saved citations and draft."""
    check_owner(request)
    api_csrf(request)
    response = JSONResponse({"cleared": True})
    civic_conversation.clear(request, response)
    return response
