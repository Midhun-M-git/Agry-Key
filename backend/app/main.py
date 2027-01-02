import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.middleware.rate_limit import RateLimitMiddleware
from app.routers import (
    admin,
    advisory,
    auth,
    blockchain,
    community,
    crops,
    data_quality,
    decision,
    financial,
    geo,
    health,
    i18n,
    marketplace,
    market,
    models as model_routes,
    notifications,
    onboarding,
    orders,
    payment,
    profit,
    schemes,
    services,
    soil,
    weather,
)

from pathlib import Path
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.core.database import Base, engine, SessionLocal
import app.models  # noqa: F401
from app.intelligence.ingestion.scheduler import ingestion_scheduler
from app.routers.health import verify_startup_provenance
from app.routers.schemes import seed_schemes

logger = logging.getLogger("app.main")


def get_expected_alembic_heads() -> set[str]:
    """Return expected Alembic head revision IDs configured in backend/alembic.ini."""
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_ini = backend_dir / "alembic.ini"
    alembic_cfg = AlembicConfig(str(alembic_ini))
    script_dir = ScriptDirectory.from_config(alembic_cfg)
    return set(script_dir.get_heads())


def verify_deployed_schema_migrated(target_engine=engine) -> None:
    """In deployed environments, verify DB matches expected Alembic head(s) rather than create_all()."""
    inspector = inspect(target_engine)
    if not inspector.has_table("alembic_version"):
        raise RuntimeError(
            "Database schema is not initialized (missing 'alembic_version' table). "
            "Run 'alembic upgrade head' before starting deployed services."
        )
    with target_engine.connect() as conn:
        rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
    applied_revisions = {row[0] for row in rows if row and row[0]}
    if not applied_revisions:
        raise RuntimeError(
            "Database 'alembic_version' has no applied revision. "
            "Run 'alembic upgrade head' before starting deployed services."
        )
    expected_heads = get_expected_alembic_heads()
    if applied_revisions != expected_heads:
        raise RuntimeError(
            f"Database schema revision mismatch: applied={sorted(applied_revisions)}, "
            f"expected={sorted(expected_heads)}. Run 'alembic upgrade head' before starting deployed services."
        )


def bootstrap_crop_catalog_if_empty() -> None:
    """Load bundled crop suitability/cost templates when the catalog is empty.

    Idempotent and safe on every startup: it is a strict no-op once the catalog
    holds rows, and the shipped templates carry no rows by default, so it performs
    no writes unless an operator has supplied real benchmark data.
    """
    from app.models.economics import CropSuitability
    from app.services.crop_data_loader import load_crop_suitability_and_costs

    db = SessionLocal()
    try:
        if db.query(CropSuitability.id).first() is not None:
            return
        result = load_crop_suitability_and_costs(db)
        if (result.get("suitability_loaded") or 0) + (result.get("costs_loaded") or 0):
            logger.info(
                "Bootstrapped crop catalog: %s suitability and %s cost rows",
                result.get("suitability_loaded", 0),
                result.get("costs_loaded", 0),
            )
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Render deployment safety check
    import os, sys
    if os.environ.get("RENDER") and str(settings.ENVIRONMENT).lower() in ("development", "dev", "test", "testing", "local"):
        logger.critical(f"CRITICAL: Refusing to start on Render with ENVIRONMENT={settings.ENVIRONMENT}")
        raise RuntimeError(
            f"Security Violation: Deployed services on Render cannot run with ENVIRONMENT='{settings.ENVIRONMENT}'. "
            "Must be 'staging' or 'production'."
        )

    if not settings.is_deployed:
        Base.metadata.create_all(bind=engine)
    else:
        verify_deployed_schema_migrated(engine)
    db = SessionLocal()
    try:
        # Deployment Lockdown: Fail-closed if demo seed data or demo users are detected in production
        lockdown_err = verify_startup_provenance(db, force=True)
        if lockdown_err and settings.is_deployed:
            logger.critical(f"CRITICAL: Production startup aborted! {lockdown_err}")
            sys.exit(1)
    finally:
        db.close()

    if getattr(settings, "BOOTSTRAP_CROP_DATA_ON_STARTUP", True):
        try:
            bootstrap_crop_catalog_if_empty()
        except Exception:
            logger.exception("Crop catalog bootstrap failed; continuing startup")

    ingestion_scheduler.start()
    startup_ingestion_task = None
    if getattr(settings, "RUN_INGESTION_ON_STARTUP", False):
        startup_ingestion_task = asyncio.create_task(
            asyncio.to_thread(ingestion_scheduler.run_full_cycle)
        )
        logger.info("Startup ingestion cycle scheduled (RUN_INGESTION_ON_STARTUP=true)")
    try:
        yield
    finally:
        if startup_ingestion_task is not None and not startup_ingestion_task.done():
            startup_ingestion_task.cancel()
        await ingestion_scheduler.stop()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if settings.is_deployed else "/docs",
    redoc_url=None if settings.is_deployed else "/redoc",
    openapi_url=None if settings.is_deployed else f"{settings.API_V1_STR}/openapi.json",
)

