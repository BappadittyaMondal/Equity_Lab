"""IERL AI Equity Intelligence OS — Integrated Production Server.

Serves the institutional research frontend and FastAPI backend API engines.
"""

import os
import sys

# Ensure project root is in sys.path so 'import app...' works regardless of working directory
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)
app_dir = os.path.abspath(os.path.dirname(__file__))
if app_dir not in sys.path:
    sys.path.insert(0, app_dir)

from fastapi import FastAPI, Request, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

try:
    from app.core.config import settings
    # Validate CORS settings for production environment
    settings._validate_cors_settings()
    from app.core.security import ApiSecurityMiddleware, SecurityHeadersMiddleware, verify_api_key
    from app.api import health, market, comparison, probability, options, strategies, query, research_data, watchlist, decision, watchlist_digest, monitoring, admin, portfolio, multibagger, technical, user_feedback, genai_redteam, ai_committee_api, turnaround, research_phase139, surveillance_data
except ModuleNotFoundError as err:
    # If the error is due to top-level app package resolution, try fallback, otherwise re-raise the missing package error loudly
    if err.name in ("app", "core", "api") or (err.name and err.name.startswith("app.")):
        try:
            from core.config import settings
            settings._validate_cors_settings()
            from core.security import ApiSecurityMiddleware, SecurityHeadersMiddleware, verify_api_key
            import health, market, comparison, probability, options, strategies, query, research_data, watchlist, decision, watchlist_digest, monitoring, admin, portfolio, multibagger, technical, user_feedback, genai_redteam, ai_committee_api, turnaround, surveillance_data
        except ModuleNotFoundError as inner_err:
            import logging
            logging.getLogger(__name__).error(f"Failed to import required backend router: {inner_err}")
            raise inner_err
    else:
        import logging
        logging.getLogger(__name__).error(f"Failed to start server due to missing dependency '{err.name}': {err}")
        raise err
import asyncio
import logging
import json
from contextlib import asynccontextmanager

# Configure structured JSON logging if enabled in settings
if getattr(settings, "LOG_FORMAT", "text") == "json":
    class JSONFormatter(logging.Formatter):
        """Structured JSON log formatter for cloud-native log aggregation."""
        def format(self, record: logging.LogRecord) -> str:
            log_obj = {
                "timestamp": self.formatTime(record, self.datefmt),
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
            }
            if record.exc_info:
                log_obj["exception"] = self.formatException(record.exc_info)
            return json.dumps(log_obj)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())
    logging.root.handlers = [handler]
    logging.root.setLevel(logging.INFO)

logger = logging.getLogger(__name__)

async def _background_market_data_refresh_loop():
    """Background task running every 6 hours to ensure target market data is fresh (<72h gap)."""
    try:
        from app.services.market_data import AutoRefreshMarketDataService
    except ImportError:
        from services.market_data import AutoRefreshMarketDataService
    
    while True:
        try:
            logger.info("Triggering automated background market data freshness sync...")
            res = await AutoRefreshMarketDataService.auto_refresh_universe(max_age_hours=72)
            logger.info("Automated background market data refresh completed: %s", res)
            try:
                from app.services.data_ingestion.smart_money_sync import SmartMoneySyncService
                sm_svc = SmartMoneySyncService()
                deals_sync = await asyncio.to_thread(sm_svc.fetch_and_store_nse_large_deals)
                surv_sync = await asyncio.to_thread(sm_svc.fetch_and_store_nse_surveillance)
                logger.info("Automated background smart-money & surveillance sync completed: deals=%s surv=%s", deals_sync, surv_sync)
            except Exception as sm_err:
                logger.warning("Automated background smart-money/surveillance sync encountered warning: %s", sm_err)
            try:
                from app.services.decision_brain.arbiter import precalculate_universe_scorecards
                calc_res = precalculate_universe_scorecards()
                logger.info("Asynchronous pre-computation of universe scorecards completed: %s", calc_res)
            except Exception as calc_err:
                logger.warning("Universe scorecard pre-computation encountered warning: %s", calc_err)
        except Exception as e:
            logger.warning("Automated background market data refresh loop encountered error: %s", e)
        # Wait 6 hours before next automatic scan cycle
        await asyncio.sleep(21600)

