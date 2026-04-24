import React from 'react';

export default function SaaSCard({ children, className = '', ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div 
      className={`bg-surface border border-outline shadow-ambient rounded-xl p-6 transition-all duration-300 hover:-translate-y-1 hover:shadow-lg hover:border-primary/30 ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
