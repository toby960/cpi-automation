// Mirrors backend response schemas (app/modules/*/router.py).

export type Role =
  | 'owner'
  | 'admin'
  | 'finance_controller'
  | 'ap_specialist'
  | 'procurement_manager'
  | 'project_manager'
  | 'site_supervisor'
  | 'auditor'

export type Permission = string

export interface Membership {
  organization_id: string
  organization_name: string
  role: Role
  is_demo: boolean
}

export interface ActiveOrganization extends Membership {
  permissions: Permission[]
}

export interface Me {
  user: { id: string; email: string; full_name: string }
  active_organization: ActiveOrganization | null
  memberships: Membership[]
  csrf_token?: string | null
}

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Member {
  membership_id: string
  user_id: string
  email: string
  full_name: string
  role: Role
  status: 'active' | 'invited' | 'disabled'
}

export const ROLE_LABELS: Record<Role, string> = {
  owner: 'Owner',
  admin: 'Administrator',
  finance_controller: 'Finance Controller',
  ap_specialist: 'AP Specialist',
  procurement_manager: 'Procurement Manager',
  project_manager: 'Project Manager',
  site_supervisor: 'Site Supervisor',
  auditor: 'Auditor (read-only)',
}

interface Versioned {
  id: string
  version: number
  created_at: string
  updated_at: string
}

export type ProjectStatus = 'draft' | 'active' | 'on_hold' | 'completed' | 'archived'
export type VendorStatus = 'pending' | 'active' | 'suspended' | 'archived'

export interface Project extends Versioned {
  project_code: string
  name: string
  description: string | null
  customer_name: string | null
  site_address_line1: string | null
  site_address_line2: string | null
  site_city: string | null
  site_state: string | null
  site_postal_code: string | null
  site_country: string
  project_manager: { id: string; full_name: string } | null
  status: ProjectStatus
  start_date: string | null
  end_date: string | null
}

export interface Vendor extends Versioned {
  vendor_code: string
  legal_name: string
  display_name: string
  status: VendorStatus
  contact_name: string | null
  contact_email: string | null
  contact_phone: string | null
  remit_to_address: string | null
  payment_terms: string | null
  default_currency: string
  approved_vendor: boolean
  external_accounting_id: string | null
}

export interface Material extends Versioned {
  sku_or_code: string
  name: string
  description: string | null
  category: string | null
  default_unit: string
  active: boolean
}

export interface CostCode extends Versioned {
  code: string
  name: string
  description: string | null
  category: string | null
  active: boolean
}

export interface BudgetLine {
  id: string
  cost_code_id: string
  cost_code: string
  cost_code_name: string
  budget_amount: string
  currency: string
  effective_date: string
  version: number
  reason: string | null
  created_at: string
}

export interface ProjectBudget {
  project_id: string
  currency: string | null
  total_budget: string
  lines: BudgetLine[]
}

export interface ProjectMember {
  user_id: string
  full_name: string
  email: string
  assigned_at: string
}

export interface Rate {
  numerator: number
  denominator: number
  percent: string | null
  sufficient_data: boolean
}

export interface DurationStat {
  count: number
  median_hours: string | null
  average_hours: string | null
  sufficient_data: boolean
}

export interface AgingBuckets {
  current: string
  days_1_30: string
  days_31_60: string
  days_61_90: string
  days_over_90: string
  no_due_date: string
}

export interface Dashboard {
  is_demo: boolean
  active_projects: number | null
  total_projects: number | null
  active_vendors: number | null
  approved_vendors: number | null
  active_materials: number | null
  active_cost_codes: number | null
  invoices: Record<'received_this_month' | 'awaiting_review' | 'in_exception' | 'awaiting_approval' | 'ready_to_export' | 'exported_this_month', number> | null
  exceptions_by_severity: Record<string, number> | null
  purchasing: Record<'open_purchase_orders' | 'partially_received' | 'overdue_deliveries' | 'awaiting_po_approval', number> | null
  ap_aging: AgingBuckets | null
  ap_in_process: string | null
  project_spend: { project_id: string; project_code: string; project_name: string; budget: string; exposure: string; percent_used: string | null; over_budget_lines: number }[] | null
  recent_activity: { action: string; entity_type: string; entity_id: string | null; actor_type: string; actor_name: string | null; created_at: string }[] | null
  automation: { window_days: number; invoices_received: number; exception_rate: Rate; touchless_rate: Rate; extractions_by_provider: Record<string, number>; ai_calls: number } | null
}

