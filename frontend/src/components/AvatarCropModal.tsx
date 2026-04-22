import { useState, useRef, useCallback, useEffect } from 'react';
import { Minus, Plus, X } from 'lucide-react';

interface AvatarCropModalProps {
  imageFile: File;
  onCrop: (croppedBlob: Blob) => void;
  onCancel: () => void;
}

export default function AvatarCropModal({ imageFile, onCrop, onCancel }: AvatarCropModalProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const previewRef = useRef<HTMLCanvasElement>(null);
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const [scale, setScale] = useState(1);
  const [minScale, setMinScale] = useState(0.1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const [offsetStart, setOffsetStart] = useState({ x: 0, y: 0 });

  const CROP_AREA = 320;       // Main crop area size
  const CIRCLE_RADIUS = 140;   // Circle radius inside crop area
  const PREVIEW_SIZE = 120;    // Small preview circle
  const OUTPUT_SIZE = 400;     // Final export size

  // Load image
  useEffect(() => {
    const img = new Image();
    img.onload = () => {
      setImage(img);
      // Set scale so shorter side fills the circle diameter
      const diameter = CIRCLE_RADIUS * 2;
      const fitScale = diameter / Math.min(img.width, img.height);
      setMinScale(fitScale * 0.5);
      setScale(fitScale);
      setOffset({
        x: (CROP_AREA - img.width * fitScale) / 2,
        y: (CROP_AREA - img.height * fitScale) / 2,
      });
    };
    img.src = URL.createObjectURL(imageFile);
    return () => URL.revokeObjectURL(img.src);
  }, [imageFile]);

  // Draw main canvas + preview
  useEffect(() => {
    if (!image) return;

    // --- Main crop area ---
    const canvas = canvasRef.current;
    if (canvas) {
      const ctx = canvas.getContext('2d');
      if (ctx) {
        canvas.width = CROP_AREA;
        canvas.height = CROP_AREA;

        // Draw checkerboard background
        ctx.fillStyle = '#1a1a2e';
        ctx.fillRect(0, 0, CROP_AREA, CROP_AREA);

        // Draw image
        ctx.drawImage(
          image,
          offset.x, offset.y,
          image.width * scale,
          image.height * scale
        );

        // Draw dark overlay everywhere EXCEPT the circle
        ctx.fillStyle = 'rgba(0, 0, 0, 0.55)';
        // Fill entire area
        ctx.fillRect(0, 0, CROP_AREA, CROP_AREA);
        // Cut out the circle
        ctx.save();
        ctx.globalCompositeOperation = 'destination-out';
        ctx.beginPath();
        ctx.arc(CROP_AREA / 2, CROP_AREA / 2, CIRCLE_RADIUS, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // Redraw image inside circle only (on top, clipped)
        ctx.save();
        ctx.beginPath();
        ctx.arc(CROP_AREA / 2, CROP_AREA / 2, CIRCLE_RADIUS, 0, Math.PI * 2);
        ctx.clip();
        ctx.drawImage(
          image,
          offset.x, offset.y,
          image.width * scale,
          image.height * scale
        );
        ctx.restore();

        // Draw circle border
        ctx.beginPath();
        ctx.arc(CROP_AREA / 2, CROP_AREA / 2, CIRCLE_RADIUS, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
        ctx.lineWidth = 1.5;
        ctx.stroke();

        // Draw corner resize handles (decorative, Zoom-style)
        const handleSize = 12;
        const cx = CROP_AREA / 2;
        const cy = CROP_AREA / 2;
        const r = CIRCLE_RADIUS;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.6)';
        ctx.lineWidth = 2;
        // Top-left
        drawCorner(ctx, cx - r * 0.707, cy - r * 0.707, handleSize, 'tl');
        // Top-right
        drawCorner(ctx, cx + r * 0.707, cy - r * 0.707, handleSize, 'tr');
        // Bottom-left
        drawCorner(ctx, cx - r * 0.707, cy + r * 0.707, handleSize, 'bl');
        // Bottom-right
        drawCorner(ctx, cx + r * 0.707, cy + r * 0.707, handleSize, 'br');
        // Mid handles
        drawMidHandle(ctx, cx - r, cy, handleSize, 'left');
        drawMidHandle(ctx, cx + r, cy, handleSize, 'right');
        drawMidHandle(ctx, cx, cy - r, handleSize, 'top');
        drawMidHandle(ctx, cx, cy + r, handleSize, 'bottom');
      }
    }

    // --- Preview circle ---
    const preview = previewRef.current;
    if (preview) {
      const pctx = preview.getContext('2d');
      if (pctx) {
        preview.width = PREVIEW_SIZE;
        preview.height = PREVIEW_SIZE;

        pctx.clearRect(0, 0, PREVIEW_SIZE, PREVIEW_SIZE);

        // Scale from crop circle to preview
        const ratio = PREVIEW_SIZE / (CIRCLE_RADIUS * 2);

        pctx.save();
        pctx.beginPath();
        pctx.arc(PREVIEW_SIZE / 2, PREVIEW_SIZE / 2, PREVIEW_SIZE / 2, 0, Math.PI * 2);
        pctx.clip();

        // Map image position relative to circle center
        const circleLeft = CROP_AREA / 2 - CIRCLE_RADIUS;
        const circleTop = CROP_AREA / 2 - CIRCLE_RADIUS;
        pctx.drawImage(
          image,
          (offset.x - circleLeft) * ratio,
          (offset.y - circleTop) * ratio,
          image.width * scale * ratio,
          image.height * scale * ratio
        );
        pctx.restore();

        // Border
        pctx.beginPath();
        pctx.arc(PREVIEW_SIZE / 2, PREVIEW_SIZE / 2, PREVIEW_SIZE / 2 - 1, 0, Math.PI * 2);
        pctx.strokeStyle = 'rgba(200, 200, 200, 0.3)';
        pctx.lineWidth = 1;
        pctx.stroke();
      }
    }
  }, [image, scale, offset]);

  function drawCorner(ctx: CanvasRenderingContext2D, x: number, y: number, size: number, pos: string) {
    ctx.beginPath();
    if (pos === 'tl') {
      ctx.moveTo(x - size, y); ctx.lineTo(x, y); ctx.lineTo(x, y - size);
    } else if (pos === 'tr') {
      ctx.moveTo(x + size, y); ctx.lineTo(x, y); ctx.lineTo(x, y - size);
    } else if (pos === 'bl') {
      ctx.moveTo(x - size, y); ctx.lineTo(x, y); ctx.lineTo(x, y + size);
    } else if (pos === 'br') {
      ctx.moveTo(x + size, y); ctx.lineTo(x, y); ctx.lineTo(x, y + size);
    }
    ctx.stroke();
  }

  function drawMidHandle(ctx: CanvasRenderingContext2D, x: number, y: number, size: number, pos: string) {
    const half = size * 0.4;
    ctx.beginPath();
    if (pos === 'left' || pos === 'right') {
      ctx.moveTo(x, y - half);
      ctx.lineTo(x, y + half);
    } else {
      ctx.moveTo(x - half, y);
      ctx.lineTo(x + half, y);
    }
    ctx.stroke();
  }

  // Drag handlers
  const handlePointerDown = useCallback((e: React.PointerEvent) => {
    setIsDragging(true);
    setDragStart({ x: e.clientX, y: e.clientY });
    setOffsetStart({ ...offset });
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  }, [offset]);

  const handlePointerMove = useCallback((e: React.PointerEvent) => {
    if (!isDragging) return;
    setOffset({
      x: offsetStart.x + (e.clientX - dragStart.x),
      y: offsetStart.y + (e.clientY - dragStart.y),
    });
  }, [isDragging, dragStart, offsetStart]);

  const handlePointerUp = useCallback(() => {
    setIsDragging(false);
  }, []);

  const handleWheel = useCallback((e: React.WheelEvent) => {
    e.preventDefault();
    const delta = e.deltaY > 0 ? -0.03 : 0.03;
    setScale(prev => Math.max(minScale, Math.min(5, prev + delta)));
  }, [minScale]);

  const handleSliderChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setScale(Number(e.target.value));
  };

  // Change image
  const handleChangeImage = () => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/jpeg,image/png,image/webp';
    input.onchange = (e) => {
      const file = (e.target as HTMLInputElement).files?.[0];
      if (file) {
        // Re-trigger by creating a new File and forcing state update
        const img = new Image();
        img.onload = () => {
          setImage(img);
          const diameter = CIRCLE_RADIUS * 2;
          const fitScale = diameter / Math.min(img.width, img.height);
          setMinScale(fitScale * 0.5);
          setScale(fitScale);
          setOffset({
            x: (CROP_AREA - img.width * fitScale) / 2,
            y: (CROP_AREA - img.height * fitScale) / 2,
          });
        };
        img.src = URL.createObjectURL(file);
      }
    };
    input.click();
  };

  // Crop and export
  const handleSave = () => {
    if (!image) return;

    const outputCanvas = document.createElement('canvas');
    outputCanvas.width = OUTPUT_SIZE;
    outputCanvas.height = OUTPUT_SIZE;
    const ctx = outputCanvas.getContext('2d');
    if (!ctx) return;

    const ratio = OUTPUT_SIZE / (CIRCLE_RADIUS * 2);
    const circleLeft = CROP_AREA / 2 - CIRCLE_RADIUS;
    const circleTop = CROP_AREA / 2 - CIRCLE_RADIUS;

    // Clip to circle
    ctx.beginPath();
    ctx.arc(OUTPUT_SIZE / 2, OUTPUT_SIZE / 2, OUTPUT_SIZE / 2, 0, Math.PI * 2);
    ctx.clip();

    ctx.drawImage(
      image,
      (offset.x - circleLeft) * ratio,
      (offset.y - circleTop) * ratio,
      image.width * scale * ratio,
      image.height * scale * ratio
    );

    outputCanvas.toBlob(
      (blob) => { if (blob) onCrop(blob); },
      'image/png',
      0.92
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onCancel}>
      <div
        className="bg-white dark:bg-[#232336] rounded-xl shadow-2xl flex flex-col max-w-[600px] w-full mx-4"
        onClick={(e) => e.stopPropagation()}
        style={{ animation: 'cropFadeIn 0.2s ease-out' }}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-white/10">
          <h3 className="text-base font-semibold text-gray-900 dark:text-white">Change profile picture</h3>
          <button
            onClick={onCancel}
            className="p-1.5 rounded-md hover:bg-gray-100 dark:hover:bg-white/10 transition-colors text-gray-500 dark:text-gray-400"
          >
            <X size={18} />
          </button>
        </div>

        {/* Subtitle */}
        <p className="px-6 pt-3 text-xs text-gray-500 dark:text-gray-400">
          Please select a jpg/jpeg, gif or png image file with size smaller than <span className="text-blue-500 font-medium">2M</span> to upload and crop an image to be your profile picture.
        </p>

        {/* Content area */}
        <div className="flex items-start gap-6 px-6 py-5">
          {/* Main crop area */}
          <div
            className="relative flex-shrink-0 cursor-grab active:cursor-grabbing select-none"
            style={{
              width: CROP_AREA,
              height: CROP_AREA,
              background: '#0d0d1a',
              borderRadius: 8,
              overflow: 'hidden',
            }}
            onWheel={handleWheel}
          >
            <canvas
              ref={canvasRef}
              width={CROP_AREA}
              height={CROP_AREA}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              className="touch-none block"
              style={{ width: CROP_AREA, height: CROP_AREA }}
            />
          </div>

          {/* Preview */}
          <div className="flex flex-col items-center gap-3 pt-4">
            <canvas
              ref={previewRef}
              width={PREVIEW_SIZE}
              height={PREVIEW_SIZE}
              className="rounded-full"
              style={{
                width: PREVIEW_SIZE,
                height: PREVIEW_SIZE,
                border: '2px solid rgba(200,200,200,0.15)',
              }}
            />
            <span className="text-[11px] text-gray-400 dark:text-gray-500">Preview</span>
          </div>
        </div>

        {/* Zoom slider */}
        <div className="flex items-center gap-3 px-6 pb-4">
          <button
            onClick={() => setScale(prev => Math.max(minScale, prev - 0.05))}
            className="p-1 text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 transition-colors"
          >
            <Minus size={16} />
          </button>
          <input
            type="range"
            min={minScale}
            max={Math.max(minScale * 6, 3)}
            step={0.01}
            value={scale}
            onChange={handleSliderChange}
            className="flex-1 h-1 appearance-none bg-gray-200 dark:bg-white/10 rounded-full outline-none cursor-pointer accent-blue-500"
            style={{
              background: `linear-gradient(to right, #3b82f6 0%, #3b82f6 ${((scale - minScale) / (Math.max(minScale * 6, 3) - minScale)) * 100}%, ${document.documentElement.classList.contains('dark') ? 'rgba(255,255,255,0.1)' : '#e5e7eb'} ${((scale - minScale) / (Math.max(minScale * 6, 3) - minScale)) * 100}%, ${document.documentElement.classList.contains('dark') ? 'rgba(255,255,255,0.1)' : '#e5e7eb'} 100%)`,
            }}
          />
          <button
            onClick={() => setScale(prev => Math.min(Math.max(minScale * 6, 3), prev + 0.05))}
            className="p-1 text-gray-500 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-200 transition-colors"
          >
            <Plus size={16} />
          </button>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between px-6 py-3.5 border-t border-gray-200 dark:border-white/10">
          <div className="flex items-center gap-2">
            <button
              onClick={handleChangeImage}
              className="px-3.5 py-1.5 text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-transparent border border-gray-300 dark:border-white/20 rounded-md hover:bg-gray-50 dark:hover:bg-white/5 transition-colors"
            >
              Change
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handleSave}
              className="px-5 py-1.5 text-sm font-medium text-white bg-blue-500 rounded-md hover:bg-blue-600 transition-colors"
            >
              Save
            </button>
            <button
              onClick={onCancel}
              className="px-4 py-1.5 text-sm font-medium text-gray-700 dark:text-gray-300 bg-white dark:bg-transparent border border-gray-300 dark:border-white/20 rounded-md hover:bg-gray-50 dark:hover:bg-white/5 transition-colors"
            >
              Cancel
            </button>
          </div>
        </div>
      </div>

      <style>{`
        @keyframes cropFadeIn {
          from { opacity: 0; transform: scale(0.97) translateY(8px); }
          to { opacity: 1; transform: scale(1) translateY(0); }
        }
        input[type="range"]::-webkit-slider-thumb {
          -webkit-appearance: none;
          appearance: none;
          width: 14px;
          height: 14px;
          border-radius: 50%;
          background: #3b82f6;
          cursor: pointer;
          border: 2px solid white;
          box-shadow: 0 1px 3px rgba(0,0,0,0.3);
        }
        input[type="range"]::-moz-range-thumb {
          width: 14px;
          height: 14px;
          border-radius: 50%;
          background: #3b82f6;
          cursor: pointer;
          border: 2px solid white;
          box-shadow: 0 1px 3px rgba(0,0,0,0.3);
        }
      `}</style>
    </div>
  );
}
