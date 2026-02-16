"""FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

from .api import products as api_products
from .api import categories as api_categories
from .api import sync as api_sync
from .api import ozon as api_ozon
from .ui.routes import router as ui_router


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Startup / shutdown events."""
    from .scheduler.jobs import start_scheduler, stop_scheduler

    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title="StripMag → Ozon Sync",
    version="0.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="app/ui/static"), name="static")

# API routes
app.include_router(api_products.router, prefix="/api")
app.include_router(api_categories.router, prefix="/api")
app.include_router(api_sync.router, prefix="/api")
app.include_router(api_ozon.router, prefix="/api")

# UI routes
app.include_router(ui_router)