export interface AgingRow {
  vendor_id: string | null
  vendor_name: string
  buckets: AgingBuckets
  approved_total: string
  in_process_total: string
  invoice_count: number
}

export interface AgingReport {
  as_of: string
  include_exported: boolean
  rows: AgingRow[]
  totals: AgingRow
  note: string
}

export interface SpendTotals {
  budget: string
  committed: string
  invoiced_approved: string
  invoiced_pending: string
  exposure: string
  percent_used: string | null
}

export interface SpendReport {
  projects: (SpendTotals & { project_id: string; project_code: string; project_name: string; over_budget_lines: number })[]
  lines: (SpendTotals & { project_id: string; project_code: string; cost_code_id: string | null; cost_code: string; cost_code_name: string; remaining: string; over_budget: boolean })[]
  definitions: Record<string, string>
}

export interface FulfillmentRow {
  purchase_order_id: string
  po_number: string
  status: string
  vendor_name: string
  project_code: string
  expected_delivery_date: string | null
  ordered_amount: string
  received_value: string
  invoiced_amount: string
  invoiced_pending_amount?: string | null
  // Null when the PO mixes units of measure (REP-02): quantities cannot be added up.
  quantity_open: string | null
  quantity_accepted: string | null
  quantity_remaining: string | null
  unit_of_measure?: string | null
  mixed_units?: boolean
  percent_received: string | null
  overdue: boolean
  deliveries: number
}

export interface VendorPerformanceRow {
  vendor_id: string
  vendor_code: string
  vendor_name: string
  purchase_orders: number
  deliveries: number
  on_time: Rate
  damage_reject_percent: string | null
  invoices: number
  invoice_variance: Rate
  sufficient_data: boolean
}

export interface PerformanceReport {
  window_days: number
  since: string
  invoices_received: number
  exception_rate: Rate
  touchless_rate: Rate
  receipt_to_approval: DurationStat
  approval_to_export: DurationStat
  approval_decision_time: DurationStat
  requisition_to_po: DurationStat
  approvals_pending_by_age: Record<string, number>
  approvals_overdue: number
  exceptions_by_type: { exception_type: string; raised: number; open: number; median_hours_to_resolve: string | null }[]
  throughput: { week: string; invoices_received: number; invoices_approved: number; invoices_exported: number; documents_uploaded: number }[]
  documents_by_status: Record<string, number>
  extractions_by_provider: Record<string, number>
  ai_calls: number
  ai_prompt_tokens: number
  ai_completion_tokens: number
  extraction_review_rate: Rate
  ai_by_feature: AiFeatureUsage[]
  note: string
}

export interface AiFeatureUsage {
  feature: string
  label: string
  suggestions: number
  by_source: { rules: number; alias: number; ai: number }
  accepted: number
  rejected: number
  expired: number
  paid_calls: number
  prompt_tokens: number
  completion_tokens: number
  acceptance_percent: string | null
}

export type DocumentType =
  | 'invoice'
  | 'purchase_order'
  | 'quotation'
  | 'delivery_ticket'
  | 'receipt'
  | 'credit_note'
  | 'other'

export type ProcessingStatus =
  | 'uploaded'
  | 'queued'
  | 'processing'
  | 'extracted'
  | 'needs_review'
  | 'completed'
  | 'failed'

export interface DocumentSummary {
  id: string
  document_type: DocumentType
  original_filename: string
  content_type: string
  file_size: number
  checksum_sha256: string
  source_channel: string
  processing_status: ProcessingStatus
  last_error_safe: string | null
  uploaded_by_user_id: string | null
  created_at: string
  updated_at: string
}

export interface Extraction {
  id: string
  extraction_version: number
  based_on_extraction_id: string | null
  provider: string
  model: string | null
  schema_version: string
  extracted_json: Record<string, unknown> | null
  confidence_json: Record<string, number>
  validation_errors_json: { field: string; message: string }[]
  warnings_json: string[]
  review_reasons_json: string[]
  review_status: 'pending_review' | 'accepted' | 'rejected' | 'superseded'
  reviewed_by_user_id: string | null
  reviewed_at: string | null
  created_at: string
}

