import { useState, useEffect, useRef } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { User, Settings, HardDrive, Edit3 } from 'lucide-react';
import { SaaSCard } from '../components';
import { api } from '../lib/api';
import AvatarCropModal from '../components/AvatarCropModal';

export default function Profile() {
  const { user, updateProfile, refreshUser } = useAuth();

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

    // Validate client-side
    const allowedTypes = ['image/jpeg', 'image/png', 'image/webp'];
    if (!allowedTypes.includes(file.type)) {
      setMessage({ type: 'error', text: 'Only JPEG, PNG, or WebP images are allowed.' });
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setMessage({ type: 'error', text: 'Image must be under 2MB.' });
      return;
    }

    // Open crop modal
    setCropFile(file);
    // Reset file input so the same file can be re-selected later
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

      // Refresh user data to get the new avatar_url
      if (refreshUser) await refreshUser();
      setMessage({ type: 'success', text: 'Avatar updated!' });
    } catch (err: any) {
      setMessage({ type: 'error', text: err.response?.data?.detail || 'Failed to upload avatar.' });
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
    } catch (err: any) {
      setMessage({ type: 'error', text: err.response?.data?.detail || 'Failed to update profile.' });
    } finally {
      setIsSaving(false);
    }
  };



  return (
    <div className="w-full max-w-[1000px] mx-auto px-6 py-8 flex flex-col gap-6">
      <div className="flex items-center gap-3 mb-2">
        <Settings className="text-primary" size={28} />
        <h1 className="text-3xl font-bold font-display text-on-surface">Settings & Profile</h1>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        
        {/* Left Column */}
        <div className="col-span-1 flex flex-col gap-6">
          <SaaSCard className="flex flex-col items-center text-center p-8">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={handleFileSelected}
            />
            <div 
              className={`w-24 h-24 rounded-full bg-signature-gradient flex items-center justify-center text-on-primary text-3xl font-bold shadow-glow mb-4 relative group cursor-pointer transition-transform hover:scale-105 hover:ring-4 hover:ring-primary/20 overflow-hidden ${isUploading ? 'opacity-60 pointer-events-none' : ''}`}
              onClick={handleAvatarClick}
            >
              {user?.avatar_url ? (
                <img src={user.avatar_url} alt="Avatar" className="w-full h-full object-cover" />
              ) : (
                user?.initials || 'U'
              )}
              <div className="absolute inset-0 bg-black/40 rounded-full opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                {isUploading ? (
                  <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
                ) : (
                  <Edit3 size={20} className="text-white" />
                )}
              </div>
            </div>
            <h2 className="text-xl font-bold text-on-surface">{user?.full_name || user?.email || 'User'}</h2>
            <div className="text-sm font-semibold text-on-surface-variant flex items-center gap-2 mt-2 px-3 py-1 bg-surface-container-low rounded-full">
              {user?.email}
            </div>
            <div className="inline-flex items-center gap-1 mt-4 px-3 py-1 bg-green-bg text-green border border-green-border rounded-full text-xs font-bold uppercase ring-1 ring-green/20">
              {user?.subscription_tier === 'free' ? 'Free Tier' : user?.subscription_tier || 'Free Tier'}
            </div>
          </SaaSCard>

          {/* Credit Breakdown Card */}
          <SaaSCard className="p-6">
            <h3 className="text-sm font-bold text-on-surface-variant uppercase tracking-wider mb-4 flex items-center gap-2">
              <span>⚡</span> Credit Balance
            </h3>
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium text-on-surface-variant flex items-center gap-2">🟢 Free Credits</span>
                <span className="text-sm font-bold text-on-surface">{user?.free_credits ?? 0}</span>
              </div>
              <div className="w-full h-1.5 bg-surface-container rounded-full overflow-hidden">
                <div className="h-full bg-green rounded-full transition-all" style={{width: `${Math.min(((user?.free_credits ?? 0) / 5) * 100, 100)}%`}}></div>
              </div>

              <div className="flex items-center justify-between mt-2">
                <span className="text-sm font-medium text-on-surface-variant flex items-center gap-2">🔵 Basic Credits</span>
                <span className="text-sm font-bold text-on-surface">{user?.basic_credits ?? 0}</span>
              </div>
              <div className="w-full h-1.5 bg-surface-container rounded-full overflow-hidden">
                <div className="h-full bg-blue-500 rounded-full transition-all" style={{width: `${Math.min(((user?.basic_credits ?? 0) / 100) * 100, 100)}%`}}></div>
              </div>

              <div className="flex items-center justify-between mt-2">
                <span className="text-sm font-medium text-on-surface-variant flex items-center gap-2">⭐ Pro Credits</span>
                <span className="text-sm font-bold text-on-surface">{user?.pro_credits ?? 0}</span>
              </div>
              <div className="w-full h-1.5 bg-surface-container rounded-full overflow-hidden">
                <div className="h-full bg-amber-500 rounded-full transition-all" style={{width: `${Math.min(((user?.pro_credits ?? 0) / 250) * 100, 100)}%`}}></div>
              </div>
            </div>
            <p className="text-xs text-on-surface-variant mt-4 pt-3 border-t border-outline/30">
              Credits are consumed in order: Free → Basic → Pro. Free credits reset daily at 12 AM UTC.
            </p>
          </SaaSCard>

        </div>

        {/* Right Column */}
        <div className="col-span-2 flex flex-col gap-6">
          <SaaSCard>
             <h3 className="font-bold text-on-surface mb-6 flex items-center gap-2 text-lg"><User size={20} className="text-primary" /> Personal Information</h3>
             
             <div className="grid grid-cols-2 gap-4 mb-6">
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Full Name</label>
                 <input name="full_name" type="text" value={formData.full_name} onChange={handleInputChange} className="w-full px-3 py-2 bg-surface border border-outline rounded-md text-sm text-on-surface focus:outline-none focus:border-primary transition-colors" />
               </div>
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Email Address</label>
                 <input type="text" disabled value={user?.email || ''} className="w-full px-3 py-2 bg-surface-container-lowest border border-outline rounded-md text-sm text-on-surface cursor-not-allowed opacity-80" />
               </div>
               <div>
                  <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Birthdate</label>
                  <input name="birthdate" type="date" value={formData.birthdate} onChange={handleInputChange} className="w-full px-3 py-2 bg-surface border border-outline rounded-md text-sm text-on-surface focus:outline-none focus:border-primary transition-colors" />
                </div>
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Gender</label>
                 <select name="gender" value={formData.gender} onChange={handleInputChange} className="w-full px-3 py-2 bg-surface border border-outline rounded-md text-sm text-on-surface focus:outline-none focus:border-primary transition-colors capitalize">
                    <option value="">Not specified</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                 </select>
               </div>
               <div className="col-span-2">
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Phone (Optional)</label>
                 <input name="phone" type="text" value={formData.phone} onChange={handleInputChange} placeholder="+1 (555) 000-0000" className="w-full px-3 py-2 bg-surface border border-outline rounded-md text-sm text-on-surface focus:outline-none focus:border-primary transition-colors" />
               </div>
             </div>
             
             {message.text && (
               <div className={`mb-4 px-4 py-2 rounded-md text-sm font-semibold ${message.type === 'success' ? 'bg-green-bg text-green border border-green-border' : 'bg-red-50 text-red-600 border border-red-200'}`}>
                 {message.text}
               </div>
             )}
             <button onClick={handleProfileUpdate} disabled={isSaving} className="px-4 py-2 bg-primary text-on-primary text-sm font-bold rounded-lg shadow-ambient hover:brightness-105 transition-all disabled:opacity-50">
               {isSaving ? 'Saving...' : 'Save Changes'}
             </button>
          </SaaSCard>

          <SaaSCard className="border-t-4 border-t-secondary">
             <h3 className="font-bold text-on-surface mb-4 flex items-center gap-2 text-lg"><HardDrive size={20} className="text-secondary" /> Data Usage Limits</h3>
             
             <div className="mb-4">
               <div className="flex justify-between text-sm mb-1 font-semibold text-on-surface">
                 <span>Audio Processed Today</span>
                 <span>45m / 120m</span>
               </div>
               <div className="h-2 w-full bg-surface-container rounded-full overflow-hidden">
                 <div className="h-full bg-secondary" style={{ width: '37%' }}></div>
               </div>
             </div>

             <div>
               <div className="flex justify-between text-sm mb-1 font-semibold text-on-surface">
                 <span>Total Storage Used</span>
                 <span>1.2 GB / 10 GB</span>
               </div>
               <div className="h-2 w-full bg-surface-container rounded-full overflow-hidden">
                 <div className="h-full bg-primary" style={{ width: '12%' }}></div>
               </div>
             </div>
          </SaaSCard>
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
