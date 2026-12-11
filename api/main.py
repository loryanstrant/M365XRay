"""FastAPI application entrypoint.

Exposes a ``/health`` endpoint that verifies database connectivity and, in
production, serves the built frontend bundle. Feature routers are mounted in
later phases.
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from shared.version import APP_VERSION
from fastapi.responses import JSONResponse
from sqlalchemy import text

from shared.config import settings
from shared.db import engine

logging.basicConfig(level=settings.log_level)
logger = logging.getLogger("api")


async def _seed_admin_from_env() -> None:
    """Create a first admin from ADMIN_USERNAME/ADMIN_PASSWORD when no users exist."""
    if not (settings.admin_username and settings.admin_password):
        return
    from sqlalchemy import func, select

    from shared.db import SessionLocal
    from shared.models import AppUser
    from shared.security import hash_password

    async with SessionLocal() as session:
        count = await session.scalar(select(func.count()).select_from(AppUser))
        if count:
            return
        session.add(
            AppUser(
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
                role="admin",
            )
        )
        await session.commit()
        logger.info("Seeded initial admin user '%s'.", settings.admin_username)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Run database migrations to head before serving traffic."""
    if os.getenv("RUN_MIGRATIONS_ON_STARTUP", "true").lower() != "false":
        try:
            from shared.migrate import upgrade_to_head

            upgrade_to_head()
        except Exception as exc:  # pragma: no cover - startup diagnostics
            logger.error("Migration on startup failed: %s", exc)
    try:
        await _seed_admin_from_env()
    except Exception as exc:  # pragma: no cover - startup diagnostics
        logger.error("Admin seeding failed: %s", exc)
    yield


# Same definition as Settings.is_production, so APP_ENV=prod also switches the docs off.
_PRODUCTION = settings.is_production

app = FastAPI(
    title="M365 X-Ray",
    version=APP_VERSION,
    description=(
        "Inventories a Microsoft 365 tenant from Microsoft Graph and reports on it "
        "in a connected way."
    ),
    lifespan=lifespan,
    # Interactive API docs are for development; production doesn't advertise the API.
    docs_url=None if _PRODUCTION else "/docs",
    redoc_url=None if _PRODUCTION else "/redoc",
    openapi_url=None if _PRODUCTION else "/openapi.json",
)

# The SPA loads only its own scripts. Styles allow inline because branding
# injects a <style> element and charts set style attributes; images allow
# data:/blob: for logo previews.
_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    # Swagger UI (development only) loads from a CDN, so it keeps its own policy.
    if not request.url.path.startswith(_DOC_PATHS):
        headers.setdefault("Content-Security-Policy", _CSP)
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    if (forwarded or request.url.scheme) == "https":
        headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.get("/health", tags=["system"])
async def health() -> JSONResponse:
    """Liveness/readiness probe: returns 200 only when the database is reachable.

    No authentication, so the body says only whether it is up. The reason for a
    failure (a database error can name the host and user) goes to the log.
    """
    db_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        logger.warning("Health check failed: database unavailable: %s", exc)

    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={"status": "ok" if db_ok else "degraded", "database": db_ok},
    )


