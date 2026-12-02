"""Public saved-source pages expose no upstream fetch or paid operation."""

from fastapi import APIRouter, HTTPException, Query, Request

from app import civic_sources

router = APIRouter()


def _render(request, reader):
    if reader is None:
        raise HTTPException(404, "This source is not in the saved public collection.")
    return request.app.state.templates.TemplateResponse(
        request=request, name="source_detail.html", context={"source_reader": reader}
    )


def _query_fields(request, allowed):
    if set(request.query_params) - allowed or any(
        len(request.query_params.getlist(name)) > 1 for name in allowed
    ):
        raise HTTPException(422, "Submit only one value for each saved citation field.")


@router.get("/meetings/{source_id}", include_in_schema=False)
@router.get("/sources/records/{source_id}", include_in_schema=False)
def source_record_page(
    request: Request,
    source_id: str,
    version: int | None = Query(default=None, ge=1, le=2147483647),
    chunk: str | None = Query(default=None, min_length=1, max_length=140),
):
    """Old versions remain explicit gaps while current evidence stays readable."""
    _query_fields(request, {"version", "chunk"})
    try:
        reader = civic_sources.record_view(
            request.app.state.civic_database, source_id, version=version, chunk=chunk
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if request.url.path.startswith("/meetings/") and reader and not reader["meeting"]:
        reader = None
    return _render(request, reader)


@router.get("/sources/feeds/{identifier}", include_in_schema=False)
def source_feed_page(
    request: Request,
    identifier: str,
    reference: str | None = Query(default=None, min_length=1, max_length=100),
):
    """Show only one fixed manifest feed and its existing validated cache fields."""
    _query_fields(request, {"reference"})
    try:
        reader = civic_sources.feed_view(
            request.app.state.civic_database, identifier, reference=reference
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return _render(request, reader)