origins = (
    settings.CORS_ORIGINS
    if isinstance(settings.CORS_ORIGINS, list)
    else [settings.CORS_ORIGINS]
)
is_wildcard = origins == ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=not is_wildcard,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(RateLimitMiddleware, max_requests=120, window_seconds=60)

# Include Routers
from app.routers import federated, google_login, learning, voice, knowledge_pack

app.include_router(knowledge_pack.router, prefix=settings.API_V1_STR)

app.include_router(voice.router, prefix=settings.API_V1_STR)
app.include_router(learning.router, prefix=settings.API_V1_STR)
app.include_router(federated.router, prefix=settings.API_V1_STR)
app.include_router(google_login.router, prefix=settings.API_V1_STR)
app.include_router(health.router, prefix=settings.API_V1_STR)
app.include_router(auth.router, prefix=settings.API_V1_STR)
app.include_router(auth.router, prefix="/api")  # Supports /api/auth/request-otp and /api/auth/verify-otp
app.include_router(geo.router, prefix=settings.API_V1_STR)
app.include_router(i18n.router, prefix=settings.API_V1_STR)
app.include_router(onboarding.router, prefix=settings.API_V1_STR)
app.include_router(advisory.router, prefix=f"{settings.API_V1_STR}/advisory", tags=["advisory"])
app.include_router(weather.router, prefix=settings.API_V1_STR)
app.include_router(marketplace.router, prefix=settings.API_V1_STR)
app.include_router(market.router, prefix=settings.API_V1_STR)
app.include_router(orders.router, prefix=settings.API_V1_STR)
app.include_router(payment.router, prefix=settings.API_V1_STR)
app.include_router(blockchain.router, prefix=settings.API_V1_STR)
app.include_router(admin.router, prefix=settings.API_V1_STR)
app.include_router(schemes.router, prefix=settings.API_V1_STR)
app.include_router(notifications.router, prefix=settings.API_V1_STR)
app.include_router(community.router, prefix=settings.API_V1_STR)
app.include_router(soil.router, prefix=settings.API_V1_STR)
app.include_router(services.router, prefix=settings.API_V1_STR)
app.include_router(crops.router, prefix=settings.API_V1_STR)
app.include_router(decision.router, prefix=settings.API_V1_STR)
app.include_router(financial.router, prefix=settings.API_V1_STR)
app.include_router(data_quality.router, prefix=settings.API_V1_STR)
app.include_router(model_routes.router, prefix=settings.API_V1_STR)
app.include_router(profit.router, prefix=settings.API_V1_STR)

# Backward-compatible alias mounts without /api/v1 prefix
app.include_router(community.router)
app.include_router(market.router)
app.include_router(marketplace.router)
app.include_router(orders.router)
app.include_router(soil.router)



@app.api_route("/", methods=["GET", "HEAD"])
def root():
    return {
        "name": settings.PROJECT_NAME,
        "docs": "/docs",
        "health": f"{settings.API_V1_STR}/health",
    }


@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc):
    logging.getLogger(__name__).exception(
        "Unhandled exception on %s %s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