export interface DocumentDetail extends DocumentSummary {
  latest_extraction: Extraction | null
  active_job: { id: string; status: string; attempts: number; max_attempts: number; last_error_safe: string | null } | null
  source_text: string | null
  /** INV-04: the record created from this document, if any. */
  related_entity_type?: string | null
  related_entity_id?: string | null
  /** True when an accepted document can be reviewed again (no invoice created from it yet). */
  can_rereview?: boolean
}

export type POStatus =
  | 'draft'
  | 'pending_approval'
  | 'approved'
  | 'sent'
  | 'acknowledged'
  | 'partially_received'
  | 'fully_received'
  | 'closed'
  | 'cancelled'

export interface Ref {
  id: string
  label: string
}

export interface POSummary {
  id: string
  po_number: string
  status: POStatus
  project: Ref
  vendor: Ref
  order_date: string
  expected_delivery_date: string | null
  currency: string
  // Prices/amounts are null for roles without invoices:read (SEC-06).
  total_amount: string | null
  revision: number
  version: number
  created_at: string
}

export interface POLine {
  id: string
  line_number: number
  material_id: string | null
  description: string
  quantity_ordered: string
  quantity_cancelled: string
  unit_of_measure: string
  // Prices/amounts are null for roles without invoices:read (SEC-06).
  unit_price: string | null
  line_total: string | null
  cost_code_id: string | null
  expected_delivery_date: string | null
  notes: string | null
  quantity_delivered: string
  quantity_accepted: string
  quantity_damaged: string
  quantity_rejected: string
  quantity_remaining: string
}

export interface POApproval {
  id: string
  revision: number
  step_index: number | null
  approver_name: string
  approver_role: string
  decision: 'approved' | 'rejected'
  comment: string | null
  policy_version: string
  amount_at_decision: string | null
  created_at: string
}

export interface PODetail extends POSummary {
  delivery_address: string | null
  payment_terms: string | null
  notes: string | null
  subtotal: string | null
  tax_amount: string | null
  shipping_amount: string | null
  sent_revision: number | null
  vendor_reference: string | null
  status_reason: string | null
  submitted_at: string | null
  approved_at: string | null
  sent_at: string | null
  acknowledged_at: string | null
  created_by_user_id: string
  lines: POLine[]
  approvals: POApproval[]
  approval_state: {
    policy: { amount: string; steps: string[][]; policy_version: string } | null
    remaining_steps: string[][]
    can_approve: boolean
    reason: string | null
    approval_request_id: string | null
  }
  versions: { revision: number; change_reason: string; created_at: string; snapshot_json: { total_amount?: string } }[]
  can_receive: boolean
}

export type DeliveryStatus = 'draft' | 'submitted' | 'confirmed' | 'disputed' | 'reversed'

export interface Delivery {
  id: string
  delivery_number: string
  purchase_order_id: string
  po_number: string
  vendor_name: string
  project_id: string
  received_by_name: string
  received_at: string
  status: DeliveryStatus
  status_reason: string | null
  delivery_location: string | null
  carrier_reference: string | null
  notes: string | null
}

export interface DeliveryDetail extends Delivery {
  source_document_id: string | null
  lines: {
    id: string
    po_line_number: number
    description: string
    quantity_delivered: string
    quantity_accepted: string
    quantity_damaged: string
    quantity_rejected: string
    unit_of_measure: string
    condition_notes: string | null
    over_receipt_reason: string | null
  }[]
}

export type InvoiceStatus =
  | 'received'
  | 'extracting'
  | 'needs_review'
  | 'matching'
  | 'exception'
  | 'pending_approval'
  | 'approved'
  | 'ready_for_export'
  | 'exported'
  | 'rejected'
  | 'void'

export interface WorkException {
  id: string
  entity_type: string
  entity_id: string
  entity_label: string | null
  exception_type: string
  severity: 'info' | 'low' | 'medium' | 'high' | 'critical'
  status: 'open' | 'assigned' | 'waiting_external' | 'resolved' | 'dismissed'
  blocking: boolean
  title: string
  description: string
  recommended_action: string | null
  evidence_json: Record<string, unknown>
  project_id: string | null
  vendor_id: string | null
  vendor_name: string | null
  /** Whether a supplier message is appropriate for this exception (server decides). */
  supplier_contact_allowed?: boolean
  amount_at_risk: string | null
  assigned_to_user_id: string | null
  assigned_to_name: string | null
  due_at: string | null
  overdue: boolean
  resolution_code: string | null
  resolution_notes: string | null
  resolved_at: string | null
  created_at: string
  allowed_resolutions: string[]
}

