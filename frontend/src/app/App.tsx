import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ComponentType, type ReactNode, useState } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes } from 'react-router'

import { ConfirmProvider } from '../components/ConfirmDialog'
import { ToastProvider } from '../components/Toast'
import { Button } from '../components/ui'
import { usePageTitle } from '../components/usePageTitle'
import { errorMessage, isRetryable, shouldRetryQuery } from '../lib/api/errors'
import { ROLE_LABELS } from '../lib/api/types'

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
import { InvoiceDetailPage, InvoicesPage, NewInvoicePage } from '../features/invoices/InvoicePages'
import { NewRequisitionPage, RequisitionDetailPage, RequisitionsPage } from '../features/requisitions/RequisitionPages'
import { MembersPage } from '../features/settings/MembersPage'
import { VendorDetailPage, VendorsPage } from '../features/vendors/VendorPages'
import { useMe, usePermission } from '../lib/auth/session'
import { AppShell } from './AppShell'

function AuthenticatedApp() {
  const me = useMe()
  if (me.isPending) return <p role="status" className="p-6 text-slate-600">Loading…</p>
  if (me.isError) return <SessionError error={me.error} onRetry={() => void me.refetch()} retrying={me.isFetching} />
  if (!me.data) return <Navigate to="/login" replace />
  return <AppShell me={me.data} />
}

/** Session could not be loaded (API down): keep a recognisable frame and a clear way forward (UI-12). */
function SessionError({ error, onRetry, retrying }: { error: unknown; onRetry: () => void; retrying: boolean }) {
  usePageTitle('Unavailable')
  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 py-3 font-semibold">Construction Ops</div>
      </header>
      <main className="mx-auto max-w-xl px-4 py-10">
        <div role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-5">
          <h1 className="text-xl font-semibold">We can't load your workspace</h1>
          <p className="mt-2 text-sm">{errorMessage(error)}</p>
          <p className="mt-1 text-sm text-slate-700">Nothing you have saved is lost.</p>
          {isRetryable(error) && (
            <Button className="mt-4" onClick={onRetry} disabled={retrying}>
              {retrying ? 'Trying again…' : 'Try again'}
            </Button>
          )}
        </div>
      </main>
    </div>
  )
}

/** Shown inside the shell when the role lacks the page's permission (UI-15). */
export function AccessRestricted() {
  const { data: me } = useMe()
  const role = me?.active_organization?.role
  usePageTitle('Access restricted')
  return (
    <section className="max-w-xl space-y-3">
      <h1 className="text-2xl font-semibold">Access restricted</h1>
      <p role="alert" className="rounded border border-slate-200 bg-white p-4">
        You do not have access to this page.
      </p>
      <p className="text-sm text-slate-700">
        {role ? `Your role (${ROLE_LABELS[role]}) does not include this area. ` : ''}
        If you need it for your work, ask an owner or administrator of your organization.
      </p>
      <Link to="/" className="inline-block text-blue-800 underline">Go to Overview</Link>
    </section>
  )
}

/** Unknown URL inside the app (UI-14): say so instead of silently redirecting. */
export function NotFoundPage() {
  usePageTitle('Page not found')
  return (
    <section className="max-w-xl space-y-3">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="text-slate-700">There is no page at this address. The link may be mistyped or out of date.</p>
      <Link to="/" className="inline-block text-blue-800 underline">Go to Overview</Link>
    </section>
  )
}

function RequirePermission({ permission, title, children }: { permission: string | string[]; title: string; children: ReactNode }) {
  // UX only: the server enforces the same permission on every request.
  const allowed = usePermission(permission)
  if (!allowed) return <AccessRestricted />
  return (
    <>
      <RouteTitle title={title} />
      {children}
    </>
  )
}

/** Default tab title while a page loads; PageHeader refines it (its effect runs after this sibling's). */
function RouteTitle({ title }: { title: string }) {
  usePageTitle(title)
  return null
}

const GUARDED_ROUTES: [string, string | string[], ComponentType, string][] = [
  ['projects', 'projects:read', ProjectsPage, 'Projects'],
  ['projects/:id', 'projects:read', ProjectDetailPage, 'Project'],
  ['vendors', 'vendors:read', VendorsPage, 'Vendors'],
  ['vendors/:id', 'vendors:read', VendorDetailPage, 'Vendor'],
  ['materials', 'materials:read', MaterialsPage, 'Materials'],
  ['materials/:id', 'materials:read', MaterialDetailPage, 'Material'],
  ['cost-codes', 'cost_codes:read', CostCodesPage, 'Cost codes'],
  ['cost-codes/:id', 'cost_codes:read', CostCodeDetailPage, 'Cost code'],
  ['documents', ['documents:read', 'documents:upload'], DocumentsPage, 'Documents'],
  ['documents/:id', ['documents:read', 'documents:upload'], DocumentDetailPage, 'Document'],
  ['purchase-orders', 'purchase_orders:read', PurchaseOrdersPage, 'Purchase orders'],
  ['purchase-orders/new', 'purchase_orders:manage', NewPurchaseOrderPage, 'New purchase order'],
  ['purchase-orders/:id', 'purchase_orders:read', PurchaseOrderDetailPage, 'Purchase order'],
  ['receiving/new', 'receiving:create', ReceivePage, 'Record a delivery'],
  ['deliveries', 'receiving:read', DeliveriesPage, 'Deliveries'],
  ['deliveries/:id', 'receiving:read', DeliveryDetailPage, 'Delivery'],
  ['invoices', 'invoices:read', InvoicesPage, 'Invoices'],
  ['invoices/new', 'invoices:manage', NewInvoicePage, 'New invoice'],
  ['invoices/:id', 'invoices:read', InvoiceDetailPage, 'Invoice'],
  ['exceptions', 'exceptions:read', ExceptionsPage, 'Exceptions'],
  ['requisitions', 'requisitions:read', RequisitionsPage, 'Requisitions'],
  ['requisitions/new', 'requisitions:create', NewRequisitionPage, 'Request materials'],
  ['requisitions/:id', 'requisitions:read', RequisitionDetailPage, 'Requisition'],
  ['approvals', 'approvals:read', ApprovalsPage, 'Approvals'],
  ['accounting', 'accounting:read', AccountingPage, 'Accounting'],
  ['reports', 'reports:read', ReportsPage, 'Reports'],
  ['audit-log', 'audit:read', AuditLogPage, 'Audit log'],
  ['settings/approval-policies', 'approvals:read', ApprovalPoliciesPage, 'Approval policies'],
  ['settings/members', 'members:read', MembersPage, 'Members'],
  ['settings/organization', 'org:read', OrganizationSettingsPage, 'Organization settings'],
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
        {GUARDED_ROUTES.map(([path, permission, Page, title]) => (
          <Route
            key={path}
            path={path}
            element={
              <RequirePermission permission={permission} title={title}>
                <Page />
              </RequirePermission>
            }
          />
        ))}
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: shouldRetryQuery } } }),
  )
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <ConfirmProvider>
          <BrowserRouter>
            <AppRoutes />
          </BrowserRouter>
        </ConfirmProvider>
      </ToastProvider>
    </QueryClientProvider>
  )
}
