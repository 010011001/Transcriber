import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { User, Edit3, Check, Download, MessageSquare } from 'lucide-react';
import { SaaSCard } from '../components';
import { api } from '../lib/api';
import AvatarCropModal from '../components/AvatarCropModal';
import ReportProblemModal from '../components/ReportProblemModal';
import { usePwa } from '../contexts/PwaContext';
import DeviceSplitIcon from '../components/common/DeviceSplitIcon';
import LinkGoogleAccountButton from '../components/auth/LinkGoogleAccountButton';

import { PLANS, monthlyCredits } from '../lib/plans';

/** Zones offered when the account has no calendar to inherit from.
 *
 * Intl.supportedValuesOf('timeZone') returns all ~400, which is an unusable
 * dropdown and is missing in older Safari. Browser zone first — overwhelmingly
 * the right answer — then the common business zones, de-duplicated. Anything
 * outside the list can still be set through the API; the server validates
 * against the full IANA database either way. */
const COMMON_TIMEZONES = [
  'UTC',
  'Asia/Dubai', 'Asia/Manila', 'Asia/Singapore', 'Asia/Tokyo', 'Asia/Kolkata',
  'Europe/London', 'Europe/Dublin', 'Europe/Paris', 'Europe/Berlin', 'Europe/Madrid',
  'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles',
  'America/Toronto', 'America/Sao_Paulo',
  'Australia/Sydney', 'Australia/Perth', 'Pacific/Auckland',
];

function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    return '';
  }
}

const TIMEZONES = Array.from(new Set([browserZone(), ...COMMON_TIMEZONES].filter(Boolean)));

/** Where the timezone came from, and what to do if it is wrong.
 *
 * This is READ-ONLY on purpose. Cal.com is the system of record for
 * appointments — it checks availability against its own schedule's timezone,
 * creates the booking and sends the confirmation. A setting here could not fix
 * a wrong Cal.com schedule; it would only change the time printed on the
 * customer's email while the owner's calendar and availability stayed wrong,
 * which hides the problem instead of solving it. So we show the value and
 * point at the one place that can actually change it. */
const TIMEZONE_SOURCE_NOTE: Record<string, string> = {
  calcom: 'From your Cal.com availability schedule. To change it, edit the schedule in Cal.com — that is what places the booking and emails your customer.',
  user: 'You set this. Connecting Cal.com will replace it with your availability schedule\u2019s timezone.',
  browser: 'Detected from your browser when you signed up. Change it here, or connect Cal.com and your schedule\u2019s timezone takes over.',
  default: 'Not set — times are being read as UTC. Connect Cal.com and your availability schedule\u2019s timezone will be used.',
};

