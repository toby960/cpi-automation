import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ComponentType, type ReactNode, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'

import { LoginPage } from '../features/auth/LoginPage'
import { DashboardPage } from '../features/dashboard/DashboardPage'
import { DocumentDetailPage } from '../features/documents/DocumentDetailPage'
import { DocumentsPage } from '../features/documents/DocumentsPage'
import { CostCodeDetailPage, CostCodesPage } from '../features/cost-codes/CostCodePages'
import { MaterialDetailPage, MaterialsPage } from '../features/materials/MaterialPages'
import { ProjectDetailPage, ProjectsPage } from '../features/projects/ProjectPages'
import { NewPurchaseOrderPage, PurchaseOrderDetailPage, PurchaseOrdersPage } from '../features/purchase-orders/PurchaseOrderPages'
import { DeliveriesPage, DeliveryDetailPage, ReceivePage } from '../features/receiving/ReceivingPages'
import { AccountingPage } from '../features/accounting/AccountingPage'
import { ReportsPage } from '../features/reports/ReportsPage'
import { AuditLogPage } from '../features/audit/AuditPages'
import { AccountPage } from '../features/account/AccountPage'
import { AcceptInvitePage, ResetPasswordPage } from '../features/account/TokenPages'
import { OrganizationSettingsPage } from '../features/settings/OrganizationSettingsPage'
import { ApprovalPoliciesPage, ApprovalsPage } from '../features/approvals/ApprovalPages'
import { ExceptionsPage } from '../features/exceptions/ExceptionsPage'
import { InvoiceDetailPage, InvoicesPage } from '../features/invoices/InvoicePages'
import { NewRequisitionPage, RequisitionDetailPage, RequisitionsPage } from '../features/requisitions/RequisitionPages'
import { MembersPage } from '../features/settings/MembersPage'
import { VendorDetailPage, VendorsPage } from '../features/vendors/VendorPages'
import { useMe, usePermission } from '../lib/auth/session'
import { AppShell } from './AppShell'

function AuthenticatedApp() {
  const me = useMe()
  if (me.isPending) return <p className="p-6 text-slate-600">Loading…</p>
  if (me.isError) {
    return (
      <div role="alert" className="p-6">
        <p>Unable to load your session: {me.error.message}</p>
        <button type="button" className="mt-2 underline" onClick={() => me.refetch()}>
          Retry
        </button>
      </div>
    )
  }
  if (!me.data) return <Navigate to="/login" replace />
  return <AppShell me={me.data} />
}

function RequirePermission({ permission, children }: { permission: string | string[]; children: ReactNode }) {
  // UX only: the server enforces the same permission on every request.
  if (!usePermission(permission)) {
    return (
      <p role="alert" className="rounded border border-slate-200 bg-white p-4">
        You do not have access to this page.
      </p>
    )
  }
  return children
}

const GUARDED_ROUTES: [string, string | string[], ComponentType][] = [
  ['projects', 'projects:read', ProjectsPage],
  ['projects/:id', 'projects:read', ProjectDetailPage],
  ['vendors', 'vendors:read', VendorsPage],
  ['vendors/:id', 'vendors:read', VendorDetailPage],
  ['materials', 'materials:read', MaterialsPage],
  ['materials/:id', 'materials:read', MaterialDetailPage],
  ['cost-codes', 'cost_codes:read', CostCodesPage],
  ['cost-codes/:id', 'cost_codes:read', CostCodeDetailPage],
  ['documents', ['documents:read', 'documents:upload'], DocumentsPage],
  ['documents/:id', ['documents:read', 'documents:upload'], DocumentDetailPage],
  ['purchase-orders', 'purchase_orders:read', PurchaseOrdersPage],
  ['purchase-orders/new', 'purchase_orders:manage', NewPurchaseOrderPage],
  ['purchase-orders/:id', 'purchase_orders:read', PurchaseOrderDetailPage],
  ['receiving/new', 'receiving:create', ReceivePage],
  ['deliveries', 'receiving:read', DeliveriesPage],
  ['deliveries/:id', 'receiving:read', DeliveryDetailPage],
  ['invoices', 'invoices:read', InvoicesPage],
  ['invoices/:id', 'invoices:read', InvoiceDetailPage],
  ['exceptions', 'exceptions:read', ExceptionsPage],
  ['requisitions', 'requisitions:read', RequisitionsPage],
  ['requisitions/new', 'requisitions:create', NewRequisitionPage],
  ['requisitions/:id', 'requisitions:read', RequisitionDetailPage],
  ['approvals', 'approvals:read', ApprovalsPage],
  ['accounting', 'accounting:read', AccountingPage],
  ['reports', 'reports:read', ReportsPage],
  ['audit-log', 'audit:read', AuditLogPage],
  ['settings/approval-policies', 'approvals:read', ApprovalPoliciesPage],
  ['settings/members', 'members:read', MembersPage],
  ['settings/organization', 'org:read', OrganizationSettingsPage],
]

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/accept-invite" element={<AcceptInvitePage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<AuthenticatedApp />}>
        <Route path="account" element={<AccountPage />} />
        <Route index element={<DashboardPage />} />
        {GUARDED_ROUTES.map(([path, permission, Page]) => (
          <Route
            key={path}
            path={path}
            element={
              <RequirePermission permission={permission}>
                <Page />
              </RequirePermission>
            }
          />
        ))}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false } } }),
  )
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  )
}
