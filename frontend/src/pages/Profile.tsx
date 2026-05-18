import { useState, useEffect, useRef, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { parseApiError } from '../utils/errorMessages';
import { User, Edit3, Clock, Lock, ShoppingBag, Code, Loader2, Webhook } from 'lucide-react';
import { SaaSCard } from '../components';
import { api } from '../lib/api';
import AvatarCropModal from '../components/AvatarCropModal';

export default function Profile() {
  const { user, updateProfile, refreshUser } = useAuth();
  const navigate = useNavigate();
  const { showToast, showSuccess } = useToast();

  const [formData, setFormData] = useState({
    full_name: '',
    birthdate: '',
    gender: '',
    phone: ''
  });
  const [isSaving, setIsSaving] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [message, setMessage] = useState({ type: '', text: '' });
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [cropFile, setCropFile] = useState<File | null>(null);

  // API Key state
  const [apiKeyInfo, setApiKeyInfo] = useState<{
    has_key: boolean;
    prefix?: string;
    created_at?: string;
    last_used_at?: string;
  } | null>(null);
  const [generatedKey, setGeneratedKey] = useState<string | null>(null);
  const [apiKeyLoading, setApiKeyLoading] = useState(false);
  const [apiKeyCopied, setApiKeyCopied] = useState(false);

  // Webhook state
  const [webhookConfig, setWebhookConfig] = useState({
    webhook_url: '',
    webhook_transcript_enabled: false,
    webhook_live_enabled: false,
  });
  const [webhookLoading, setWebhookLoading] = useState(false);
  const [webhookSaving, setWebhookSaving] = useState(false);

  useEffect(() => {
    if (user) {
      setFormData({
        full_name: user.full_name || '',
        birthdate: user.birthdate || '',
        gender: user.gender || '',
        phone: user.phone || ''
      });
    }
  }, [user]);

  // Fetch API key info and webhook config on load
  useEffect(() => {
    const fetchApiKeyInfo = async () => {
      try {
        const res = await api.get('/auth/api-keys/info');
        setApiKeyInfo(res.data);
      } catch {
        setApiKeyInfo({ has_key: false });
      }

      // Fetch webhook config (only if user has API access)
      if (!isApiLocked) {
        try {
          const wh = await api.get('/v1/settings/webhook');
          setWebhookConfig({
            webhook_url: wh.data.webhook_url || '',
            webhook_transcript_enabled: wh.data.webhook_transcript_enabled || false,
            webhook_live_enabled: wh.data.webhook_live_enabled || false,
          });
        } catch {
          // Non-fatal — webhook config is optional
        }
      }
    };
    fetchApiKeyInfo();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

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

  const handleGenerateApiKey = async () => {
    setApiKeyLoading(true);
    setGeneratedKey(null);
    try {
      const res = await api.post('/auth/api-keys/generate');
      setGeneratedKey(res.data.key);
      setApiKeyInfo({
        has_key: true,
        prefix: res.data.prefix,
        created_at: new Date().toISOString(),
        last_used_at: undefined,
      });
    } catch (err) {
      console.error('Failed to generate API key', err);
      showToast(parseApiError(err));
    } finally {
      setApiKeyLoading(false);
    }
  };

  const handleCopyApiKey = () => {
    if (!generatedKey) return;
    navigator.clipboard.writeText(generatedKey);
    setApiKeyCopied(true);
    setTimeout(() => setApiKeyCopied(false), 2000);
  };

  const handleSaveWebhook = async () => {
    if (webhookConfig.webhook_url && !webhookConfig.webhook_url.startsWith('https://')) {
      showToast({ type: 'error', message: 'Webhook URL must start with https://' });
      return;
    }
    setWebhookSaving(true);
    try {
      await api.post('/v1/settings/webhook', webhookConfig);
      showSuccess('Webhook settings saved');
    } catch {
      showToast({ type: 'error', message: 'Failed to save webhook settings' });
    } finally {
      setWebhookSaving(false);
    }
  };

  const getPlanBadge = () => {
    if (user?.subscription_tier === 'pro') return '⭐ Pro Plan';
    if (user?.subscription_tier === 'basic') return '✦ Basic Plan';
    if (user?.subscription_tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      if (trialEnd > new Date()) return '✦ Free Trial';
    }
    return 'Free';
  };

  const getRenewsText = () => {
    if (user?.subscription_tier === 'pro' || user?.subscription_tier === 'basic') {
      return 'Renews in 12 days';
    }
    if (user?.subscription_tier === 'free' && user?.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      const now = new Date();
      if (trialEnd > now) {
        const diffDays = Math.ceil((trialEnd.getTime() - now.getTime()) / (1000 * 3600 * 24));
        return `Trial ends in ${diffDays} day${diffDays === 1 ? '' : 's'}`;
      }
    }
    return null;
  };

  const isApiLocked = useMemo(() => {
    if (!user) return true;
    const tier = user.subscription_tier;
    if (tier === 'basic' || tier === 'pro') return false;
    if (tier === 'free' && user.trial_ends_at) {
      const trialEnd = new Date(user.trial_ends_at);
      if (trialEnd > new Date()) return false; // Trial active
    }
    return true;
  }, [user]);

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
            <h2 className="text-[15px] font-bold text-on-surface">{user?.full_name || 'Reymark Fallorina'}</h2>
            <div className="text-[13px] text-on-surface-variant mt-0.5">
              {user?.email || 'REDACTED_PRIVATE_CREDENTIAL'}
            </div>
            <div className="mt-3 bg-primary/10 text-primary border border-primary/20 rounded-full px-3 py-1 text-xs font-bold inline-flex items-center gap-1">
              {getPlanBadge()}
            </div>
            <p className="text-[11px] text-on-surface-variant mt-3">
              Member since March 2025
            </p>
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
            
            <hr className="border-outline/30 my-1" />
            
            <div>
              <div className="text-[13px] font-semibold text-on-surface mb-3">Credit balance</div>
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
                    <div className="w-2 h-2 rounded-full bg-green"></div>
                    Free credits
                  </div>
                  <div className="text-[13px] font-bold text-on-surface">{user?.free_credits ?? 5}</div>
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
                    <div className="w-2 h-2 rounded-full bg-blue-500"></div>
                    Basic credits
                  </div>
                  <div className="text-[13px] font-bold text-on-surface">{user?.basic_credits ?? 0}</div>
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-[13px] text-on-surface-variant">
                    <div className="w-2 h-2 rounded-full bg-primary"></div>
                    Pro credits
                  </div>
                  <div className="text-[13px] font-bold text-on-surface">{user?.pro_credits ?? 0}</div>
                </div>
              </div>
              <p className="text-[10px] text-on-surface-variant mt-4 leading-relaxed">
                Credits used in order: Free Plan &rarr; Basic Plan &rarr; Pro Plan. Free Plan credits reset daily at 12:00 PM UTC (noon).
              </p>
            </div>
          </SaaSCard>

          {/* API Access Section */}
          <SaaSCard className="p-5">
            <div className="flex items-center gap-2 mb-4">
              <Code size={16} className="text-on-surface-variant" />
              <h3 className="text-[14px] font-semibold text-on-surface">API Access</h3>
            </div>

            {/* Free/Trial users — locked state */}
            {(isApiLocked) ? (
              <div className="rounded-xl bg-surface-container border border-outline/30 p-4 text-center">
                <Lock size={20} className="mx-auto text-on-surface-variant mb-2" />
                <p className="text-[13px] font-semibold text-on-surface">API access requires Basic or Pro</p>
                <p className="text-[11px] text-on-surface-variant mt-1 mb-3">
                  Use your API key to transcribe via HTTP requests in tools like n8n, Zapier, or your own code.
                </p>
                <button className="px-4 py-2 bg-primary text-white rounded-lg text-[12px] font-bold hover:brightness-110 transition-all">
                  Upgrade to unlock
                </button>
              </div>
            ) : (
              <>
                <p className="text-[12px] text-on-surface-variant mb-4">
                  Use your API key to transcribe via HTTP requests. Keep it secret — treat it like a password.
                </p>

                {/* Key display — shown once after generation */}
                {generatedKey && (
                  <div className="mb-4 p-3 bg-yellow-50 border border-yellow-200 rounded-xl">
                    <p className="text-[11px] font-bold text-yellow-800 mb-2">
                      ⚠️ Save this key now — it won't be shown again
                    </p>
                    <div className="flex items-center gap-2">
                      <code className="flex-1 text-[11px] bg-white border border-yellow-300 rounded-lg px-3 py-2 font-mono text-gray-800 break-all">
                        {generatedKey}
                      </code>
                      <button
                        onClick={handleCopyApiKey}
                        className="shrink-0 px-3 py-2 bg-yellow-100 hover:bg-yellow-200 text-yellow-800 rounded-lg text-[11px] font-bold transition-all"
                      >
                        {apiKeyCopied ? '✓ Copied' : 'Copy'}
                      </button>
                    </div>
                  </div>
                )}

                {/* Key info — shown when key exists but not just generated */}
                {apiKeyInfo?.has_key && !generatedKey && (
                  <div className="mb-4 p-3 bg-gray-50 border border-gray-200 rounded-xl">
                    <p className="text-xs text-gray-500 mb-2">Active key</p>
                    <code className="block text-sm font-mono text-gray-800 mb-3 truncate">
                      {apiKeyInfo.prefix}••••••••••••••••••••••
                    </code>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-400">
                      <span>Created: {apiKeyInfo.created_at
                        ? new Date(apiKeyInfo.created_at).toLocaleDateString()
                        : '—'}</span>
                      <span>Last used: {apiKeyInfo.last_used_at
                        ? new Date(apiKeyInfo.last_used_at).toLocaleDateString()
                        : 'Never'}</span>
                    </div>
                  </div>
                )}

                {/* No key yet */}
                {!apiKeyInfo?.has_key && !generatedKey && (
                  <div className="mb-4 p-3 bg-surface-container border border-outline/30 rounded-xl text-center">
                    <p className="text-[12px] text-on-surface-variant">No API key generated yet</p>
                  </div>
                )}

                {/* Action buttons */}
                <button
                  onClick={handleGenerateApiKey}
                  disabled={apiKeyLoading}
                  className="w-full py-2 bg-primary text-white rounded-lg text-[12px] font-bold hover:brightness-110 transition-all disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                >
                  {apiKeyLoading ? (
                    <><Loader2 size={14} className="animate-spin" /> Generating...</>
                  ) : apiKeyInfo?.has_key ? (
                    'Regenerate key'
                  ) : (
                    'Generate API key'
                  )}
                </button>

                {/* Quick start */}
                <div className="mt-4 p-3 bg-gray-50 rounded-xl border border-gray-200">
                  <p className="text-xs font-bold text-gray-700 mb-2">Quick start</p>
                  <pre className="text-xs text-gray-600 whitespace-pre-wrap break-all leading-relaxed">
{`curl -X POST https://yourapp.com/api/v1/transcribe/url \\
  -H "X-API-Key: sk_live_..." \\
  -H "Content-Type: application/json" \\
  -d '{"url": "https://youtube.com/watch?v=..."}'`}
                  </pre>
                </div>
              </>
            )}
          </SaaSCard>

          {/* Webhook Settings */}
          <SaaSCard className="p-5">
            <div className="flex items-center gap-2 mb-4">
              <Webhook size={16} className="text-on-surface-variant" />
              <h3 className="text-[14px] font-semibold text-on-surface">Webhook</h3>
            </div>

            {isApiLocked ? (
              <div className="text-[13px] text-on-surface-variant">
                Webhooks require a Basic or Pro plan.
              </div>
            ) : (
              <div className="space-y-4">
                <div>
                  <label className="block text-[12px] text-on-surface-variant mb-1">
                    Webhook URL
                  </label>
                  <input
                    type="url"
                    placeholder="https://your-app.com/webhook"
                    value={webhookConfig.webhook_url}
                    onChange={e => setWebhookConfig(prev => ({ ...prev, webhook_url: e.target.value }))}
                    className="w-full text-[13px] bg-surface-container border border-outline/30 rounded-lg px-3 py-2 text-on-surface placeholder:text-on-surface-variant/50 focus:outline-none focus:border-primary/60"
                  />
                </div>

                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-[13px] text-on-surface">Transcripts</p>
                      <p className="text-[11px] text-on-surface-variant">Send completed transcripts</p>
                    </div>
                    <button
                      onClick={() => setWebhookConfig(prev => ({ ...prev, webhook_transcript_enabled: !prev.webhook_transcript_enabled }))}
                      className={`relative w-10 h-5 rounded-full transition-colors ${
                        webhookConfig.webhook_transcript_enabled ? 'bg-primary' : 'bg-outline/40'
                      }`}
                    >
                      <span className={`absolute top-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${
                        webhookConfig.webhook_transcript_enabled ? 'translate-x-5' : 'translate-x-0.5'
                      }`} />
                    </button>
                  </div>

                  <div className="flex items-center justify-between">
                    <div>
                      <p className="text-[13px] text-on-surface">Live transcripts</p>
                      <p className="text-[11px] text-on-surface-variant">Send when live session stops</p>
                    </div>
                    <button
                      onClick={() => setWebhookConfig(prev => ({ ...prev, webhook_live_enabled: !prev.webhook_live_enabled }))}
                      className={`relative w-10 h-5 rounded-full transition-colors ${
                        webhookConfig.webhook_live_enabled ? 'bg-primary' : 'bg-outline/40'
                      }`}
                    >
                      <span className={`absolute top-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${
                        webhookConfig.webhook_live_enabled ? 'translate-x-5' : 'translate-x-0.5'
                      }`} />
                    </button>
                  </div>
                </div>

                <button
                  onClick={handleSaveWebhook}
                  disabled={webhookSaving}
                  className="w-full text-[13px] py-2 rounded-lg bg-primary/10 text-primary hover:bg-primary/20 transition-colors disabled:opacity-50"
                >
                  {webhookSaving ? 'Saving...' : 'Save webhook settings'}
                </button>
              </div>
            )}
          </SaaSCard>

        </div>

        {/* Right Column */}
        <div className="col-span-2 flex flex-col gap-4">
          
          {/* Personal Information */}
          <SaaSCard className="p-6">
             <h3 className="font-semibold text-on-surface mb-5 flex items-center gap-2 text-[15px]">
               <Clock size={16} className="text-on-surface-variant" /> Personal information
             </h3>
             
             <div className="grid grid-cols-2 gap-4 mb-5">
               <div>
                 <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Full Name</label>
                 <input name="full_name" type="text" value={formData.full_name} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
               </div>
               <div>
                 <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Email Address</label>
                 <input type="text" disabled value={user?.email || 'REDACTED_PRIVATE_CREDENTIAL'} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface opacity-70 cursor-not-allowed" />
               </div>
               <div>
                  <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Birthdate</label>
                  <input name="birthdate" type="date" value={formData.birthdate || '1993-10-19'} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                </div>
               <div>
                 <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Gender</label>
                 <select name="gender" value={formData.gender || 'male'} onChange={handleInputChange} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors capitalize appearance-none">
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                    <option value="">Not specified</option>
                 </select>
               </div>
               <div className="col-span-2">
                 <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Phone (Optional)</label>
                 <input name="phone" type="text" value={formData.phone} onChange={handleInputChange} placeholder="+1 (555) 000-0000" className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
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
          </SaaSCard>

          {/* Change Password */}
          <SaaSCard className="p-6">
             <h3 className="font-semibold text-on-surface mb-5 flex items-center gap-2 text-[15px]">
               <Lock size={16} className="text-on-surface-variant" /> Change password
             </h3>
             
             <div className="flex flex-col gap-4 mb-5">
               <div>
                 <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Current Password</label>
                 <input type="password" placeholder="••••••••" autoComplete="current-password" className="w-full max-w-sm px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
               </div>
               <div className="grid grid-cols-2 gap-4 max-w-sm">
                 <div>
                   <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">New Password</label>
                   <input type="password" placeholder="••••••••" autoComplete="new-password" className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                 </div>
                 <div>
                   <label className="block text-[10px] font-bold text-on-surface-variant mb-1.5 uppercase tracking-wider">Confirm Password</label>
                   <input type="password" placeholder="••••••••" autoComplete="new-password" className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface focus:outline-none focus:border-primary transition-colors" />
                 </div>
               </div>
             </div>
             
             <button className="px-5 py-2 bg-surface-container border border-outline/50 hover:bg-surface-container-high text-on-surface text-[13px] font-semibold rounded-lg transition-all">
               Update password
             </button>
          </SaaSCard>

          {/* Danger Zone */}
          <div className="border border-red-500/30 bg-red-500/5 rounded-2xl p-6">
             <h3 className="font-semibold text-red-500 mb-2 text-[15px]">
               Danger zone
             </h3>
             <p className="text-[12px] text-on-surface-variant mb-5 leading-relaxed max-w-sm">
               Permanently delete your account and all associated data. This action cannot be undone.
             </p>
             <button className="px-5 py-2 bg-transparent border border-red-500/50 hover:bg-red-500/10 text-on-surface text-[13px] font-semibold rounded-lg transition-all">
               Delete account
             </button>
          </div>

        </div>

      </div>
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