export default function Profile() {
  const { user, updateProfile, refreshUser, changePassword, deleteAccount } = useAuth();
  const navigate = useNavigate();
  const { showToast, showSuccess, showError } = useToast();
  const [showReport, setShowReport] = useState(false);
  const { isInstalled, deferredPrompt, promptInstall } = usePwa();

  const [formData, setFormData] = useState({
    full_name: '',
    birthdate: '',
    phone: '',
    timezone: ''
  });
  const [isSaving, setIsSaving] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [message, setMessage] = useState({ type: '', text: '' });
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [cropFile, setCropFile] = useState<File | null>(null);
  const [activeTab, setActiveTab] = useState<'info' | 'password'>('info');
  const [isExporting, setIsExporting] = useState(false);
  const [showPaymentModal, setShowPaymentModal] = useState(false);
  const [payments, setPayments] = useState<any[]>([]);
  const [paymentsLoading, setPaymentsLoading] = useState(false);

  // Password / Delete Account states
  const [passwordForm, setPasswordForm] = useState({ new: '', confirm: '' });
  const [isUpdatingPassword, setIsUpdatingPassword] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState('');
  const [isDeleting, setIsDeleting] = useState(false);

  const openPaymentHistory = async () => {
    setShowPaymentModal(true);
    setPaymentsLoading(true);
    try {
      const res = await api.get('/api/payments/history');
      setPayments(res.data.payments || []);
    } catch {
      setPayments([]);
    } finally {
      setPaymentsLoading(false);
    }
  };


  useEffect(() => {
    if (user) {
      setFormData({
        full_name: user.full_name || '',
        birthdate: user.birthdate || '',
        phone: user.phone || '',
        timezone: user.timezone || browserZone() || 'UTC'
      });
    }
  }, [user]);


  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setFormData({ ...formData, [e.target.name]: e.target.value });
  };

  const handleAvatarClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileSelected = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const allowedTypes = ['image/jpeg', 'image/png', 'image/webp'];
    if (!allowedTypes.includes(file.type)) {
      setMessage({ type: 'error', text: 'Only JPEG, PNG, or WebP images are allowed.' });
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setMessage({ type: 'error', text: 'Image must be under 2MB.' });
      return;
    }

    setCropFile(file);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleCroppedUpload = async (croppedBlob: Blob) => {
    setCropFile(null);
    try {
      setIsUploading(true);
      setMessage({ type: '', text: '' });

      const formPayload = new FormData();
      formPayload.append('file', croppedBlob, 'avatar.png');

      await api.post('/profile/avatar', formPayload, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });

      if (refreshUser) await refreshUser();
      setMessage({ type: 'success', text: 'Avatar updated!' });
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to upload avatar.';
      setMessage({ type: 'error', text: msg });
      showToast({ type: 'error', message: msg });
    } finally {
      setIsUploading(false);
    }
  };

  const handleProfileUpdate = async () => {
    try {
      setIsSaving(true);
      setMessage({ type: '', text: '' });
      await updateProfile(formData);
      setMessage({ type: 'success', text: 'Profile updated successfully!' });
      showSuccess('Profile updated successfully!');
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to update profile.';
      setMessage({ type: 'error', text: msg });
      showToast({ type: 'error', message: msg });
    } finally {
      setIsSaving(false);
    }
  };

  const handlePasswordUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!passwordForm.new || !passwordForm.confirm) {
      setMessage({ type: 'error', text: 'Please fill in all password fields.' });
      return;
    }
    if (passwordForm.new !== passwordForm.confirm) {
      setMessage({ type: 'error', text: 'New passwords do not match.' });
      return;
    }
    if (passwordForm.new.length < 8) {
      setMessage({ type: 'error', text: 'Password must be at least 8 characters.' });
      return;
    }

    try {
      setIsUpdatingPassword(true);
      setMessage({ type: '', text: '' });
      await changePassword(passwordForm.new);
      setPasswordForm({ new: '', confirm: '' });
      setMessage({ type: 'success', text: 'Password updated successfully!' });
      showSuccess('Password updated successfully!');
    } catch (err: any) {
      const msg = err.response?.data?.detail || 'Failed to update password.';
      setMessage({ type: 'error', text: msg });
      showToast({ type: 'error', message: msg });
    } finally {
      setIsUpdatingPassword(false);
    }
  };

  /** Fetch the full personal-data bundle and save it as a JSON file.
   *  Backs the "Access and portability" right stated in the Privacy Policy. */
  const handleExportData = async () => {
    setIsExporting(true);
    try {
      const { data } = await api.get('/auth/me/export');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `soundinked-my-data-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      showSuccess('Your data has been downloaded.');
    } catch {
      showError('Could not prepare your data. Please try again, or email support@soundinked.com.');
    } finally {
      setIsExporting(false);
    }
  };

  const handleDeleteAccount = async () => {
    if (deleteConfirmText !== 'DELETE') return;
    try {
      setIsDeleting(true);
      await deleteAccount();
      // user will be redirected to home by AuthContext/ProtectedRoute
    } catch (err: any) {
      setIsDeleting(false);
      showToast({ type: 'error', message: 'Failed to delete account. Please try again.' });
    }
  };


  const getPlanBadge = () => {
    if (user?.subscription_tier === 'pro') return '⭐ Pro Plan';
    if (user?.subscription_tier === 'creator') return '✦ Creator Plan';
    if (user?.subscription_tier === 'starter') return '✦ Starter Plan';
    if (user?.subscription_tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      if (trialEnd > new Date()) return '✦ Free Trial';
    }
    return 'Free';
  };

  const getRenewsText = () => {
    // 2026-07-16: paid tiers are auto-renewing subscriptions — show the
    // renewal (or cancellation-end) date. Free trial keeps its countdown.
    const tier = user?.subscription_tier;
    if (tier && tier !== 'free' && user?.sub_renews_at) {
      const renews = new Date(user.sub_renews_at);
      const dateStr = renews.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
      if (user?.sub_status === 'cancelled') return `Cancelled — active until ${dateStr}`;
      if (user?.sub_status === 'past_due') return `Payment issue — please update your card`;
      if (user?.sub_status === 'grandfathered') return `Legacy plan — subscribe by ${dateStr} to keep your tier`;
      return `Renews ${dateStr} — credits reset to full`;
    }
    if (tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      const now = new Date();
      if (trialEnd > now) {
        const diffDays = Math.ceil((trialEnd.getTime() - now.getTime()) / (1000 * 3600 * 24));
        return `Trial ends in ${diffDays} day${diffDays === 1 ? '' : 's'}`;
      }
    }
    return null;
  };


  return (
    <div className="w-full max-w-[1000px] mx-auto px-6 py-8 flex flex-col gap-6">
      <div className="flex items-center gap-3 mb-2">
        <User size={24} className="text-on-surface-variant" />
        <h1 className="text-2xl font-bold font-display text-on-surface">Profile & settings</h1>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 items-start">
        
        {/* Left Column */}
        <div className="col-span-1 flex flex-col gap-4">
          
          {/* Avatar Card */}
          <SaaSCard className="flex flex-col items-center text-center p-6">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={handleFileSelected}
            />
            <div 
              className={`w-20 h-20 rounded-full bg-surface-container flex items-center justify-center text-primary text-2xl font-bold shadow-sm mb-4 relative group cursor-pointer transition-transform hover:scale-105 hover:ring-4 hover:ring-primary/20 overflow-hidden ${isUploading ? 'opacity-60 pointer-events-none' : ''}`}
              onClick={handleAvatarClick}
            >
              {user?.avatar_url ? (
                <img src={user.avatar_url} alt="Avatar" className="w-full h-full object-cover" />
              ) : (
                user?.initials || 'RF'
              )}
              <div className="absolute inset-0 bg-black/40 rounded-full opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                {isUploading ? (
                  <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
                ) : (
                  <Edit3 size={16} className="text-white bg-primary p-1 rounded-full absolute bottom-1 right-1" />
                )}
              </div>
            </div>
            <h2 className="text-[15px] font-bold text-on-surface">{user?.full_name || user?.email?.split('@')[0] || 'User'}</h2>
            <div className="text-[13px] text-on-surface-variant mt-0.5">
              {user?.email || ''}
            </div>
            <div className="mt-3 bg-primary/10 text-primary border border-primary/20 rounded-full px-3 py-1 text-xs font-bold inline-flex items-center gap-1">
              {getPlanBadge()}
            </div>
            {user?.created_at && (
              <p className="text-[11px] text-on-surface-variant mt-3">
                Member since {new Date(user.created_at).toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}
              </p>
            )}
          </SaaSCard>

          {/* Plan & Credits Card */}
          <SaaSCard className="p-5 flex flex-col gap-4">
            <div className="flex items-center justify-between">
              <div>
                <div className="font-bold text-[15px] text-on-surface">{getPlanBadge().replace(/^[⭐✦]\s*/, '')}</div>
                {getRenewsText() && <div className="text-[11px] text-on-surface-variant mt-0.5">{getRenewsText()}</div>}
              </div>
              <button
                onClick={() => navigate('/pricing')}
                className="px-3 py-1.5 border border-outline rounded-lg text-xs font-semibold text-on-surface hover:bg-surface-container transition-colors"
              >
                Change plan
              </button>
            </div>

            {user?.sub_status === 'active' && user?.subscription_tier !== 'free' && (
              <div className="flex items-center justify-between gap-3 rounded-lg border border-outline/40 bg-surface-container/40 px-3 py-2.5">
                <div>
                  <p className="text-[12px] font-semibold text-on-surface">Auto-renew is on</p>
                  <p className="text-[11px] text-on-surface-variant/70 mt-0.5 leading-snug">
                    Cancel anytime — you keep your plan until the period you paid for ends, then move to Free. Add-on credits stay yours forever.
                  </p>
                </div>
                <button
                  onClick={async () => {
                    if (!window.confirm('Turn off auto-renew? Your plan stays active until the end of the current period, and add-on credits are yours forever.')) return;
                    try {
                      await api.post('/api/payments/subscription/cancel', {});
                      await refreshUser();
                      showToast({ type: 'success', message: 'Auto-renew is off. Your plan stays active until the period ends.' });
                    } catch {
                      showToast({ type: 'error', message: 'Could not cancel the subscription. Please try again.' });
                    }
                  }}
                  className="shrink-0 px-3 py-1.5 border border-red-500/30 hover:bg-red-500/10 hover:border-red-500/60 text-red-500/80 hover:text-red-500 text-[12px] font-semibold rounded-lg transition-all"
                >
                  Cancel auto-renew
                </button>
              </div>
            )}

            {user?.sub_status === 'cancelled' && user?.subscription_tier !== 'free' && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2.5">
                <p className="text-[12px] font-semibold text-on-surface">Auto-renew is off</p>
                <p className="text-[11px] text-on-surface-variant/70 mt-0.5 leading-snug">
                  Your plan stays active until the current period ends, then switches to Free. Want to keep it? Use “Change plan” to resubscribe.
                </p>
              </div>
            )}
            
            <hr className="border-outline/30 my-1" />
            
              <div>
                <div className="text-[13px] font-semibold text-on-surface mb-3">Credit balance</div>
                <div className="space-y-2.5">
                  {[
                    { label: 'Daily free credits', value: user?.free_credits ?? 0, max: 6, color: 'bg-green-500' },
                    ...((user?.trial_credits ?? 0) > 0
                      ? [{ label: 'Trial credits', value: user?.trial_credits ?? 0, max: 30, color: 'bg-amber-400' }]
                      : []),
                    {
                      label: 'Plan credits (monthly)',
                      value: user?.sub_credits ?? 0,
                      max: monthlyCredits(user?.subscription_tier) || PLANS.starter.monthlyCredits,
                      color: 'bg-blue-500',
                    },
                    { label: 'Add-on credits (never expire)', value: user?.addon_credits ?? 0, max: Math.max(user?.addon_credits ?? 0, 600), color: 'bg-primary' },
                  ].map(({ label, value, max, color }) => (
                    <div key={label}>
                      <div className="flex items-center justify-between mb-1">
                        <span className="text-[11px] text-on-surface-variant">{label}</span>
                        <span className="text-[11px] font-semibold text-on-surface">{value}</span>
                      </div>
                      <div className="h-1.5 bg-surface-container-high rounded-full overflow-hidden">
                        <div
                          className={`h-full ${color} rounded-full transition-all`}
                          style={{ width: `${Math.min((value / Math.max(max, 1)) * 100, 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
                <p className="text-[10px] text-on-surface-variant/70 mt-4 leading-relaxed">
                  Spend order: daily free (file/URL only) → trial → plan → add-on. Daily credits reset at noon UTC;
                  plan credits reset in full at renewal; add-on credits never expire.
                </p>
              </div>
          </SaaSCard>


        </div>

        {/* Right Column */}
        <div className="col-span-2 flex flex-col gap-4">

          {/* Personal Info + Password — tabbed card */}
          <SaaSCard className="p-6">
            {/* Tab switcher */}
            <div className="flex gap-1 mb-6 bg-surface-container rounded-lg p-1 w-fit">
              <button
                onClick={() => { setActiveTab('info'); setMessage({ type: '', text: '' }); }}
                className={`px-4 py-1.5 rounded-md text-[13px] font-medium transition-all ${
                  activeTab === 'info'
                    ? 'bg-background text-on-surface shadow-sm'
                    : 'text-on-surface-variant hover:text-on-surface'
                }`}
              >
                Personal info
              </button>
              <button
                onClick={() => { setActiveTab('password'); setMessage({ type: '', text: '' }); }}
                className={`px-4 py-1.5 rounded-md text-[13px] font-medium transition-all ${
                  activeTab === 'password'
                    ? 'bg-background text-on-surface shadow-sm'
                    : 'text-on-surface-variant hover:text-on-surface'
                }`}
              >
                Change password
              </button>
            </div>

            {/* Personal Information tab */}
            {activeTab === 'info' && (
              <div>
                <div className="grid grid-cols-2 gap-4 mb-5">
                  <div>
                    <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Full Name</label>
                    <input name="full_name" type="text" value={formData.full_name} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Email Address</label>
                    <input type="text" disabled value={user?.email || ''} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface opacity-70 cursor-not-allowed" />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Birthdate</label>
                    <input name="birthdate" type="date" value={formData.birthdate} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                  </div>
                  <div>
                    <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Phone (Optional)</label>
                    <input name="phone" type="text" value={formData.phone} onChange={handleInputChange} placeholder="+1 (555) 000-0000" className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                  </div>
                  {/* Timezone decides what "tomorrow at 2pm" means when the
                      assistant books an appointment, so it is worth saying
                      WHERE the value came from rather than showing a bare
                      dropdown the owner has no reason to trust or revisit. */}
                  <div className="col-span-2">
                    <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Timezone</label>
                    {user?.timezone_source === 'calcom' ? (
                      <input type="text" disabled value={user?.timezone || 'UTC'} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface opacity-70 cursor-not-allowed" />
                    ) : (
                      <select name="timezone" value={formData.timezone} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors">
                        {TIMEZONES.map((tz) => (<option key={tz} value={tz}>{tz}</option>))}
                      </select>
                    )}
                    <p className="text-[11px] text-on-surface-variant mt-1.5">
                      {TIMEZONE_SOURCE_NOTE[user?.timezone_source || 'default']}
                    </p>
                  </div>
                </div>

                {message.text && (
                  <div className={`mb-4 px-4 py-2 rounded-md text-sm font-semibold ${message.type === 'success' ? 'bg-green/10 text-green border border-green/20' : 'bg-red-500/10 text-red-500 border border-red-500/20'}`}>
                    {message.text}
                  </div>
                )}
                <button onClick={handleProfileUpdate} disabled={isSaving} className="px-5 py-2 bg-surface-container border border-outline/50 hover:bg-surface-container-high text-on-surface text-[13px] font-semibold rounded-lg transition-all disabled:opacity-50">
                  {isSaving ? 'Saving...' : 'Save changes'}
                </button>

                {/* Auth redesign: Linked accounts */}
                <div className="mt-8 pt-6 border-t border-outline/30">
                  <h3 className="text-[10px] font-bold text-on-surface-variant mb-3 uppercase tracking-wider">Linked accounts</h3>
                  <LinkGoogleAccountButton />
                </div>
              </div>
            )}

            {/* Change Password tab */}
            {activeTab === 'password' && (
              <form onSubmit={handlePasswordUpdate}>
                <div className="flex flex-col gap-4 mb-5">
                  <div className="grid grid-cols-2 gap-4 max-w-sm">
                    <div>
                      <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">New Password</label>
                      <input type="password" value={passwordForm.new} onChange={e => setPasswordForm({ ...passwordForm, new: e.target.value })} placeholder="••••••••" autoComplete="new-password" required className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Confirm Password</label>
                      <input type="password" value={passwordForm.confirm} onChange={e => setPasswordForm({ ...passwordForm, confirm: e.target.value })} placeholder="••••••••" autoComplete="new-password" required className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                    </div>
                  </div>
                </div>

                {message.text && (
                  <div className={`mb-4 px-4 py-2 rounded-md text-sm font-semibold max-w-sm ${message.type === 'success' ? 'bg-green-500/10 text-green-600 border border-green-500/20' : 'bg-red-500/10 text-red-500 border border-red-500/20'}`}>
                    {message.text}
                  </div>
                )}

                <button type="submit" disabled={isUpdatingPassword} className="px-5 py-2 bg-surface-container border border-outline/50 hover:bg-surface-container-high text-on-surface text-[13px] font-semibold rounded-lg transition-all disabled:opacity-50">
                  {isUpdatingPassword ? 'Updating...' : 'Update password'}
                </button>
              </form>
            )}
          </SaaSCard>

          {/* Payment History Button + Modal */}
          <SaaSCard className="p-6">
            <div className="flex items-center justify-between">
              <p className="text-[13px] font-semibold text-on-surface">Payment history</p>
              <button
                onClick={openPaymentHistory}
                className="text-[12px] font-medium text-primary hover:underline"
              >
                View history
              </button>
            </div>
          </SaaSCard>

          {/* ── SoundInked App ─────────────────────────────────────── */}
          <SaaSCard className="p-6">
            <div className="flex items-start justify-between gap-4">
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 mb-1.5">
                  <DeviceSplitIcon size={16} className="text-primary" />
                  <p className="text-[13px] font-semibold text-on-surface">
                    SoundInked app
                  </p>
                  {isInstalled && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-green-500/10 border border-green-500/30 text-green-600 text-[10px] font-bold">
                      <Check size={10} />
                      Installed
                    </span>
                  )}
                </div>
                {isInstalled ? (
                  <p className="text-[12px] text-on-surface-variant leading-relaxed">
                    SoundInked is installed as an app on this device. Float mode opens as a clean standalone window.
                  </p>
                ) : deferredPrompt ? (
                  <p className="text-[12px] text-on-surface-variant leading-relaxed">
                    Install SoundInked on your phone or computer for a cleaner Float mode experience — no browser UI, just your live transcript.
                  </p>
                ) : (
                  <p className="text-[12px] text-on-surface-variant leading-relaxed">
                    To install SoundInked as an app, look for the install icon in your browser's address bar.
                  </p>
                )}
              </div>
              {!isInstalled && deferredPrompt && (
                <button
                  type="button"
                  onClick={promptInstall}
                  className="shrink-0 inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-primary text-on-primary text-[12px] font-bold hover:bg-primary/90 transition-colors"
                >
                  <Download size={14} />
                  Install app
                </button>
              )}
            </div>
          </SaaSCard>

          {showPaymentModal && (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/50"
              onClick={() => setShowPaymentModal(false)}
            >
              <div
                className="bg-surface rounded-2xl shadow-xl w-full max-w-lg mx-4 p-6 max-h-[80vh] flex flex-col"
                onClick={e => e.stopPropagation()}
              >
                <div className="flex items-center justify-between mb-5">
                  <p className="text-[15px] font-semibold text-on-surface">Payment history</p>
                  <button
                    onClick={() => setShowPaymentModal(false)}
                    className="text-on-surface-variant hover:text-on-surface text-[20px] leading-none"
                  >
                    ×
                  </button>
                </div>
                <div className="overflow-y-auto flex-1">
                  {paymentsLoading ? (
                    <div className="text-[12px] text-on-surface-variant py-8 text-center">Loading...</div>
                  ) : payments.length === 0 ? (
                    <div className="text-[12px] text-on-surface-variant py-8 text-center">No payments yet.</div>
                  ) : (
                    <div className="divide-y divide-outline/20">
                      {payments.map((p) => (
                        <div key={p.id} className="flex items-center justify-between py-3">
                          <div className="flex flex-col gap-0.5">
                            <span className="text-[13px] font-medium text-on-surface">{p.label}</span>
                            <span className="text-[11px] text-on-surface-variant">
                              {new Date(p.created_at).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' })}
                            </span>
                          </div>
                          <div className="flex items-center gap-4">
                            {p.status === 'succeeded' && p.credits_added > 0 && (
                              <span className="text-[11px] text-green-600 font-medium">+{p.credits_added} credits</span>
                            )}
                            <span className="text-[12px] font-semibold text-on-surface">
                              {p.amount_usd ? `$${Number(p.amount_usd).toFixed(2)}` : '—'}
                            </span>
                            <span className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                              p.status === 'succeeded'
                                ? 'bg-green-500/10 text-green-600'
                                : p.status === 'failed'
                                ? 'bg-red-500/10 text-red-500'
                                : 'bg-yellow-500/10 text-yellow-600'
                            }`}>
                              {p.status === 'succeeded' ? 'Paid' : p.status === 'failed' ? 'Failed' : 'Expired'}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Feedback & support */}
          <div className="border border-outline/20 rounded-2xl p-5">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-[13px] font-medium text-on-surface">Have an issue or feedback?</p>
                <p className="text-[11px] text-on-surface-variant/60 mt-0.5">Questions, suggestions, or something not working — send it our way and we'll take a look.</p>
              </div>
              <button onClick={() => setShowReport(true)} className="shrink-0 inline-flex items-center gap-1.5 px-4 py-1.5 bg-primary/10 border border-primary/30 hover:bg-primary/20 text-primary text-[12px] font-semibold rounded-lg transition-all">
                <MessageSquare size={14} /> Share feedback
              </button>
            </div>
          </div>

          {/* Data export — the access/portability right the Privacy Policy
              promises. Sits above the danger zone: same "your data" territory,
              but this one is safe to click. */}
          <div className="border border-outline/20 rounded-2xl p-5">
            <div className="flex items-center justify-between gap-4">
              <div>
                <p className="text-[13px] font-medium text-on-surface-variant">Download my data</p>
                <p className="text-[11px] text-on-surface-variant/60 mt-0.5">
                  Get a JSON file with your profile, transcripts, AI assistant profiles, credit history and payments.
                </p>
              </div>
              <button
                onClick={handleExportData}
                disabled={isExporting}
                className="shrink-0 px-4 py-1.5 bg-transparent border border-outline/40 hover:border-primary/60 hover:text-primary text-on-surface-variant text-[12px] font-medium rounded-lg transition-all disabled:opacity-60 disabled:cursor-not-allowed"
              >
                {isExporting ? 'Preparing…' : 'Download'}
              </button>
            </div>
          </div>

          {/* Danger Zone — de-emphasized */}
          <div className="border border-outline/20 rounded-2xl p-5">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-[13px] font-medium text-on-surface-variant">Delete account</p>
                <p className="text-[11px] text-on-surface-variant/60 mt-0.5">Permanently delete your account and all associated data.</p>
              </div>
              <button onClick={() => setShowDeleteModal(true)} className="px-4 py-1.5 bg-transparent border border-red-500/30 hover:bg-red-500/10 hover:border-red-500/60 text-red-500/70 hover:text-red-500 text-[12px] font-medium rounded-lg transition-all">
                Delete account
              </button>
            </div>
          </div>

          {showReport && <ReportProblemModal onClose={() => setShowReport(false)} />}

        </div>

      </div>

      {/* Delete Account Modal */}
      {showDeleteModal && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 backdrop-blur-sm"
          onClick={() => setShowDeleteModal(false)}
        >
          <div
            className="bg-surface rounded-2xl shadow-xl w-full max-w-md mx-4 p-6 flex flex-col border border-red-500/20"
            onClick={e => e.stopPropagation()}
          >
            <h3 className="text-xl font-bold text-on-surface mb-2">Delete Account</h3>
            <p className="text-sm text-on-surface-variant mb-4 leading-relaxed">
              This action is <span className="font-bold text-red-500">permanent and cannot be undone</span>. All of your transcripts, generated summaries, and personal data will be wiped immediately.
            </p>
            <div className="bg-red-500/10 border border-red-500/20 rounded-lg p-3 mb-6">
              <label className="block text-xs font-semibold text-red-500/90 mb-2">
                Type <span className="font-mono bg-red-500/20 px-1 py-0.5 rounded text-red-500">DELETE</span> to confirm
              </label>
              <input
                type="text"
                value={deleteConfirmText}
                onChange={e => setDeleteConfirmText(e.target.value)}
                placeholder="DELETE"
                className="w-full px-3 py-2 bg-background border border-red-500/30 rounded-md text-sm text-on-surface focus:outline-none focus:border-red-500 transition-colors"
              />
            </div>
            <div className="flex items-center gap-3 justify-end mt-2">
              <button
                onClick={() => setShowDeleteModal(false)}
                className="px-4 py-2 rounded-lg text-sm font-medium text-on-surface-variant hover:text-on-surface hover:bg-surface-container transition-all"
                disabled={isDeleting}
              >
                Cancel
              </button>
              <button
                onClick={handleDeleteAccount}
                disabled={deleteConfirmText !== 'DELETE' || isDeleting}
                className="px-5 py-2 rounded-lg text-sm font-bold bg-red-500 hover:bg-red-600 text-white disabled:opacity-50 disabled:cursor-not-allowed transition-all"
              >
                {isDeleting ? 'Deleting...' : 'Permanently Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
      {/* Avatar Crop Modal */}
      {cropFile && (
        <AvatarCropModal
          imageFile={cropFile}
          onCrop={handleCroppedUpload}
          onCancel={() => setCropFile(null)}
        />
      )}
    </div>
  );
}
