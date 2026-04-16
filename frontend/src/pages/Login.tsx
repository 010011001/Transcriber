import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { History } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import SaaSCard from '../components/SaaSCard';

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const { login } = useAuth();
  const navigate = useNavigate();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email || !password) return;
    
    setIsLoading(true);
    setError('');
    
    try {
      await login(email, password);
      navigate('/transcripts');
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Invalid credentials or login failed.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col items-center justify-center p-6">
      <SaaSCard className="w-full max-w-[420px] p-10">
        <div className="text-center mb-8">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-surface-container border border-outline flex items-center justify-center text-primary shadow-sm">
            <History size={32} className="stroke-2" />
          </div>
          <h1 className="text-2xl font-bold text-on-surface mb-1 font-display">Welcome Back</h1>
          <p className="text-sm text-on-surface-variant">Sign in to your SoundInk account</p>
        </div>

        <form onSubmit={handleSubmit} className="flex flex-col gap-5">
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Email address</label>
            <input 
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
              placeholder="you@example.com"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-semibold text-on-surface mb-2">Password</label>
            <input 
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-4 py-3 bg-surface-container-low border border-surface-container-high rounded-lg text-sm text-on-surface focus:outline-none focus:border-primary focus:ring-4 focus:ring-primary/10 transition-all"
              placeholder="••••••••"
              required
            />
          </div>
          
          {error && <div className="text-sm text-error mt-1">{error}</div>}
          
          <button 
            type="submit" 
            disabled={isLoading}
            className="w-full mt-2 px-6 py-3 font-bold text-on-primary bg-primary rounded-lg shadow-ambient hover:brightness-105 disabled:opacity-70 transition-all"
          >
            {isLoading ? 'Signing in...' : 'Sign in'}
          </button>
        </form>

        <div className="text-center mt-6 text-sm text-on-surface-variant">
          Don't have an account?{' '}
          <Link to="/register" className="text-primary font-semibold hover:underline">
            Create an account
          </Link>
        </div>
      </SaaSCard>
    </div>
  );
}
