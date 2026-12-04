import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, KeyRound, Link as LinkIcon, LockKeyhole, Mail, ShieldCheck, UserPlus, UserRoundCheck, UserRoundX, Users } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button, ErrorState, Loading, PageHeader, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import { ROLE_LABELS, type Member, type Page, type Role } from '../../lib/api/types'
import { useMe, usePermission } from '../../lib/auth/session'
import { formatDateTime } from '../../lib/formatting/format'
import { Avatar } from '../audit/auditPresentation'

interface IssuedLink {
  membership_id: string
  link: string
  expires_at: string
  note: string
}

const ROLES = Object.keys(ROLE_LABELS) as Role[]
/** Roles that carry approval authority: only an owner may grant or change them (TRIAGE decision 1). */
const APPROVAL_ROLES: Role[] = ['owner', 'finance_controller', 'procurement_manager', 'project_manager']

/** Plain-language summary of each role (the server's permission policy is the source of truth). */
const ROLE_DESCRIPTIONS: Record<Role, string> = {
  owner: 'Full control of the organization, including approval authority and member roles.',
  admin: 'Manages members, settings and master data. Approval authority is not implied.',
  finance_controller: 'Reviews and approves invoices within authority; manages accounting mappings and exports.',
  ap_specialist: 'Reviews extracted invoices, resolves matching exceptions and prepares bills for export.',
  procurement_manager: 'Runs requisitions, quotations and purchase orders with suppliers.',
  project_manager: 'Works on assigned projects; approves purchases and invoices within configured authority.',
  site_supervisor: 'Requests materials and records deliveries on assigned projects. No prices.',
  auditor: 'Read-only access to permitted records, approvals and audit history.',
}

const ROLE_PILL: Record<Role, string> = {
  owner: 'bg-accent-50 text-accent-700 ring-accent-600/25 dark:bg-accent-700/20 dark:text-accent-300 dark:ring-accent-400/30',
  admin: 'bg-violet-50 text-violet-800 ring-violet-600/20',
  finance_controller: 'bg-brand-50 text-brand-700 ring-brand-600/20 dark:bg-brand-950 dark:text-brand-300 dark:ring-brand-400/30',
  ap_specialist: 'bg-blue-50 text-blue-800 ring-blue-600/20',
  procurement_manager: 'bg-teal-50 text-teal-800 ring-teal-600/20',
  project_manager: 'bg-green-50 text-green-800 ring-green-600/20',
  site_supervisor: 'bg-amber-50 text-amber-800 ring-amber-600/25',
  auditor: 'bg-slate-100 text-slate-700 ring-slate-500/20',
}

const STATUS_STYLE: Record<Member['status'], { pill: string; dot: string }> = {
  active: { pill: 'bg-green-50 text-green-800 ring-green-600/20', dot: 'bg-green-500' },
  invited: { pill: 'bg-amber-50 text-amber-800 ring-amber-600/25', dot: 'bg-amber-500' },
  disabled: { pill: 'bg-slate-100 text-slate-600 ring-slate-500/20', dot: 'bg-slate-400' },
}

function RolePill({ role }: { role: Role }) {
  return <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${ROLE_PILL[role]}`}>{ROLE_LABELS[role]}</span>
}

/** Status as text + colour; the raw status word stays in the text (CSS capitalises it). */
function MemberStatus({ status }: { status: Member['status'] }) {
  const s = STATUS_STYLE[status]
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap capitalize ring-1 ring-inset ${s.pill}`}>
      <span aria-hidden="true" className={`size-1.5 rounded-full ${s.dot}`} />
      {status}
    </span>
  )
}

