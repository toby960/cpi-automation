"""Import every model module so ``Base.metadata`` is complete (used by Alembic)."""

from app.core import idempotency as idempotency_models
from app.core import sequences as sequence_models
from app.modules.accounting import models as accounting_models
from app.modules.ai_assist import models as ai_assist_models
from app.modules.approvals import models as approval_models
from app.modules.audit import models as audit_models
from app.modules.auth import models as auth_models
from app.modules.cost_codes import models as cost_code_models
from app.modules.documents import models as document_models
from app.modules.exceptions import models as exception_models
from app.modules.invoices import models as invoice_models
from app.modules.materials import models as material_models
from app.modules.notifications import models as notification_models
from app.modules.organizations import models as organization_models
from app.modules.projects import models as project_models
from app.modules.purchase_orders import models as purchase_order_models
from app.modules.receiving import models as receiving_models
from app.modules.requisitions import models as requisition_models
from app.modules.sourcing import models as sourcing_models
from app.modules.users import models as user_models
from app.modules.vendors import models as vendor_models
from app.workers import models as worker_models

__all__ = [
    "accounting_models",
    "ai_assist_models",
    "approval_models",
    "audit_models",
    "auth_models",
    "cost_code_models",
    "document_models",
    "exception_models",
    "idempotency_models",
    "invoice_models",
    "material_models",
    "notification_models",
    "organization_models",
    "project_models",
    "purchase_order_models",
    "receiving_models",
    "requisition_models",
    "sequence_models",
    "sourcing_models",
    "user_models",
    "vendor_models",
    "worker_models",
]
