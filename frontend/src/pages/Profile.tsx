import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { useToast } from '../contexts/ToastContext';
import { User, Edit3, Clock, Lock } from 'lucide-react';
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
              {user?.email || 'reymark.fallorina@gmail.com'}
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
                 <input type="text" disabled value={user?.email || 'reymark.fallorina@gmail.com'} className="w-full px-3 py-2 bg-background border border-outline/50 rounded-lg text-[13px] text-on-surface opacity-70 cursor-not-allowed" />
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