/** One-time link display: shown once, never stored by the browser. */
function LinkNotice({ issued, label, onClose }: { issued: IssuedLink; label: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  return (
    <div role="status" data-testid="issued-link" className="relative overflow-hidden rounded-xl border border-brand-200 bg-surface shadow-raised animate-slide-up dark:border-brand-800">
      <span aria-hidden="true" className="absolute inset-y-0 left-0 w-1 bg-gradient-to-b from-brand-500 to-accent-500" />
      <div className="flex flex-col gap-4 p-4 pl-5 sm:flex-row sm:p-5 sm:pl-6">
        <span aria-hidden="true" className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-ink-900 text-accent-400 shadow-sm">
          <KeyRound className="size-5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-slate-900">{label}</p>
          <p className="mt-1 text-sm text-slate-600">
            {issued.note} Expires {formatDateTime(issued.expires_at)}.
          </p>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-stretch">
            <span className="relative min-w-0 flex-1">
              <LockKeyhole className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
              <input
                readOnly
                aria-label="One-time link"
                className="block min-h-11 w-full rounded-lg border border-slate-300 bg-slate-50 py-2 pr-3 pl-9 font-mono text-xs text-slate-800 md:min-h-10"
                value={issued.link}
                onFocus={(e) => e.target.select()}
              />
            </span>
            <div className="flex gap-2">
              <Button
                variant={copied ? 'secondary' : 'primary'}
                icon={copied ? Check : Copy}
                className="flex-1 sm:flex-none"
                onClick={() => void navigator.clipboard?.writeText(issued.link).then(() => setCopied(true))}
              >
                {copied ? 'Copied' : 'Copy link'}
              </Button>
              <Button variant="secondary" className="flex-1 sm:flex-none" onClick={onClose}>
                Done
              </Button>
            </div>
          </div>
          <p className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
            <ShieldCheck className="size-3.5 shrink-0" aria-hidden="true" />
            Share it privately with this person only. It is shown once and works once.
          </p>
        </div>
      </div>
    </div>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block min-w-0">
      <span className="block text-sm font-medium text-slate-700">{label}</span>
      {children}
    </label>
  )
}

const INPUT =
  'mt-1.5 block min-h-11 w-full rounded-lg border border-slate-300 bg-surface px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-400 hover:border-slate-400 focus:border-brand-500 focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-0 md:min-h-10'

export function MembersPage() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const { data: me } = useMe()
  const canManage = usePermission('members:manage')
  const isOwner = me?.active_organization?.role === 'owner'
  const [issued, setIssued] = useState<{ link: IssuedLink; label: string } | null>(null)
  const [inviteRole, setInviteRole] = useState<Role>('ap_specialist')
  const query = useQuery({
    queryKey: ['members'],
    queryFn: () => api.get<Page<Member>>('/organizations/current/members?limit=200'),
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['members'] })
  const invite = useMutation({
    mutationFn: (body: { email: string; full_name: string; role: Role }) => api.post<IssuedLink>('/organizations/current/members', body),
    onSuccess: (link, body) => {
      setIssued({ link, label: `Invitation for ${body.email}` })
      void refresh()
    },
  })
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown>; message: string }) => api.patch<Member>(`/organizations/current/members/${id}`, body),
    onSuccess: (_m, v) => {
      toast(v.message)
      return refresh()
    },
  })
  const linkFor = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: 'invite-link' | 'password-reset'; name: string }) =>
      api.post<IssuedLink>(`/organizations/current/members/${id}/${kind}`),
    onSuccess: (link, v) => setIssued({ link, label: v.kind === 'invite-link' ? `New invitation link for ${v.name}` : `Password reset link for ${v.name}` }),
  })

  function onInvite(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    invite.mutate({ email: String(f.get('email')).trim(), full_name: String(f.get('full_name')).trim(), role: f.get('role') as Role })
    e.currentTarget.reset()
    setInviteRole('ap_specialist')
  }

  const roleOptions = ROLES.filter((r) => isOwner || !APPROVAL_ROLES.includes(r))
  const items = query.data?.items ?? []
  const counts = { active: 0, invited: 0, disabled: 0 }
  for (const m of items) counts[m.status] += 1

  const membersTable = query.data && (
    <section aria-label="Team members" className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 sm:px-5">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-brand-50 text-brand-700 dark:bg-brand-950 dark:text-brand-300">
            <Users className="size-4" aria-hidden="true" />
          </span>
          <h2 className="text-base font-semibold text-slate-900">Team</h2>
        </div>
        <ul aria-label="Member counts" className="flex flex-wrap gap-1.5 text-xs">
          {(['active', 'invited', 'disabled'] as const).map((s) => (
            <li key={s} className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 font-medium text-slate-700">
              <span aria-hidden="true" className={`size-1.5 rounded-full ${STATUS_STYLE[s].dot}`} />
              <span className="tabular-nums">{counts[s]}</span> <span className="capitalize">{s}</span>
            </li>
          ))}
        </ul>
      </div>
      <TableScroll label="Members table">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50/70">
            <tr>
              {['Member', 'Role', 'Status', ...(canManage ? ['Actions'] : [])].map((h) => (
                <th key={h} scope="col" className={`px-4 py-2.5 sm:px-5 ${h === 'Actions' ? 'text-right' : ''}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {items.map((m) => {
              const self = m.user_id === me?.user.id
              const locked = self || (APPROVAL_ROLES.includes(m.role) && !isOwner)
              return (
                <tr key={m.membership_id} data-testid={`member-${m.email}`} className={m.status === 'disabled' ? 'opacity-75' : undefined}>
                  <td className="px-4 py-3 sm:px-5">
                    <div className="flex min-w-[13rem] items-center gap-3">
                      <Avatar name={m.full_name} size="lg" />
                      <div className="min-w-0">
                        <p className="flex flex-wrap items-center gap-1.5 font-medium text-slate-900">
                          {m.full_name}
                          {self && <span className="rounded-full bg-brand-50 px-1.5 py-px text-[11px] font-semibold text-brand-700 dark:bg-brand-950 dark:text-brand-300">You</span>}
                        </p>
                        <p className="flex items-center gap-1 truncate text-xs text-slate-500">
                          <Mail className="size-3 shrink-0" aria-hidden="true" />
                          {m.email}
                        </p>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3 sm:px-5">
                    {canManage && !locked ? (
                      <select
                        aria-label={`Role for ${m.full_name}`}
                        className="min-h-11 rounded-lg border border-slate-300 bg-surface py-1.5 pr-8 pl-2.5 text-sm text-slate-800 shadow-sm hover:border-slate-400 md:min-h-9"
                        value={m.role}
                        disabled={update.isPending}
                        onChange={async (e) => {
                          // The select is controlled by the saved role, so it only changes after the server confirms.
                          const role = e.target.value as Role
                          const ok = await confirm({
                            title: `Change ${m.full_name}'s role to ${ROLE_LABELS[role]}?`,
                            body: `From ${ROLE_LABELS[m.role]} to ${ROLE_LABELS[role]}. Their open sessions end and the change is audited.`,
                            confirmLabel: `Make ${ROLE_LABELS[role]}`,
                          })
                          if (ok) update.mutate({ id: m.membership_id, body: { role }, message: `${m.full_name} is now ${ROLE_LABELS[role]}.` })
                        }}
                      >
                        {roleOptions.concat(roleOptions.includes(m.role) ? [] : [m.role]).map((r) => (
                          <option key={r} value={r}>
                            {ROLE_LABELS[r]}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <RolePill role={m.role} />
                    )}
                  </td>
                  <td className="px-4 py-3 sm:px-5">
                    <MemberStatus status={m.status} />
                  </td>
                  {canManage && (
                    <td className="px-4 py-3 text-right sm:px-5">
                      {locked ? (
                        <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-slate-500">
                          <LockKeyhole className="size-3.5" aria-hidden="true" />
                          {self ? 'Ask another administrator' : 'Owner only'}
                        </span>
                      ) : (
                        <span className="inline-flex justify-end gap-1.5 whitespace-nowrap">
                          {m.status === 'active' && isOwner && (
                            <Button
                              variant="ghost"
                              size="sm"
                              icon={KeyRound}
                              disabled={linkFor.isPending}
                              onClick={() => linkFor.mutate({ id: m.membership_id, kind: 'password-reset', name: m.full_name })}
                            >
                              Password reset link
                            </Button>
                          )}
                          {m.status === 'invited' && (
                            <Button
                              variant="ghost"
                              size="sm"
                              icon={LinkIcon}
                              disabled={linkFor.isPending}
                              onClick={() => linkFor.mutate({ id: m.membership_id, kind: 'invite-link', name: m.full_name })}
                            >
                              New invitation link
                            </Button>
                          )}
                          {m.status === 'active' && (
                            <Button
                              variant="secondary"
                              size="sm"
                              icon={UserRoundX}
                              className="text-red-700 hover:border-red-300 hover:bg-red-50"
                              disabled={update.isPending}
                              onClick={async () => {
                                if (
                                  await confirm({
                                    title: `Disable ${m.full_name}?`,
                                    body: 'They are signed out at once and cannot sign in to this organization until re-enabled.',
                                    confirmLabel: `Disable ${m.full_name}`,
                                    destructive: true,
                                  })
                                )
                                  update.mutate({ id: m.membership_id, body: { status: 'disabled' }, message: `${m.full_name} disabled.` })
                              }}
                            >
                              Disable
                            </Button>
                          )}
                          {m.status === 'disabled' && (
                            <Button
                              variant="secondary"
                              size="sm"
                              icon={UserRoundCheck}
                              disabled={update.isPending}
                              onClick={() => update.mutate({ id: m.membership_id, body: { status: 'active' }, message: `${m.full_name} re-enabled.` })}
                            >
                              Re-enable
                            </Button>
                          )}
                        </span>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </TableScroll>
    </section>
  )

  const inviteCard = canManage && (
    <section aria-label="Invite a person" className="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-card 2xl:order-2 2xl:sticky 2xl:top-20">
      <div className="relative overflow-hidden bg-ink-900 px-5 py-4 text-white">
        <span aria-hidden="true" className="absolute -top-8 -right-8 size-28 rounded-full bg-accent-500/20 blur-2xl" />
        <div className="relative flex items-center gap-3">
          <span className="flex size-9 items-center justify-center rounded-lg bg-white/10 text-accent-400 ring-1 ring-white/15">
            <UserPlus className="size-4.5" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-base font-semibold">Invite a person</h2>
            <p className="text-xs text-white/70">They get a one-time link to set a password.</p>
          </div>
        </div>
      </div>
      <form className="grid gap-4 p-5 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_14rem] 2xl:grid-cols-1" onSubmit={onInvite}>
        <Field label="Email">
          <input name="email" aria-label="New member email" type="email" required autoComplete="off" placeholder="name@company.com" className={INPUT} />
        </Field>
        <Field label="Full name">
          <input name="full_name" aria-label="New member full name" required minLength={2} autoComplete="off" placeholder="First and last name" className={INPUT} />
        </Field>
        <Field label="Role">
          <select name="role" aria-label="New member role" value={inviteRole} onChange={(e) => setInviteRole(e.target.value as Role)} className={INPUT}>
            {roleOptions.map((r) => (
              <option key={r} value={r}>
                {ROLE_LABELS[r]}
              </option>
            ))}
          </select>
        </Field>
        <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 sm:col-span-full xl:col-span-2 2xl:col-span-1" aria-live="polite">
          <RolePill role={inviteRole} />
          <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{ROLE_DESCRIPTIONS[inviteRole]}</p>
        </div>
        {!isOwner && (
          <p className="flex items-start gap-1.5 text-xs text-slate-500 sm:col-span-full">
            <LockKeyhole className="mt-px size-3.5 shrink-0" aria-hidden="true" />
            Roles with approval authority can only be granted by an owner.
          </p>
        )}
        <Button type="submit" icon={Mail} loading={invite.isPending} className="w-full self-end sm:col-span-full xl:col-span-1 xl:self-center 2xl:col-span-1">
          Create invitation
        </Button>
        {invite.isError && <div className="sm:col-span-full"><ErrorState error={invite.error} /></div>}
      </form>
    </section>
  )

  return (
    <section className="space-y-5">
      <PageHeader
        title="Members"
        icon={Users}
        eyebrow="Settings"
        subtitle="People in this organization and their roles. Changes are audited."
      />
      {issued && <LinkNotice issued={issued.link} label={issued.label} onClose={() => setIssued(null)} />}
      {(update.isError || linkFor.isError) && <ErrorState error={update.error ?? linkFor.error} />}
      <div className={canManage ? 'grid items-start gap-5 2xl:grid-cols-[minmax(0,1fr)_22rem]' : ''}>
        {inviteCard}
        <div className="min-w-0 space-y-5">
          {query.isPending && <Loading label="Loading members…" />}
          {query.isError && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
          {membersTable}
        </div>
      </div>
    </section>
  )
}