export interface InvoiceSummary {
  id: string
  invoice_number: string
  status: InvoiceStatus
  vendor_id: string | null
  vendor_name: string | null
  purchase_order_id: string | null
  po_number: string | null
  project_label: string | null
  invoice_date: string | null
  due_date: string | null
  currency: string
  total_amount: string
  open_exceptions: number
  version: number
  created_at: string
}

export interface MatchLineResult {
  invoice_line_id: string
  invoice_line_number: number
  po_line_number: number | null
  mapping: string
  quantity_billed: string
  unit_price: string
  po_unit_price: string | null
  ordered: string | null
  accepted: string | null
  previously_billed: string | null
  cumulative_billed: string | null
  quantity_variance: string | null
  price_variance_pct: string | null
  ok: boolean
}

export interface InvoiceDetail extends InvoiceSummary {
  vendor_name_extracted: string | null
  purchase_order_number_extracted: string | null
  source_document_id: string | null
  subtotal: string
  tax_amount: string
  shipping_amount: string
  discount_amount: string
  status_reason: string | null
  non_po_confirmed: boolean
  duplicate_of_invoice_id: string | null
  external_accounting_id: string | null
  lines: {
    id: string
    line_number: number
    description: string
    quantity: string
    unit_of_measure: string | null
    unit_price: string
    line_total: string
    purchase_order_line_id: string | null
    po_line_number: number | null
    material_id?: string | null
  }[]
  match: {
    match_type: string
    status: string
    total_variance: string
    tolerance_policy_version: string
    line_results: MatchLineResult[]
    evaluated_at: string
  } | null
  exceptions: WorkException[]
  po_lines: { id: string; line_number: number; description: string }[]
  approval: { id: string; status: string } | null
}

export interface ApprovalStepView {
  id: string
  step_number: number
  status: 'pending' | 'approved' | 'rejected' | 'skipped' | 'reassigned'
  approver_roles: string[]
  approver_user_id: string | null
  approver_name: string | null
  decided_by_name: string | null
  decided_role: string | null
  decision_comment: string | null
  decided_at: string | null
  due_at: string | null
}

export interface ApprovalView {
  id: string
  status: 'pending' | 'approved' | 'rejected' | 'cancelled' | 'expired'
  current_step: number | null
  policy: { policy_key: string; name?: string; version: number }
  policy_version: number
  amount: string
  due_at: string | null
  created_at: string
  completed_at: string | null
  outcome_reason: string | null
  steps: ApprovalStepView[]
  entity_type: 'purchase_order' | 'invoice'
  entity_id: string
  entity_label: string
  link: string
  can_decide: boolean
  reason: string | null
  remaining_steps: string[][]
}

export interface AppNotification {
  id: string
  kind: string
  title: string
  body: string
  link: string | null
  read_at: string | null
  created_at: string
}

export interface ApprovalPolicyView {
  id: string
  policy_key: string
  name: string
  document_type: 'purchase_order' | 'invoice' | 'requisition'
  priority: number
  conditions: { min_amount?: string; max_amount?: string | null; non_po?: boolean | null; project_ids?: string[]; vendor_approved?: boolean | null }
  steps: { step: number; any_of_roles: string[]; project_scoped?: boolean; count?: number }[]
  due_hours: number
  active: boolean
  version: number
  updated_at: string
}

export type RequisitionStatus =
  | 'draft'
  | 'submitted'
  | 'needs_information'
  | 'pending_approval'
  | 'approved'
  | 'rejected'
  | 'sourcing'
  | 'converted'
  | 'cancelled'

export interface RequisitionSummary {
  id: string
  requisition_number: string
  status: RequisitionStatus
  project: Ref
  requested_by: string | null
  requested_by_user_id: string
  needed_by_date: string | null
  // Null for roles without invoices:read (SEC-06).
  estimated_total: string | null
  version: number
  created_at: string
}

export interface QuoteEvaluation {
  quotation_id: string
  vendor_name: string
  comparable_total: string
  covered_lines: number
  required_lines: number
  estimated_delivery: string | null
  on_time: boolean | null
  eligible: boolean
  issues: string[]
  line_prices: Record<string, string>
  /** Quotes less than the requested quantity (PROC-02): never recommended. */
  quantity_short?: boolean
}

