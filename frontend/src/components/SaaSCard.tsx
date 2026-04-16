import React from 'react';

export default function SaaSCard({ children, className = '', ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div 
      className={`bg-surface border border-outline shadow-ambient rounded-xl p-6 ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
