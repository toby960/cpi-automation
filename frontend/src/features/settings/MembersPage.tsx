import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, useState } from 'react'

import { Button, Card, ErrorState, Loading, PageHeader, TableScroll } from '../../components/ui'
import { useConfirm } from '../../components/confirmContext'
import { useToast } from '../../components/toastContext'
import { api } from '../../lib/api/client'
import { ROLE_LABELS, type Member, type Page, type Role } from '../../lib/api/types'
import { useMe, usePermission } from '../../lib/auth/session'
import { formatDateTime } from '../../lib/formatting/format'

interface IssuedLink {
  membership_id: string
  link: string
  expires_at: string
  note: string
}

const ROLES = Object.keys(ROLE_LABELS) as Role[]
/** Roles that carry approval authority: only an owner may grant or change them (TRIAGE decision 1). */
const APPROVAL_ROLES: Role[] = ['owner', 'finance_controller', 'procurement_manager', 'project_manager']

/** One-time link display: shown once, never stored by the browser. */
function LinkNotice({ issued, label, onClose }: { issued: IssuedLink; label: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  return (
    <div role="status" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm" data-testid="issued-link">
      <p className="font-medium">{label}</p>
      <p className="mt-1">{issued.note} Expires {formatDateTime(issued.expires_at)}.</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input readOnly aria-label="One-time link" className="w-full max-w-xl rounded border border-slate-300 bg-white px-2 py-1 font-mono text-xs" value={issued.link} onFocus={(e) => e.target.select()} />
        <Button variant="secondary" onClick={() => void navigator.clipboard?.writeText(issued.link).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy link'}</Button>
        <Button variant="secondary" onClick={onClose}>Done</Button>
      </div>
    </div>
  )
}

export function MembersPage() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const toast = useToast()
  const { data: me } = useMe()
  const canManage = usePermission('members:manage')
  const isOwner = me?.active_organization?.role === 'owner'
  const [issued, setIssued] = useState<{ link: IssuedLink; label: string } | null>(null)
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
  }

  const roleOptions = ROLES.filter((r) => isOwner || !APPROVAL_ROLES.includes(r))
  return (
    <section className="space-y-4">
      <PageHeader title="Members" subtitle="People in this organization and their roles. Changes are audited." />
      {issued && <LinkNotice issued={issued.link} label={issued.label} onClose={() => setIssued(null)} />}
      {canManage && (
        <Card title="Invite a person">
          <form className="flex flex-wrap items-end gap-3" onSubmit={onInvite}>
            <label className="text-sm"><span className="block text-slate-700">Email</span><input name="email" aria-label="New member email" type="email" required className="mt-1 w-64 rounded border border-slate-300 px-2 py-1.5" /></label>
            <label className="text-sm"><span className="block text-slate-700">Full name</span><input name="full_name" aria-label="New member full name" required minLength={2} className="mt-1 w-56 rounded border border-slate-300 px-2 py-1.5" /></label>
            <label className="text-sm"><span className="block text-slate-700">Role</span>
              <select name="role" aria-label="New member role" defaultValue="ap_specialist" className="mt-1 rounded border border-slate-300 px-2 py-1.5">
                {roleOptions.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
              </select>
            </label>
            <Button type="submit" disabled={invite.isPending}>Create invitation</Button>
          </form>
          {invite.isError && <ErrorState error={invite.error} />}
        </Card>
      )}
      {query.isPending && <Loading label="Loading members…" />}
      {query.isError && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
      {(update.isError || linkFor.isError) && <ErrorState error={update.error ?? linkFor.error} />}
      {query.data && (
        <TableScroll label="Members table" className="rounded-lg border border-slate-200 bg-white">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-slate-600">
              <tr>{['Name', 'Email', 'Role', 'Status', ...(canManage ? ['Actions'] : [])].map((h) => <th key={h} scope="col" className="px-4 py-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {query.data.items.map((m) => {
                const self = m.user_id === me?.user.id
                const locked = self || (APPROVAL_ROLES.includes(m.role) && !isOwner)
                return (
                  <tr key={m.membership_id} className="border-t border-slate-100" data-testid={`member-${m.email}`}>
                    <td className="px-4 py-2">{m.full_name}{self && <span className="text-xs text-slate-500"> (you)</span>}</td>
                    <td className="px-4 py-2">{m.email}</td>
                    <td className="px-4 py-2">
                      {canManage && !locked ? (
                        <select
                          aria-label={`Role for ${m.full_name}`}
                          className="rounded border border-slate-300 px-1 py-0.5"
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
                          {roleOptions.concat(roleOptions.includes(m.role) ? [] : [m.role]).map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                        </select>
                      ) : ROLE_LABELS[m.role]}
                    </td>
                    <td className="px-4 py-2 capitalize">{m.status}</td>
                    {canManage && (
                      <td className="px-4 py-2">
                        {locked ? <span className="text-xs text-slate-500">{self ? 'Ask another administrator' : 'Owner only'}</span> : (
                          <span className="flex flex-wrap gap-2">
                            {m.status === 'active' && <Button variant="secondary" disabled={update.isPending} onClick={async () => {
                              if (await confirm({ title: `Disable ${m.full_name}?`, body: 'They are signed out at once and cannot sign in to this organization until re-enabled.', confirmLabel: `Disable ${m.full_name}`, destructive: true }))
                                update.mutate({ id: m.membership_id, body: { status: 'disabled' }, message: `${m.full_name} disabled.` })
                            }}>Disable</Button>}
                            {m.status === 'disabled' && <Button variant="secondary" disabled={update.isPending} onClick={() => update.mutate({ id: m.membership_id, body: { status: 'active' }, message: `${m.full_name} re-enabled.` })}>Re-enable</Button>}
                            {m.status === 'active' && isOwner && <Button variant="secondary" disabled={linkFor.isPending} onClick={() => linkFor.mutate({ id: m.membership_id, kind: 'password-reset', name: m.full_name })}>Password reset link</Button>}
                            {m.status === 'invited' && <Button variant="secondary" disabled={linkFor.isPending} onClick={() => linkFor.mutate({ id: m.membership_id, kind: 'invite-link', name: m.full_name })}>New invitation link</Button>}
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
      )}
    </section>
  )
}
