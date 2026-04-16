import { useAuth } from '../contexts/AuthContext';
import { User, Settings, Database, HardDrive, Edit3 } from 'lucide-react';
import SaaSCard from '../components/SaaSCard';

export default function Profile() {
  const { user } = useAuth();

  const handleProfileUpdate = () => {
    alert("Profile picture uploads requires an active S3 bucket connection.");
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
            <div 
              onClick={handleProfileUpdate}
              className="w-24 h-24 rounded-full bg-signature-gradient flex items-center justify-center text-on-primary text-3xl font-bold shadow-glow mb-4 relative group cursor-pointer transition-transform hover:scale-105 hover:ring-4 hover:ring-primary/20"
            >
              {user?.initials || 'U'}
              <div className="absolute inset-0 bg-black/40 rounded-full opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                <Edit3 size={20} className="text-white" />
              </div>
            </div>
            <h2 className="text-xl font-bold text-on-surface">{user?.full_name || user?.email || 'User'}</h2>
            <div className="text-sm font-semibold text-on-surface-variant flex items-center gap-2 mt-2 px-3 py-1 bg-surface-container-low rounded-full">
              {user?.email}
            </div>
            <div className="inline-flex items-center gap-1 mt-4 px-3 py-1 bg-green-bg text-green border border-green-border rounded-full text-xs font-bold uppercase ring-1 ring-green/20">
              Pro Tier
            </div>
          </SaaSCard>


        </div>

        {/* Right Column */}
        <div className="col-span-2 flex flex-col gap-6">
          <SaaSCard>
             <h3 className="font-bold text-on-surface mb-6 flex items-center gap-2 text-lg"><User size={20} className="text-primary" /> Personal Information</h3>
             
             <div className="grid grid-cols-2 gap-4 mb-6">
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Full Name</label>
                 <input type="text" disabled value={user?.full_name || ''} className="w-full px-3 py-2 bg-surface-container-lowest border border-outline rounded-md text-sm text-on-surface cursor-not-allowed opacity-80" />
               </div>
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Email Address</label>
                 <input type="text" disabled value={user?.email || ''} className="w-full px-3 py-2 bg-surface-container-lowest border border-outline rounded-md text-sm text-on-surface cursor-not-allowed opacity-80" />
               </div>
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Birthdate</label>
                 <input type="text" disabled value={user?.birthdate || 'Not specified'} className="w-full px-3 py-2 bg-surface-container-lowest border border-outline rounded-md text-sm text-on-surface cursor-not-allowed opacity-80" />
               </div>
               <div>
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Gender</label>
                 <input type="text" disabled value={user?.gender || 'Not specified'} className="w-full px-3 py-2 bg-surface-container-lowest border border-outline rounded-md text-sm text-on-surface cursor-not-allowed opacity-80" />
               </div>
               <div className="col-span-2">
                 <label className="block text-xs font-semibold text-on-surface-variant mb-1 uppercase tracking-wider">Phone (Optional)</label>
                 <input type="text" placeholder="+1 (555) 000-0000" className="w-full px-3 py-2 bg-surface border border-outline rounded-md text-sm text-on-surface focus:outline-none focus:border-primary transition-colors" />
               </div>
             </div>
             
             <button className="px-4 py-2 bg-primary text-on-primary text-sm font-bold rounded-lg shadow-ambient hover:brightness-105 transition-all">Save Changes</button>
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
    </div>
  );
}