def _register_routers() -> None:
    """Mount feature routers (kept in a function so imports stay lazy-free)."""
    from api.routers import admin, audience, auth, branding, metrics, runs, tenant
    from api.routers import licences  # issue #13
    from api.routers import groups  # issue #18

    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(runs.router)
    app.include_router(metrics.common_router)
    # One router per audience, each gated at the router (api.routers.audience).
    app.include_router(audience.person_router)
    app.include_router(audience.manager_router)
    app.include_router(audience.adoption_router)
    app.include_router(tenant.router)
    app.include_router(licences.router)  # issue #13
    app.include_router(licences.admin_router)  # issue #13
    from api.routers import devices  # issue #19

    app.include_router(devices.router)
    # Users (issue #14): the adoption list routes first, so /inventory/users/facets is
    # not taken for a user ID by the person-scoped /inventory/users/{user_id}.
    from api.routers import users

    app.include_router(users.router)
    app.include_router(users.person_router)
    app.include_router(groups.router)  # issue #18
    from api.routers import bookings  # issue #20

    app.include_router(bookings.router)
    from api.routers import permissions as permissions_router  # issue #23

    app.include_router(permissions_router.router)
    # Overview and Users by manager (issue #21).
    from api.routers import managers, overview

    app.include_router(overview.router)
    from api.routers import trends as trends_routes  # issue #140: /metrics/trends

    app.include_router(trends_routes.router)
    app.include_router(managers.router)
    app.include_router(managers.team_router)
    from api.routers import guests  # issue #16: /inventory/guests (never /guests, a SPA route)

    # The adoption list routes first, so /summary is never read as a path parameter.
    app.include_router(guests.router)
    app.include_router(guests.person_router)
    from api.routers import planner  # issue #36: /inventory/planner (never /planner, a SPA route)

    app.include_router(planner.router)
    from api.routers import sharepoint  # issues #42, #43: /inventory/sharepoint (pages are /sharepoint-*)

    app.include_router(sharepoint.router)
    from api.routers import sharepoint_overview  # issues #47, #165: overview, storage, hubs, Site 360

    app.include_router(sharepoint_overview.router)
    from api.routers import powerplatform  # issue #50: /inventory/power-platform

    app.include_router(powerplatform.router)
    from api.routers import powerbi  # issues #51, #52: /inventory/powerbi (never /powerbi, a SPA route)

    app.include_router(powerbi.router)
    from api.routers import teams as teams_routes  # issues #33, #34: /inventory/teams, /inventory/shared-channels

    app.include_router(teams_routes.router)
    app.include_router(teams_routes.shared_router)
    from api.routers import cross_tenant  # issue #28: /inventory/cross-tenant (admin)

    app.include_router(cross_tenant.router)
    from api.routers import admin_roles  # issue #24: /admin/roles (the page is /admin-roles)

    app.include_router(admin_roles.router)
    # Apps (issues #25-#27): admin only, /admin/apps (never /apps, a SPA route). The fixed
    # paths are declared before /{app_id} inside the router.
    from api.routers import apps as apps_routes

    app.include_router(apps_routes.router)
    from api.routers import concerns as concerns_routes  # issue #29: /admin/concerns, /admin/thresholds

    app.include_router(concerns_routes.router)
    from api.routers import group_activity  # issue #39: /inventory/group-activity (never /group-activity)

    app.include_router(group_activity.router)
    from api.routers import profile_extras, secure_score  # issues #59, #61: /inventory/... (never SPA routes)

    app.include_router(profile_extras.router)
    app.include_router(secure_score.router)
    from api.routers import usage_reports as usage_reports_routes  # issues #54, #55: /inventory/usage-reports

    app.include_router(usage_reports_routes.router)
    from api.routers import activity as activity_routes  # issue #56: /inventory/activity (never /activity)

    app.include_router(activity_routes.router)
    from api.routers import teams_apps as teams_apps_routes  # issue #35: /inventory/teams-apps (admin)

    app.include_router(teams_apps_routes.router)
    from api.routers import files as files_routes  # issues #44, #45: /inventory/media-files, /inventory/onedrive/...

    app.include_router(files_routes.media_router)
    app.include_router(files_routes.accounts_router)
    app.include_router(files_routes.user_lists_router)
    app.include_router(files_routes.files_router)
    from api.routers import calendar_sharing as calendar_sharing_routes  # issue #46: /inventory/calendar-sharing (admin)

    app.include_router(calendar_sharing_routes.router)
    from api.routers import classic as classic_routes  # issue #167: /api/classic/... (one package, five area files)

    app.include_router(classic_routes.router)
    from api.routers import footprint as footprint_routes  # issues #57, #157, #164: /me/footprint, /inventory/users/{id}/footprint

    app.include_router(footprint_routes.me_router)
    app.include_router(footprint_routes.user_router)
    # Branding must be registered here, before _mount_frontend() below.
    # After it, the SPA catch-all would swallow these paths and return
    # index.html with a 200 — which looks like success everywhere except
    # the browser.
    app.include_router(branding.public_router)
    app.include_router(branding.admin_router)
    from api.routers import admin_ask, ask as ask_routes  # issue #67: /ask/... (never /ask, a SPA route), /admin/ask/...

    app.include_router(ask_routes.status_router)
    app.include_router(ask_routes.router)
    app.include_router(admin_ask.router)


_register_routers()


def _mount_frontend() -> None:
    """Serve the built SPA bundle when it exists (production single-container).

    Static assets are served directly; any other GET path falls back to
    ``index.html`` so the client-side router handles deep links (e.g. /settings).
    API routes registered above always take precedence.
    """
    dist = settings.frontend_dist
    index_path = os.path.join(dist, "index.html")
    if not os.path.isfile(index_path):
        logger.info("Frontend bundle not found at %s (dev mode)", dist)
        return

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    # Cache policy, and why it is split.
    #
    # Vite gives every asset a content hash in its filename, so an asset URL
    # never changes meaning: it can be cached forever. index.html is the
    # opposite — its URL never changes but its contents do, because it names
    # the current hashed bundle.
    #
    # Serving index.html with no cache directive at all (which is what this
    # did) lets the browser apply its own heuristic and hold on to it. The
    # result is an upgraded deployment where the server has the new bundle,
    # says so correctly, and the browser keeps asking for the old one it still
    # remembers — indistinguishable, from the outside, from a deploy that
    # silently failed.
    ASSET_CACHE = "public, max-age=31536000, immutable"
    HTML_CACHE = "no-cache"  # revalidate every time; the file is ~0.5 KB

    class ImmutableAssets(StaticFiles):
        async def get_response(self, path: str, scope):
            response = await super().get_response(path, scope)
            if response.status_code == 200:
                response.headers["Cache-Control"] = ASSET_CACHE
            return response

    assets_dir = os.path.join(dist, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", ImmutableAssets(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str) -> FileResponse:
        candidate = os.path.join(dist, full_path)
        if full_path and os.path.isfile(candidate):
            # Files served from the bundle root (favicon, logos, the suite
            # thumbnails) keep their names across releases, so they have to
            # revalidate too or a refreshed logo never arrives.
            return FileResponse(candidate, headers={"Cache-Control": HTML_CACHE})
        return FileResponse(index_path, headers={"Cache-Control": HTML_CACHE})

    logger.info("Serving frontend bundle from %s", dist)


_mount_frontend()
