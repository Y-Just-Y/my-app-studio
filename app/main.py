"""Prepared FastAPI shell; branding and student feature routers grow by lesson."""

from datetime import datetime
import os
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from dotenv import load_dotenv
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import (
    assets,
    branding,
    civic_access,
    civic_briefings,
    civic_conversation,
    civic_landing,
    civic_live,
    civic_live_format,
    civic_preferences,
    civic_sources,
    civic_store,
    civic_usage,
    database,
    security,
)
from app.features import (
    accounts,
    conversation,
    briefings,
    civic,
    portfolio,
    preferences,
    roles,
    sources,
)
from app.settings import Settings
from studio_tools.live import revision as current_revision

APP_ROOT = Path(__file__).resolve().parent


def _civic_time(value):
    """Show readable Newark local dates while retaining exact HTML time values."""
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is None:
            return value
        moment = moment.astimezone(ZoneInfo("America/New_York"))
    except (TypeError, ValueError):
        return value or "Not recorded"
    return (
        f"{moment:%b} {moment.day}, {moment.year} · "
        f"{moment.hour % 12 or 12}:{moment.minute:02d} {moment:%p %Z}"
    )


def create_app(settings=None):
    """Create an isolated testable app; no test uses the learner's real database."""
    explicit_settings = settings is not None
    if not explicit_settings:
        load_dotenv(APP_ROOT.parent / ".env", override=False)
    settings = settings or Settings.load()
    database.initialize(settings)
    civic_preferences.initialize(settings)
    application = FastAPI(title="IS373 App Studio", docs_url=None, redoc_url=None)
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[urlsplit(settings.origin).hostname],
        www_redirect=False,
    )
    application.state.settings = settings
    application.state.civic_database = (
        Path(
            os.environ.get(
                "CIVIC_DATABASE", str(settings.database.parent / "civic.sqlite3")
            )
        )
        if not explicit_settings
        else settings.database.parent / "civic.sqlite3"
    )
    application.state.civic_allow_ai = (
        not explicit_settings and os.getenv("CIVIC_AI_ENABLED", "0") == "1"
    )
    civic_store.initialize(application.state.civic_database)
    civic_usage.initialize(application.state.civic_database)
    civic_briefings.initialize(settings.database.parent / "briefings.sqlite3")
    application.state.current_user = security.authenticate
    application.state.brand = branding.load_brand
    application.state.templates = Jinja2Templates(directory=APP_ROOT / "templates")
    application.state.templates.env.globals["asset_url"] = assets.asset_url
    application.state.templates.env.globals["civic_appearance"] = (
        civic_preferences.appearance
    )
    application.state.templates.env.globals["source_page_url"] = (
        civic_sources.source_page_url
    )
    application.state.templates.env.globals["civic_widget_allowance"] = (
        civic_access.allowance
    )
    application.state.templates.env.filters["civic_time"] = _civic_time
    application.state.templates.env.filters.update(
        live_money=civic_live_format.money,
        live_trillions=civic_live_format.trillions,
        live_number=civic_live_format.number,
        live_percent=civic_live_format.percent,
    )
    application.state.live_reload = (
        settings.mode == "development" and os.getenv("STUDIO_LIVE_RELOAD", "1") == "1"
    )
    application.state.templates.env.globals["civic_conversation_state"] = (
        civic_conversation.state
    )
    application.include_router(conversation.router)
    application.include_router(accounts.router)
    application.include_router(roles.router)
    application.include_router(civic.router)
    application.include_router(briefings.router)
    application.include_router(portfolio.router)
    application.include_router(preferences.router)
    application.include_router(sources.router)
    application.state.feature_flags = lambda: {
        "accounts": any(route.path == "/api/me" for route in accounts.router.routes),
        "roles": any(route.path == "/api/admin" for route in roles.router.routes),
    }
    application.mount(
        "/static", StaticFiles(directory=APP_ROOT / "static"), name="static"
    )

    @application.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        # FastAPI's default error can echo rejected input, including passwords.
        details = [
            {key: item[key] for key in ("loc", "msg", "type")}
            for item in error.errors()
        ]
        return JSONResponse({"detail": details}, status_code=422)

    @application.middleware("http")
    async def response_protections(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self'; connect-src 'self'; base-uri 'none'; "
            "frame-src https://newark.granicus.com https://www.youtube-nocookie.com; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        if settings.mode == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @application.get("/", include_in_schema=False)
    def home(request: Request):
        civic_database = application.state.civic_database
        live = civic_live.snapshot(civic_database)
        return application.state.templates.TemplateResponse(
            request=request,
            name="home.html",
            context={
                "civic": civic.status(request),
                "live": live,
                "landing": {
                    **civic_landing.readings(civic_database, live),
                    "spotlights": civic_landing.spotlights(civic_database),
                },
                **civic_preferences.page_context(request),
            },
        )

    @application.get("/api/civic/live")
    def live_data():
        """Serve only cached public figures; visitors cannot trigger upstream calls."""
        return civic_live.snapshot(application.state.civic_database)

    @application.get("/live-dashboard", include_in_schema=False)
    def live_dashboard(request: Request):
        """Refresh the public cards without reloading a form or requesting a model."""
        civic_database = application.state.civic_database
        live = civic_live.snapshot(civic_database)
        return application.state.templates.TemplateResponse(
            request=request,
            name="civic_dashboard_refresh.html",
            context={
                "civic": civic.status(request),
                "live": live,
                "landing": civic_landing.readings(civic_database, live),
                **civic_preferences.page_context(request),
            },
        )

    @application.get("/docs", include_in_schema=False)
    def api_map(request: Request):
        return application.state.templates.TemplateResponse(
            request=request, name="api.html", context={}
        )

    @application.get("/health")
    def health():
        return {"status": "ok", "mode": settings.mode}

    @application.get("/brand.css", include_in_schema=False)
    def brand_css():
        return Response(branding.stylesheet(), media_type="text/css")

    @application.get("/__studio/revision", include_in_schema=False)
    def revision():
        if not application.state.live_reload:
            return JSONResponse({"detail": "Not found"}, status_code=404)

        return {"revision": current_revision()}

    return application
