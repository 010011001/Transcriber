import 'react';
import { Link } from 'react-router-dom';

interface LogoProps {
  className?: string;
  linkTo?: string;
  onClick?: () => void;
  hideTextOnMobile?: boolean;
}

export function LogoIcon({ className = "w-7 h-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" className={`shrink-0 ${className}`}>
      {/* Outer Left */}
      <rect x="2" y="10" width="4" height="8" rx="2" className="fill-primary/80" />
      {/* Inner Left */}
      <rect x="8" y="6" width="4" height="16" rx="2" className="fill-primary/80" />
      
      {/* Middle Pill */}
      <rect x="14" y="2" width="4" height="20" rx="2" className="fill-current" />
      {/* Pin Line */}
      <rect x="15.5" y="22" width="1" height="5" className="fill-current" />
      {/* Pin Drop */}
      <circle cx="16" cy="28" r="2.5" className="fill-current" />

      {/* Inner Right */}
      <rect x="20" y="6" width="4" height="16" rx="2" className="fill-primary/80" />
      {/* Outer Right */}
      <rect x="26" y="10" width="4" height="8" rx="2" className="fill-primary/80" />
    </svg>
  );
}

export function Logo({ className = '', linkTo = '/', onClick, hideTextOnMobile = false }: LogoProps) {
  const content = (
    <div className={`flex items-center gap-2 ${className}`}>
      <LogoIcon className="w-7 h-7" />

      <span className={`text-xl font-bold font-display tracking-tight text-inherit ${hideTextOnMobile ? 'hidden sm:block' : ''}`}>
        Sound<span className="text-primary brightness-125">Inked</span>
      </span>
    </div>
  );

  if (linkTo) {
    return (
      <Link to={linkTo} onClick={onClick} className="no-underline">
        {content}
      </Link>
    );
  }

  return <div onClick={onClick} className="cursor-pointer">{content}</div>;
}
