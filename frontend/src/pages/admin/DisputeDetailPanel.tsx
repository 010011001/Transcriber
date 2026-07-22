import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { DisputeDetail } from '../../types';

interface Props {
  disputeId: string;
  onClose: () => void;
}

const TERMINAL = ['won', 'lost', 'accepted', 'cancelled', 'expired'];

const statusChip = (status: string) => {
  const s = status.toLowerCase();
  const map: Record<string, string> = {
    opened: 'bg-amber-500/15 text-amber-600',
    challenged: 'bg-amber-500/15 text-amber-600',
    won: 'bg-green-500/15 text-green-600',
    cancelled: 'bg-gray-500/15 text-gray-500',
    expired: 'bg-gray-500/15 text-gray-500',
    lost: 'bg-red-500/15 text-red-600',
    accepted: 'bg-red-500/15 text-red-600',
  };
  return map[s] || 'bg-gray-500/15 text-gray-500';
};

const money = (a: number | null | undefined, ccy?: string | null) =>
  a == null ? '—' : `${ccy ? ccy + ' ' : '$'}${Number(a).toFixed(2)}`;
const day = (d?: string | null) => (d ? d.slice(0, 10) : '—');

const Field: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div>
    <div className="text-[11px] uppercase tracking-wide text-on-surface-variant">{label}</div>
    <div className="text-sm font-medium break-words">{children}</div>
  </div>
);