export interface RequisitionDetail extends RequisitionSummary {
  delivery_location: string | null
  justification: string | null
  notes: string | null
  information_request: string | null
  status_reason: string | null
  purchase_order_id: string | null
  selected_quotation_id: string | null
  lines: {
    id: string
    line_number: number
    material_id: string | null
    description: string
    quantity: string
    unit_of_measure: string
    estimated_unit_price: string | null
    cost_code_id: string | null
    specifications: Record<string, string>
    notes: string | null
  }[]
  completeness: { blocking: string[]; suggestions: string[] }
  /** Procurement's questions and what followed, rebuilt from the audit log; open one last. */
  questions: {
    question: string
    asked_by: string | null
    asked_at: string
    changed_fields: string[]
    closed_by: string | null
    closed_at: string | null
    outcome: 'resubmitted' | 'cancelled' | null
  }[]
  approval_request_id: string | null
  rfqs: {
    id: string
    rfq_number: string
    status: string
    subject: string
    message_body: string
    sent_at: string | null
    recipients: { vendor_id: string; vendor_name: string | null; contact_email: string; status: string }[]
  }[]
  quotations: {
    id: string
    vendor_id: string
    vendor_name: string | null
    quote_number: string | null
    valid_until: string | null
    total_amount: string
    delivery_days: number | null
    payment_terms: string | null
    status: string
    source_document_id: string | null
    lines: { id: string; description: string; quantity: string; unit_of_measure: string | null; unit_price: string; requisition_line_item_id: string | null; mapping: string }[]
  }[]
  comparison: { recommended_quotation_id: string | null; reasons: string[]; evaluations: QuoteEvaluation[] } | null
}

// --- Accounting export (Phase 8) ---------------------------------------------------------------

export type SyncStatus = 'pending' | 'sending' | 'unknown' | 'confirmed' | 'failed'

export interface SyncEvent {
  id: string
  invoice_id: string
  invoice_number: string | null
  vendor_name: string | null
  total_amount: string | null
  provider: string
  status: SyncStatus
  attempt_count: number
  external_id: string | null
  reconciled: boolean
  last_error_safe: string | null
  in_progress: boolean
  retryable: boolean
  /** A stuck/failed export can be abandoned by owner/finance (ACC-04). */
  abandonable?: boolean
  created_at: string
  confirmed_at: string | null
}

export interface BillLine {
  line_number: number
  description: string
  quantity: string
  unit_of_measure: string | null
  unit_price: string
  amount: string
  cost_code: string | null
  gl_account: string | null
}

export interface BillPayload {
  idempotency_key: string
  bill_number: string
  vendor_ref: string | null
  vendor_name: string | null
  bill_date: string | null
  due_date: string | null
  currency: string
  project_code: string | null
  purchase_order_number: string | null
  lines: BillLine[]
  tax_amount: string
  shipping_amount: string
  discount_amount: string
  total_amount: string
  memo: string
}

export interface ExportPreview {
  invoice_id: string
  invoice_status: string
  provider: string
  payload: BillPayload
  issues: string[]
  can_prepare: boolean
  can_export: boolean
  can_manual_confirm: boolean
  /** ACC-01: a vendor/GL mapping changed after approval; another user must re-confirm. */
  mapping_changed?: boolean
  can_confirm_mapping?: boolean
  event: SyncEvent | null
}

export interface AccountingStatus {
  connection: {
    provider: string
    status: string
    last_sync_at: string | null
    last_error_safe: string | null
    push_bills: boolean
    manual_confirmation: boolean
    health_ok: boolean
    health_detail: string
    is_mock: boolean
  }
  ready_for_export: number
  approved_not_prepared: number
  events_by_status: Record<SyncStatus, number>
  available_providers: string[]
}

export interface AccountingMappings {
  vendors: { id: string; vendor_code: string; display_name: string; status: string; external_accounting_id: string | null }[]
  cost_codes: { id: string; code: string; name: string; active: boolean; gl_account: string | null }[]
  unmapped_vendors: number
  unmapped_cost_codes: number
}

export interface AuditEntry {
  id: string
  created_at: string
  actor_type: string
  actor_id: string | null
  actor_name: string | null
  action: string
  entity_type: string
  entity_id: string | null
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  reason: string | null
  request_id: string | null
}
