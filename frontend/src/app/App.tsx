import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ComponentType, type ReactNode, useState } from 'react'
import { ArrowLeft, CloudOff, House, Loader2, LockKeyhole, RotateCcw, Search, ShieldAlert } from 'lucide-react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'

import { ConfirmProvider } from '../components/ConfirmDialog'
import { ToastProvider } from '../components/Toast'
import { Button, ButtonLink } from '../components/ui'
import { BlueprintGrid, LogoMark, SiteSkyline } from '../components/illustrations'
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
  if (me.isPending) return <WorkspaceLoading />
  if (me.isError) return <SessionError error={me.error} onRetry={() => void me.refetch()} retrying={me.isFetching} />
  if (!me.data) return <Navigate to="/login" replace />
  return <AppShell me={me.data} />
}

/** First paint while the session loads: the brand mark on a calm canvas, no layout jump. */
function WorkspaceLoading() {
  return (
    <div role="status" className="flex min-h-screen flex-col items-center justify-center gap-4 bg-canvas px-4 animate-fade-in">
      <span className="relative flex size-14 items-center justify-center">
        <span aria-hidden="true" className="absolute inset-0 animate-ping rounded-2xl bg-brand-500/15 [animation-duration:1.8s]" />
        <LogoMark className="relative size-14 drop-shadow-md" />
      </span>
      <p className="flex items-center gap-2 text-sm font-medium text-slate-600">
        <Loader2 className="size-4 animate-spin text-brand-600 dark:text-brand-300" aria-hidden="true" />
        Loading…
      </p>
    </div>
  )
}

/** Session could not be loaded (API down): keep a recognisable frame and a clear way forward (UI-12). */
function SessionError({ error, onRetry, retrying }: { error: unknown; onRetry: () => void; retrying: boolean }) {
  usePageTitle('Unavailable')
  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="relative overflow-hidden bg-ink-900">
        <BlueprintGrid tone="onDark" />
        <div className="relative mx-auto flex max-w-7xl items-center gap-3 px-4 py-3">
          <LogoMark className="size-8" />
          <span className="font-semibold text-white">Construction Ops</span>
        </div>
      </header>
      <main className="mx-auto flex w-full max-w-xl flex-1 items-center px-4 py-10">
        <div role="alert" className="w-full overflow-hidden rounded-2xl border border-slate-200 bg-surface shadow-raised animate-slide-up">
          <span aria-hidden="true" className="block h-1 bg-amber-500" />
          <div className="flex gap-4 p-6">
            <span aria-hidden="true" className="flex size-11 shrink-0 items-center justify-center rounded-full bg-amber-100 text-amber-700 ring-8 ring-amber-50">
              <CloudOff className="size-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h1 className="text-xl font-semibold tracking-tight text-slate-900">We can't load your workspace</h1>
              <p className="mt-2 text-sm text-slate-700">{errorMessage(error)}</p>
              <p className="mt-1 text-sm text-slate-600">Nothing you have saved is lost.</p>
              {isRetryable(error) && (
                <Button className="mt-4" icon={RotateCcw} onClick={onRetry} disabled={retrying}>
                  {retrying ? 'Trying again…' : 'Try again'}
                </Button>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  )
}

/** Branded frame for full-page states inside the shell (access restricted, not found). */
function StatePanel({ badge, eyebrow, children }: { badge: ReactNode; eyebrow: string; children: ReactNode }) {
  return (
    <section className="mx-auto w-full max-w-2xl py-2 sm:py-6 animate-fade-in">
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-surface shadow-raised">
        <div className="relative h-40 overflow-hidden bg-ink-900 sm:h-48">
          <BlueprintGrid tone="onDark" />
          <SiteSkyline className="absolute right-0 -bottom-2 left-0 mx-auto h-full w-full max-w-lg opacity-90" />
          <div className="absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-ink-900 to-transparent" aria-hidden="true" />
          <div className="absolute top-4 left-4 sm:top-5 sm:left-6">{badge}</div>
        </div>
        <div className="px-5 py-7 sm:px-10 sm:py-9">
          <p className="text-xs font-semibold tracking-wider text-accent-700 uppercase dark:text-accent-400">{eyebrow}</p>
          {children}
        </div>
      </div>
    </section>
  )
}

function StateActions() {
  return (
    <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:items-center">
      <ButtonLink to="/" icon={House}>
        Go to Overview
      </ButtonLink>
      <Button variant="secondary" icon={ArrowLeft} onClick={() => window.history.back()}>
        Go back
      </Button>
    </div>
  )
}

/** Shown inside the shell when the role lacks the page's permission (UI-15). */
export function AccessRestricted() {
  const { data: me } = useMe()
  const role = me?.active_organization?.role
  usePageTitle('Access restricted')
  return (
    <StatePanel
      eyebrow="Permission required"
      badge={
        <span className="flex size-12 items-center justify-center rounded-xl bg-accent-500 text-white shadow-raised ring-4 ring-white/10">
          <LockKeyhole className="size-6" aria-hidden="true" />
        </span>
      }
    >
      <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-900 sm:text-[1.75rem]">Access restricted</h1>
      <p role="alert" className="mt-3 flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-sm font-medium text-amber-900">
        <ShieldAlert className="size-4 shrink-0 text-amber-700" aria-hidden="true" />
        You do not have access to this page.
      </p>
      <p className="mt-3 text-sm leading-relaxed text-slate-600">
        {role ? `Your role (${ROLE_LABELS[role]}) does not include this area. ` : ''}
        If you need it for your work, ask an owner or administrator of your organization.
      </p>
      <StateActions />
    </StatePanel>
  )
}

/** Unknown URL inside the app (UI-14): say so instead of silently redirecting. */
export function NotFoundPage() {
  usePageTitle('Page not found')
  return (
    <StatePanel
      eyebrow="Error 404"
      badge={
        <span className="rounded-xl bg-white/10 px-3 py-1.5 font-mono text-2xl font-semibold tracking-tight text-white ring-1 ring-white/15 backdrop-blur-sm" aria-hidden="true">
          4<span className="text-accent-400">0</span>4
        </span>
      }
    >
      <h1 className="mt-1.5 text-2xl font-semibold tracking-tight text-slate-900 sm:text-[1.75rem]">Page not found</h1>
      <p className="mt-3 text-sm leading-relaxed text-slate-600">There is no page at this address. The link may be mistyped or out of date.</p>
      <p className="mt-2 hidden items-center gap-1.5 text-sm text-slate-500 sm:flex">
        <Search className="size-4 shrink-0" aria-hidden="true" />
        Tip: press <kbd className="rounded border whitespace-nowrap border-slate-300 bg-slate-50 px-1.5 py-0.5 font-sans text-xs font-medium text-slate-700">Ctrl K</kbd> to search pages and records.
      </p>
      <StateActions />
    </StatePanel>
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