const DisputeDetailPanel: React.FC<Props> = ({ disputeId, onClose }) => {
  const [d, setD] = useState<DisputeDetail | null>(null);
  const [err, setErr] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    adminApi.getDispute(disputeId).then(setD).catch(() => setErr(true));
  }, [disputeId]);

  const suspend = async () => {
    if (!d?.user) return;
    if (!confirm(`Suspend ${d.user.email}? They won't be able to use the service.`)) return;
    try {
      await adminApi.suspendUser(d.user.id, true);
      setMsg('Account suspended');
      setTimeout(() => setMsg(null), 2500);
    } catch {
      setMsg('Could not suspend');
    }
  };

  const dispute = d?.dispute;
  const isOpen = dispute ? !TERMINAL.includes(dispute.status) : false;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose}>
      <div
        className="w-full max-w-3xl bg-surface h-full overflow-y-auto p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex justify-between items-start mb-4">
          <div>
            <h2 className="text-xl font-bold">Dispute investigation</h2>
            {dispute && (
              <p className="text-sm text-on-surface-variant">
                {dispute.user_email || 'unknown account'} · {money(dispute.amount, dispute.currency)}
              </p>
            )}
          </div>
          <button onClick={onClose} className="text-2xl leading-none px-2">×</button>
        </div>

        {err && <div className="bg-error-container text-on-error-container p-3 rounded">Failed to load dispute.</div>}
        {msg && <div className="bg-success/20 text-success p-2 rounded mb-3 text-sm">{msg}</div>}

        {!d && !err && (
          <div className="h-40 flex items-center justify-center">
            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary" />
          </div>
        )}

        {dispute && (
          <>
            {isOpen && (
              <div className="mb-4 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
                ⚠ <strong>Action may be needed.</strong> This dispute is still open — review the
                evidence below, then accept or challenge it in the Dodo dashboard before the deadline.
              </div>
            )}

            {/* The case */}
            <div className="bg-surface-variant rounded-lg p-4 mb-4">
              <div className="flex items-center gap-2 mb-3">
                <h3 className="font-semibold">The dispute</h3>
                <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${statusChip(dispute.status)}`}>
                  {dispute.status}
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                <Field label="Amount">{money(dispute.amount, dispute.currency)}</Field>
                <Field label="Stage">{dispute.stage || '—'}</Field>
                <Field label="Reason">{dispute.reason || '—'}</Field>
                <Field label="Opened">{day(dispute.opened_at)}</Field>
                <Field label="Resolved">{day(dispute.resolved_at)}</Field>
                <Field label="Dispute ID"><span className="font-mono text-xs">{dispute.dispute_id}</span></Field>
                <Field label="Payment ID"><span className="font-mono text-xs">{dispute.payment_id || '—'}</span></Field>
              </div>
            </div>

            {/* Account behind it */}
            <div className="bg-surface-variant rounded-lg p-4 mb-4">
              <div className="flex items-center justify-between mb-3">
                <h3 className="font-semibold">Account</h3>
                {d.user && (
                  <button onClick={suspend} className="text-xs px-3 py-1 rounded bg-warning text-on-warning">
                    Suspend account
                  </button>
                )}
              </div>
              {d.user ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  <Field label="Email">{d.user.email}</Field>
                  <Field label="Tier">{d.user.subscription_tier} {d.user.sub_status ? `(${d.user.sub_status})` : ''}</Field>
                  <Field label="Suspended">{d.user.suspended ? 'yes' : 'no'}</Field>
                  <Field label="Joined">{day(d.user.created_at)}</Field>
                  <Field label="Last login">{day(d.user.last_login_at)}</Field>
                  <Field label="Credits">
                    {(d.user.free_credits + d.user.sub_credits + d.user.addon_credits + d.user.trial_credits).toFixed(0)}
                  </Field>
                </div>
              ) : (
                <p className="text-sm text-on-surface-variant">
                  Couldn't link this dispute to an account (no matching payment). Search the payment ID in Dodo.
                </p>
              )}
            </div>

            {/* Payment history — disputed row highlighted */}
            <Section title="💳 Payment history">
              {d.payments.length === 0 ? <Empty text="No payments." /> : (
                <table className="w-full text-sm">
                  <tbody>
                    {d.payments.map((p, i) => {
                      const isDisputed = !!dispute.payment_id && p.provider_session_id === dispute.payment_id;
                      return (
                        <tr key={i} className={`border-b border-outline/40 ${isDisputed ? 'bg-red-500/10' : ''}`}>
                          <td className="py-1 pr-2 whitespace-nowrap">{day(p.created_at)}</td>
                          <td className="py-1 pr-2">{p.label}{isDisputed && <span className="ml-2 text-[10px] font-semibold text-red-600">◀ DISPUTED</span>}</td>
                          <td className="py-1 pr-2">${(p.amount_usd || 0).toFixed(2)}</td>
                          <td className="py-1 pr-2">{p.status}</td>
                          <td className="py-1 pr-2 font-mono text-xs">{p.provider_event_id?.slice(0, 14) || '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </Section>

            {/* Refunds */}
            {d.refunds.length > 0 && (
              <Section title="↩ Refunds">
                <table className="w-full text-sm">
                  <tbody>
                    {d.refunds.map((r, i) => (
                      <tr key={i} className="border-b border-outline/40">
                        <td className="py-1 pr-2 whitespace-nowrap">{day(r.created_at)}</td>
                        <td className="py-1 pr-2">{money(r.amount, r.currency)}</td>
                        <td className="py-1 pr-2">{r.status}</td>
                        <td className="py-1 pr-2">{r.reason || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}

            {/* Other disputes — repeat-offender signal */}
            {d.other_disputes.length > 0 && (
              <Section title={`⚠ Other disputes by this account (${d.other_disputes.length})`}>
                <table className="w-full text-sm">
                  <tbody>
                    {d.other_disputes.map((o, i) => (
                      <tr key={i} className="border-b border-outline/40">
                        <td className="py-1 pr-2 whitespace-nowrap">{day(o.created_at)}</td>
                        <td className="py-1 pr-2">{money(o.amount, o.currency)}</td>
                        <td className="py-1 pr-2"><span className={`text-[11px] px-2 py-0.5 rounded-full ${statusChip(o.status)}`}>{o.status}</span></td>
                        <td className="py-1 pr-2">{o.reason || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}

            {/* Credit ledger — usage evidence */}
            <Section title="📉 Credit ledger — last 90 days (usage evidence)">
              {d.ledger.length === 0 ? <Empty text="No ledger entries." /> : (
                <table className="w-full text-sm">
                  <tbody>
                    {d.ledger.slice(0, 40).map((l, i) => (
                      <tr key={i} className="border-b border-outline/40">
                        <td className="py-1 pr-2 whitespace-nowrap">{day(l.created_at)}</td>
                        <td className="py-1 pr-2">{l.reason}</td>
                        <td className={`py-1 pr-2 font-medium ${l.delta < 0 ? 'text-error' : 'text-success'}`}>
                          {l.delta > 0 ? '+' : ''}{l.delta}
                        </td>
                        <td className="py-1 pr-2 text-on-surface-variant">{l.balance_after ?? ''}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Section>
          </>
        )}
      </div>
    </div>
  );
};

const Section: React.FC<{ title: string; children: React.ReactNode }> = ({ title, children }) => (
  <div className="mb-5">
    <h3 className="font-medium mb-2">{title}</h3>
    <div className="overflow-x-auto">{children}</div>
  </div>
);
const Empty: React.FC<{ text: string }> = ({ text }) => (
  <p className="py-2 text-on-surface-variant text-sm">{text}</p>
);

export default DisputeDetailPanel;
