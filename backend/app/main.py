"""FastAPI application factory."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI

from app import models  # noqa: F401  (registers all ORM models)
from app.api import health
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware, RequestGuardMiddleware
from app.modules.accounting.router import router as accounting_router
from app.modules.ai_assist.router import router as ai_assist_router
from app.modules.approvals.router import router as approvals_router
from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.cost_codes.router import router as cost_codes_router
from app.modules.documents.router import router as documents_router
from app.modules.exceptions.router import router as exceptions_router
from app.modules.invoices.router import router as invoices_router
from app.modules.materials.router import router as materials_router
from app.modules.notifications.router import router as notifications_router
from app.modules.organizations.router import router as organizations_router
from app.modules.projects.router import router as projects_router
from app.modules.purchase_orders.router import router as purchase_orders_router
from app.modules.receiving.router import router as receiving_router
from app.modules.reporting.router import router as reporting_router
from app.modules.requisitions.router import router as requisitions_router
from app.modules.vendors.router import router as vendors_router

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        # Interactive docs and schema are for development; off in staging/production.
        openapi_url=None if settings.is_production_like else f"{API_PREFIX}/openapi.json",
        docs_url=None if settings.is_production_like else f"{API_PREFIX}/docs",
        redoc_url=None,
    )
    # Added first = runs inside RequestContextMiddleware (request ID and headers on refusals).
    app.add_middleware(RequestGuardMiddleware)
    app.add_middleware(RequestContextMiddleware, hsts=settings.is_production_like)
    register_error_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(health.router)
    api.include_router(auth_router)
    for router in (
        organizations_router,
        projects_router,
        vendors_router,
        materials_router,
        cost_codes_router,
        reporting_router,
        documents_router,
        purchase_orders_router,
        receiving_router,
        invoices_router,
        exceptions_router,
        approvals_router,
        notifications_router,
        requisitions_router,
        accounting_router,
        ai_assist_router,
        audit_router,
    ):
        api.include_router(router)
    app.include_router(api)
    return app


app = create_app()
