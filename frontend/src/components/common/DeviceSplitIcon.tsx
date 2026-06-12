import React from 'react';
import { Smartphone, Monitor } from 'lucide-react';

export interface DeviceSplitIconProps {
  size?: number;
  className?: string;
}

export default function DeviceSplitIcon({ size = 16, className = '' }: DeviceSplitIconProps) {
  return (
    <div 
      className={`flex items-center justify-between shrink-0 border border-current/30 rounded ${className}`}
      style={{ width: size * 1.6, height: size }}
    >
      <div className="flex-1 flex items-center justify-center h-full">
        <Smartphone size={size * 0.55} strokeWidth={2.5} />
      </div>
      <div className="w-[0.5px] h-[80%] bg-current opacity-30" />
      <div className="flex-1 flex items-center justify-center h-full">
        <Monitor size={size * 0.65} strokeWidth={2.5} />
      </div>
    </div>
  );
}
