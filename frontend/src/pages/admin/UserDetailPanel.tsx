import React, { useState, useEffect } from 'react';
import { adminApi } from '../../lib/adminApi';
import { AdminUserRecord, LedgerEntry, UserPayment, Dispute, Refund } from '../../types';

interface Props {
  user: AdminUserRecord;
  onClose: () => void;
  onChanged: () => void;
}

const UserDetailPanel: React.FC<Props> = ({ user, onClose, onChanged }) => {
  const [tier, setTier] = useState(user.subscription_tier || 'free');
  const [free, setFree] = useState(user.free_credits);
  const [sub, setSub] = useState(user.sub_credits ?? 0);
  const [addon, setAddon] = useState(user.addon_credits ?? 0);
  const [trial, setTrial] = useState(user.trial_credits ?? 0);
  // These two decide whether a paid tier SURVIVES. normalize_profile_row expires
  // any paid tier whose renewal is past, with no grace unless the status is
  // 'active' — so a tier set without them silently reverted on the next page
  // load, which is exactly how this panel appeared broken (2026-08-04).
  const [subStatus, setSubStatus] = useState(user.sub_status || 'none');
  const [renewsAt, setRenewsAt] = useState((user.sub_renews_at || '').slice(0, 10));
  const [suspended, setSuspended] = useState(!!user.suspended);
  const [payments, setPayments] = useState<UserPayment[]>([]);
  const [ledger, setLedger] = useState<LedgerEntry[]>([]);
  const [disputes, setDisputes] = useState<Dispute[]>([]);
  const [refunds, setRefunds] = useState<Refund[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    adminApi.getUserPayments(user.id).then(setPayments).catch(() => setPayments([]));
    adminApi.getUserLedger(user.id, 30).then(setLedger).catch(() => setLedger([]));
    adminApi.getUserDisputes(user.id)
      .then((r) => { setDisputes(r.disputes); setRefunds(r.refunds); })
      .catch(() => {});
  }, [user.id]);

  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(null), 2500); };

  const PAID = ['starter', 'creator', 'pro'];
  // Would this combination be undone by the lazy expiry on the next read?
  // Shown BEFORE saving so the trap is visible rather than discovered.
  const willRevert =
    PAID.includes(tier) && subStatus !== 'active' &&
    (!renewsAt || new Date(`${renewsAt}T23:59:59Z`) <= new Date());

  const saveAccount = async () => {
    await adminApi.updateUserAccount(user.id, {
      subscription_tier: tier, free_credits: free,
      sub_credits: sub, addon_credits: addon, trial_credits: trial,
      sub_status: subStatus,
      // Date input gives YYYY-MM-DD; store end-of-day UTC so "renews today"
      // does not read as already-expired. Empty clears it.
      sub_renews_at: renewsAt ? `${renewsAt}T23:59:59+00:00` : null,
    });
    flash('Account saved'); onChanged();
  };
  const toggleSuspend = async () => {
    await adminApi.suspendUser(user.id, !suspended);
    setSuspended(!suspended); flash(!suspended ? 'Suspended' : 'Unsuspended'); onChanged();
  };
  const doTrial = async () => {
    const days = parseInt(prompt('Grant trial for how many days?', '7') || '0', 10);
    if (days > 0) { await adminApi.grantTrial(user.id, days); flash(`Trial granted (${days}d)`); onChanged(); }
  };
  const doPassword = async () => {
    const pw = prompt('New password (min 8 chars):') || '';
    if (pw.length >= 8) { await adminApi.resetUserPassword(user.id, pw); flash('Password reset'); }
    else if (pw) alert('Password must be at least 8 characters.');
  };
  const doDelete = async () => {
    if (confirm(`Permanently delete ${user.email}? This cannot be undone.`)) {
      await adminApi.deleteUser(user.id); onChanged(); onClose();
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose}>
      <div className="w-full max-w-2xl bg-surface h-full overflow-y-auto p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex justify-between items-start mb-4">
          <div>
            <h2 className="text-xl font-bold">{user.email}</h2>
            <p className="text-sm text-on-surface-variant">
              {user.online ? '● online' : '○ offline'} · joined {user.created_at?.slice(0, 10)} ·
              last login {user.last_login_at ? user.last_login_at.slice(0, 10) : '—'}
            </p>
          </div>
          <button onClick={onClose} className="text-2xl leading-none px-2">×</button>
        </div>
        {msg && <div className="bg-success/20 text-success p-2 rounded mb-3 text-sm">{msg}</div>}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
          <div className="bg-surface-variant rounded-lg p-4">
            <h3 className="font-medium mb-2">Account</h3>
            <label className="block text-sm mb-2">Tier
              <select value={tier} onChange={(e) => setTier(e.target.value)}
                className="mt-1 w-full px-2 py-1 rounded bg-surface border border-outline">
                <option value="free">free</option><option value="starter">starter</option><option value="creator">creator</option><option value="pro">pro</option>
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2 mb-2">
              <label className="block text-sm">Sub status
                <select value={subStatus} onChange={(e) => setSubStatus(e.target.value)}
                  className="mt-1 w-full px-2 py-1 rounded bg-surface border border-outline">
                  {['none', 'active', 'cancelled', 'past_due', 'expired', 'grandfathered'].map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label className="block text-sm">Renews at
                <input type="date" value={renewsAt} onChange={(e) => setRenewsAt(e.target.value)}
                  className="mt-1 w-full px-2 py-1 rounded bg-surface border border-outline" />
              </label>
            </div>
            {willRevert && (
              <p className="text-[12px] text-amber-600 bg-amber-500/10 rounded px-2 py-1 mb-2">
                A paid tier with a past/empty renewal and a non-active status is
                expired the next time the profile is read. Saving will set the
                status to <strong>active</strong> and push the renewal 30 days
                out so the change sticks — set them explicitly to override.
              </p>
            )}
            {([['Daily free', free, setFree], ['Plan (monthly)', sub, setSub], ['Add-on', addon, setAddon], ['Trial', trial, setTrial]] as const).map(([l, v, set]) => (
              <label key={l} className="block text-sm mb-1">{l} credits
                <input type="number" value={v} onChange={(e) => set(parseFloat(e.target.value) || 0)}
                  className="mt-1 w-full px-2 py-1 rounded bg-surface border border-outline" />
              </label>
            ))}
            <button onClick={saveAccount} className="mt-2 px-3 py-1 rounded bg-primary text-on-primary text-sm">Save changes</button>
          </div>
          <div className="bg-surface-variant rounded-lg p-4">
            <h3 className="font-medium mb-2">Actions</h3>
            <div className="flex flex-col gap-2">
              <button onClick={toggleSuspend} className="px-3 py-1 rounded bg-warning text-on-warning text-sm">
                {suspended ? 'Unsuspend' : 'Suspend'}
              </button>
              <button onClick={doTrial} className="px-3 py-1 rounded bg-surface border border-outline text-sm">Grant / extend trial</button>
              <button onClick={doPassword} className="px-3 py-1 rounded bg-surface border border-outline text-sm">Reset password</button>
              <button onClick={doDelete} className="px-3 py-1 rounded bg-error text-on-error text-sm">Delete account</button>
            </div>
          </div>
        </div>

        {(disputes.length > 0 || refunds.length > 0) && (
          <div className="mb-6 rounded-lg border border-red-500/30 bg-red-500/5 p-4">
            <h3 className="font-medium mb-2">⚠ Disputes &amp; refunds</h3>
            {disputes.map((d, i) => (
              <div key={`d${i}`} className="flex items-center justify-between text-sm py-1 border-b border-outline/30">
                <span>{d.created_at?.slice(0, 10)} · dispute · {d.reason || '—'}</span>
                <span className="flex items-center gap-2">
                  <span className="font-medium">{d.amount == null ? '—' : `${d.currency || '$'} ${Number(d.amount).toFixed(2)}`}</span>
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-red-500/15 text-red-600">{d.status}</span>
                </span>
              </div>
            ))}
            {refunds.map((r, i) => (
              <div key={`r${i}`} className="flex items-center justify-between text-sm py-1 border-b border-outline/30">
                <span>{r.created_at?.slice(0, 10)} · refund · {r.reason || '—'}</span>
                <span className="flex items-center gap-2">
                  <span className="font-medium">{r.amount == null ? '—' : `${r.currency || '$'} ${Number(r.amount).toFixed(2)}`}</span>
                  <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-600">{r.status}</span>
                </span>
              </div>
            ))}
          </div>
        )}

        <div className="mb-6">
          <h3 className="font-medium mb-2">💳 Payments</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <tbody>
                {payments.length === 0 && <tr><td className="py-2 text-on-surface-variant">No payments.</td></tr>}
                {payments.map((p, i) => (
                  <tr key={i} className="border-b border-outline/40">
                    <td className="py-1 pr-2 whitespace-nowrap">{p.created_at?.slice(0, 10)}</td>
                    <td className="py-1 pr-2">{p.label}</td>
                    <td className="py-1 pr-2">${(p.amount_usd || 0).toFixed(2)}</td>
                    <td className="py-1 pr-2">{p.status}</td>
                    <td className="py-1 pr-2 font-mono text-xs">{p.provider_event_id?.slice(0, 14) || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div>
          <h3 className="font-medium mb-2">📉 Credit ledger — last 30 days</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <tbody>
                {ledger.length === 0 && <tr><td className="py-2 text-on-surface-variant">No ledger entries.</td></tr>}
                {ledger.map((l, i) => (
                  <tr key={i} className="border-b border-outline/40">
                    <td className="py-1 pr-2 whitespace-nowrap">{l.created_at?.slice(0, 10)}</td>
                    <td className="py-1 pr-2">{l.reason}</td>
                    <td className={`py-1 pr-2 font-medium ${l.delta < 0 ? 'text-error' : 'text-success'}`}>
                      {l.delta > 0 ? '+' : ''}{l.delta}
                    </td>
                    <td className="py-1 pr-2 text-on-surface-variant">{l.balance_after ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};

export default UserDetailPanel;
