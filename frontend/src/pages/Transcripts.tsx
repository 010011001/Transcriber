import { useState, useEffect } from 'react';
import { Layers, FileText, Trash2, Search, Loader2, Activity } from 'lucide-react';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import SaaSCard from '../components/SaaSCard';

interface Task {
  id: string;
  status: string;
}

export default function Transcripts() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [recentTasks, setRecentTasks] = useState<any[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  
  // Pagination
  const [skip, setSkip] = useState(0);
  const limit = 25;
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);

  const fetchStatus = async (isLoadMore = false, currentSkip = 0) => {
    try {
      if (isLoadMore) setLoadingMore(true);
      
      const requests = [api.get(`/api/recent?limit=${limit}&skip=${currentSkip}`)];
      if (!isLoadMore) requests.push(api.get('/dashboard-stats'));
      
      const [recentRes, statsRes] = await Promise.all(requests);
      
      if (recentRes.data.tasks) {
        if (isLoadMore) {
          setRecentTasks(prev => [...prev, ...recentRes.data.tasks]);
        } else {
          setRecentTasks(recentRes.data.tasks);
        }
        setHasMore(recentRes.data.tasks.length === limit);
      }
      
      if (statsRes?.data?.active_tasks) {
        setTasks(statsRes.data.active_tasks);
      }
    } catch (e) {
      console.error("Transcripts poll failed", e);
    } finally {
      if (isLoadMore) setLoadingMore(false);
    }
  };

  useEffect(() => {
    fetchStatus(false, 0);
    const interval = setInterval(() => fetchStatus(false, 0), 5000);
    return () => clearInterval(interval);
  }, []);

  const handleLoadMore = () => {
    const nextSkip = skip + limit;
    setSkip(nextSkip);
    fetchStatus(true, nextSkip);
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm("Are you sure you want to delete this transcript? This cannot be undone.")) return;
    try {
      await api.delete(`/api/transcripts/${id}`);
      setRecentTasks(prev => prev.filter(t => (t.task_id || t.id) !== id));
    } catch (err) {
      alert("Failed to delete transcript");
    }
  };

  const timeAgo = (val: string | number) => {
    if (!val || val === '--') return '--';
    try {
      const now = new Date();
      let date: Date;
      
      // Determine if val is a Unix timestamp (float/int string)
      if (!isNaN(Number(val))) {
        date = new Date(Number(val) * 1000);
      } else {
        // Parse SQL string like "YYYY-MM-DD HH:MM:SS"
        date = new Date(String(val).replace(' ', 'T'));
      }
      
      if (isNaN(date.getTime())) return String(val); // fallback 
      
      const secondsObj = Math.floor((now.getTime() - date.getTime()) / 1000);
      
      let interval = secondsObj / 31536000;
      if (interval >= 1) return Math.floor(interval) + " years ago";
      interval = secondsObj / 2592000;
      if (interval >= 1) return Math.floor(interval) + " months ago";
      interval = secondsObj / 86400;
      if (interval >= 1) return Math.floor(interval) + " days ago";
      interval = secondsObj / 3600;
      if (interval >= 1) return Math.floor(interval) + " hours ago";
      interval = secondsObj / 60;
      if (interval >= 1) return Math.floor(interval) + " mins ago";
      return "Just now";
    } catch {
      return String(val);
    }
  };

  const filteredTasks = recentTasks.filter(task => {
    const name = task.source_name || task.filename || '';
    return name.toLowerCase().includes(searchQuery.toLowerCase());
  });

  return (
    <div className="w-full max-w-[1200px] mx-auto px-6 py-8 flex flex-col">
      <div className="flex items-center gap-3 mb-8">
        <Layers className="text-primary" size={28} />
        <h1 className="text-3xl font-bold font-display text-on-surface">My Transcripts</h1>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
        <div className="col-span-2 flex flex-col gap-8">
          
          {tasks.length > 0 && (
            <SaaSCard>
              <h3 className="text-lg font-bold font-display text-on-surface mb-4">Actively Transcribing</h3>
              <div className="flex flex-col gap-3">
                {tasks.map(task => (
                  <div key={task.id} className="p-4 border border-outline rounded-lg flex items-center justify-between">
                    <div className="font-mono text-sm text-on-surface">{task.id?.substring(0,8) || 'Task'}...</div>
                    <div className="flex items-center gap-2">
                       <span className="relative flex h-3 w-3">
                         <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-secondary opacity-75"></span>
                         <span className="relative inline-flex rounded-full h-3 w-3 bg-secondary"></span>
                       </span>
                       <div className="px-2 py-1 text-xs font-bold rounded-full bg-secondary-container text-on-secondary-container">
                         {task.status.toUpperCase()}
                       </div>
                    </div>
                  </div>
                ))}
              </div>
            </SaaSCard>
          )}

          <SaaSCard>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-4">
              <h3 className="text-lg font-bold font-display text-on-surface">Transcription History</h3>
              <div className="relative">
                <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant" />
                <input 
                  type="text" 
                  placeholder="Search files..." 
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full sm:w-64 pl-9 pr-4 py-2 bg-surface text-sm border border-outline rounded-lg focus:outline-none focus:border-primary transition-colors text-on-surface"
                />
              </div>
            </div>

            {filteredTasks.length === 0 ? (
              <div className="py-8 text-center text-on-surface-variant border border-dashed border-outline rounded-lg">
                {searchQuery ? 'No transcripts match your search.' : 'No recent transcriptions found.'}
              </div>
            ) : (
              <div className="flex flex-col gap-3 max-h-[600px] overflow-y-auto pr-2">
                {filteredTasks.map((task: any) => {
                  const taskId = task.task_id || task.id;
                  return (
                    <div key={taskId} className="group p-4 border border-outline rounded-lg flex items-center justify-between hover:border-primary/30 transition-colors shrink-0">
                       <div className="flex-1 min-w-0 pr-4">
                          <div className="font-semibold text-on-surface truncate">{task.source_name || task.filename || 'Unknown File'}</div>
                          <div className="text-xs text-on-surface-variant mt-1 flex items-center gap-2">
                             <span>Time: {task.duration || '--'}</span>
                             <span>•</span>
                             <span>{timeAgo(task.time)}</span>
                             {task.status === 'failed' && (
                               <>
                                 <span>•</span>
                                 <span className="text-error font-bold">FAILED</span>
                               </>
                             )}
                          </div>
                       </div>
                       <div className="flex items-center gap-3 shrink-0">
                          {task.status === 'completed' && (
                            <Link to={`/transcript/${taskId}`} className="px-3 py-1.5 bg-primary/10 text-primary text-xs font-bold rounded-md hover:bg-primary/20 transition-colors">
                              View Details
                            </Link>
                          )}
                          <button 
                            onClick={() => handleDelete(taskId)}
                            className="p-1.5 text-on-surface-variant hover:text-error hover:bg-error/10 rounded-md transition-colors opacity-0 group-hover:opacity-100 focus:opacity-100"
                            title="Delete Transcript">
                             <Trash2 size={16} />
                          </button>
                       </div>
                    </div>
                  );
                })}
                
                {hasMore && !searchQuery && (
                  <button 
                    onClick={handleLoadMore}
                    disabled={loadingMore}
                    className="w-full py-3 mt-2 border border-outline border-dashed rounded-lg text-sm font-semibold text-on-surface-variant hover:text-primary hover:border-primary/50 transition-colors flex items-center justify-center gap-2"
                  >
                    {loadingMore ? <><Loader2 size={16} className="animate-spin" /> Loading...</> : 'Load More Results'}
                  </button>
                )}
              </div>
            )}
          </SaaSCard>
        </div>

        <div className="col-span-1 flex flex-col gap-6">
          <SaaSCard>
             <h3 className="font-bold text-on-surface mb-5 flex items-center gap-2"><Activity size={18} className="text-primary" /> Monthly Usage</h3>
             
             <div className="mb-5">
               <div className="flex justify-between items-end mb-2">
                 <span className="text-sm font-semibold text-on-surface-variant">Audio Minutes</span>
                 <span className="text-sm font-bold text-on-surface">145 / 500</span>
               </div>
               <div className="w-full h-2 rounded-full bg-surface-container overflow-hidden">
                 <div className="h-full bg-primary rounded-full transition-all" style={{ width: '29%' }}></div>
               </div>
             </div>

             <div className="mb-5">
               <div className="flex justify-between items-end mb-2">
                 <span className="text-sm font-semibold text-on-surface-variant">AI Synthesis Actions</span>
                 <span className="text-sm font-bold text-on-surface">45 / 200</span>
               </div>
               <div className="w-full h-2 rounded-full bg-surface-container overflow-hidden">
                 <div className="h-full bg-secondary rounded-full transition-all" style={{ width: '22%' }}></div>
               </div>
             </div>
             
             <div className="pt-4 border-t border-outline flex justify-between items-center">
               <span className="text-xs font-bold text-on-surface-variant uppercase tracking-wider">Pro Tier</span>
               <span className="text-xs font-semibold text-primary/80">Resets in 12 days</span>
             </div>
          </SaaSCard>

          <SaaSCard className="bg-primary/5 border-primary/20">
            <div className="w-12 h-12 rounded-xl bg-primary flex items-center justify-center text-on-primary shadow-glow mb-4">
              <FileText size={24} />
            </div>
            <h3 className="text-lg font-bold text-on-surface mb-2">SoundInk Studio</h3>
            <p className="text-sm text-on-surface-variant mb-4">
              Click on a completed transcript to open the studio. From there, you can view the text and use On-Demand AI cards to generate summaries, extract action items, or clean the translation.
            </p>
          </SaaSCard>
        </div>
      </div>
    </div>
  );
}