async def _background_model_retrain_loop():
    """Background task running every 24 hours to automatically evaluate and retrain baseline ML model."""
    while True:
        try:
            # Wait 24 hours between retraining cycles
            await asyncio.sleep(86400)
            logger.info("Triggering automated background ML model retraining evaluation...")
            try:
                from app.services.ml.baseline_model import evaluate_and_retrain_model
            except ImportError:
                from services.ml.baseline_model import evaluate_and_retrain_model
            res = evaluate_and_retrain_model()
            logger.info("Automated background ML model retraining completed: %s", res)
        except Exception as e:
            logger.warning("Automated background ML model retraining loop encountered error: %s", e)

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        from app.core.boot_guards import enforce_production_boot_invariants
        enforce_production_boot_invariants()
    except Exception as e:
        if isinstance(e, RuntimeError):
            raise e
        logger.warning(f"Database health startup check warning: {e}")
    is_serverless = bool(os.getenv("VERCEL") == "1" or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    refresh_task = None
    retrain_task = None
    if not is_serverless:
        run_bg = os.getenv("RUN_BACKGROUND_TASKS", "true").lower() == "true"
        is_primary_worker = os.getenv("WORKER_ID", "0") == "0"
        if run_bg and is_primary_worker:
            refresh_task = asyncio.create_task(_background_market_data_refresh_loop())
            retrain_task = asyncio.create_task(_background_model_retrain_loop())
        else:
            logger.info("Non-primary worker or RUN_BACKGROUND_TASKS=false — skipping redundant background tasks.")
    else:
        logger.info("Serverless environment detected — skipping long-running background tasks.")
    yield
    if refresh_task:
        refresh_task.cancel()
    if retrain_task:
        retrain_task.cancel()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=settings.DESCRIPTION,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(ApiSecurityMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

# Restrict CORS to explicit allowed origins from environment configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS if settings.ALLOWED_ORIGINS else ["http://localhost:3000", "http://127.0.0.1:8000", "http://localhost:8000", "https://equity-lab-c90s.onrender.com"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# Include API Routers under /api/v1
# Health check endpoints stay unauthenticated for infrastructure monitoring / readiness probes
app.include_router(health.router)

@app.get("/health", include_in_schema=False)
@app.get("/api/health", include_in_schema=False)
def get_root_health_status():
    return health.get_health_status()

# All product API routers require API key authentication
auth_deps = [Depends(verify_api_key)]
app.include_router(market.router, dependencies=auth_deps)
app.include_router(comparison.router, dependencies=auth_deps)
app.include_router(probability.router, dependencies=auth_deps)
app.include_router(options.router, dependencies=auth_deps)
app.include_router(strategies.router, dependencies=auth_deps)
app.include_router(query.router, dependencies=auth_deps)
app.include_router(research_data.router, dependencies=auth_deps)
app.include_router(watchlist.router, dependencies=auth_deps)
app.include_router(decision.router, dependencies=auth_deps)
app.include_router(watchlist_digest.router, dependencies=auth_deps)
app.include_router(monitoring.router, dependencies=auth_deps)
app.include_router(portfolio.router, dependencies=auth_deps)
app.include_router(multibagger.router, dependencies=auth_deps)
app.include_router(technical.router, dependencies=auth_deps)
app.include_router(user_feedback.router, dependencies=auth_deps)
app.include_router(genai_redteam.router, dependencies=auth_deps)
app.include_router(ai_committee_api.router, dependencies=auth_deps)
app.include_router(turnaround.router, dependencies=auth_deps)
app.include_router(research_phase139.router, dependencies=auth_deps)
app.include_router(admin.router, dependencies=auth_deps)

from app.api.surveillance_data import router as surveillance_data_router
app.include_router(surveillance_data_router, dependencies=auth_deps)  # Phase 150 C3: secured — was unauthenticated
# Mount Frontend Assets
frontend_dir = os.path.join(os.path.dirname(__file__), "../frontend_deploy")
if os.path.exists(frontend_dir):
    app.mount("/static", StaticFiles(directory=frontend_dir), name="static")
    js_dir = os.path.join(frontend_dir, "js")
    if os.path.exists(js_dir):
        app.mount("/js", StaticFiles(directory=js_dir), name="js")
    comp_dir = os.path.join(frontend_dir, "components")
    if os.path.exists(comp_dir):
        app.mount("/components", StaticFiles(directory=comp_dir), name="components")
    data_dir = os.path.join(frontend_dir, "data")
    if os.path.exists(data_dir):
        app.mount("/data", StaticFiles(directory=data_dir), name="data")

@app.get("/", include_in_schema=False)
def serve_ui():
    index_path = os.path.join(frontend_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"status": "ONLINE", "message": "Backend engine active. Frontend UI loading."}


@app.get("/style.css", include_in_schema=False)
def serve_ui_stylesheet():
    stylesheet_path = os.path.join(frontend_dir, "style.css")
    if os.path.exists(stylesheet_path):
        return FileResponse(stylesheet_path, media_type="text/css")
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Frontend stylesheet is unavailable."})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
