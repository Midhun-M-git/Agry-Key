from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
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
    schemes,
    services,
    soil,
    weather,
)

from app.core.database import Base, engine, SessionLocal
import app.models  # noqa: F401
from app.intelligence.ingestion.scheduler import ingestion_scheduler
from app.routers.health import verify_startup_provenance
from app.routers.schemes import seed_schemes


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Render deployment safety check
    import os, sys, logging
    if os.environ.get("RENDER") and str(settings.ENVIRONMENT).lower() in ("development", "dev", "test", "testing", "local"):
        logger = logging.getLogger("app.main")
        logger.critical(f"CRITICAL: Refusing to start on Render with ENVIRONMENT={settings.ENVIRONMENT}")
        raise RuntimeError(
            f"Security Violation: Deployed services on Render cannot run with ENVIRONMENT='{settings.ENVIRONMENT}'. "
            "Must be 'staging' or 'production'."
        )

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        # Deployment Lockdown: Fail-closed if demo seed data or demo users are detected in production
        lockdown_err = verify_startup_provenance(db, force=True)
        if lockdown_err and settings.is_deployed:
            logger = logging.getLogger("app.main")
            logger.critical(f"CRITICAL: Production startup aborted! {lockdown_err}")
            sys.exit(1)
    finally:
        db.close()

    ingestion_scheduler.start()
    try:
        yield
    finally:
        await ingestion_scheduler.stop()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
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
app.add_middleware(RateLimitMiddleware, max_requests=120, window_seconds=60)

# Include Routers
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
app.include_router(financial.router, prefix=settings.API_V1_STR)
app.include_router(data_quality.router, prefix=settings.API_V1_STR)
app.include_router(model_routes.router, prefix=settings.API_V1_STR)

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
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


