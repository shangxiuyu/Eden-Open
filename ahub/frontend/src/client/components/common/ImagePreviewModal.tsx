import React, { useEffect, useState, useRef, useCallback } from "react";
import { X, ZoomIn, ZoomOut, RotateCw, Download, Maximize2 } from "lucide-react";

export function ImagePreviewModal() {
  const [isOpen, setIsOpen] = useState(false);
  const [imageSrc, setImageSrc] = useState<string>("");
  const [imageAlt, setImageAlt] = useState<string>("");
  const [scale, setScale] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [position, setPosition] = useState({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);
  const dragStartRef = useRef({ x: 0, y: 0 });

  useEffect(() => {
    const handleOpen = (e: CustomEvent<{ src: string; alt?: string }>) => {
      if (e.detail?.src) {
        setImageSrc(e.detail.src);
        setImageAlt(e.detail.alt || "图片预览");
        setScale(1);
        setRotation(0);
        setPosition({ x: 0, y: 0 });
        setIsOpen(true);
      }
    };

    window.addEventListener("open-image-preview" as any, handleOpen as any);
    return () => {
      window.removeEventListener("open-image-preview" as any, handleOpen as any);
    };
  }, []);

  const handleClose = useCallback(() => {
    setIsOpen(false);
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        handleClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, handleClose]);

  const handleZoomIn = () => setScale((s) => Math.min(s + 0.25, 5));
  const handleZoomOut = () => setScale((s) => Math.max(s - 0.25, 0.25));
  const handleReset = () => {
    setScale(1);
    setRotation(0);
    setPosition({ x: 0, y: 0 });
  };
  const handleRotate = () => setRotation((r) => (r + 90) % 360);

  const handleWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    if (e.deltaY < 0) {
      handleZoomIn();
    } else {
      handleZoomOut();
    }
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    setIsDragging(true);
    dragStartRef.current = { x: e.clientX - position.x, y: e.clientY - position.y };
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (!isDragging) return;
    setPosition({
      x: e.clientX - dragStartRef.current.x,
      y: e.clientY - dragStartRef.current.y,
    });
  };

  const handleMouseUp = () => {
    setIsDragging(false);
  };

  const handleDownload = () => {
    if (!imageSrc) return;
    const link = document.createElement("a");
    link.href = imageSrc;
    link.download = imageAlt || "image";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (!isOpen || !imageSrc) return null;

  return (
    <div
      className="fixed inset-0 z-[99999] flex flex-col items-center justify-center bg-black/85 backdrop-blur-md select-none animate-in fade-in duration-200"
      onWheel={handleWheel}
      onMouseMove={handleMouseMove}
      onMouseUp={handleMouseUp}
      onMouseLeave={handleMouseUp}
    >
      {/* 顶部标题与关闭 */}
      <div className="absolute top-0 inset-x-0 h-16 flex items-center justify-between px-6 bg-gradient-to-b from-black/60 to-transparent pointer-events-auto z-10">
        <span className="text-white/80 text-sm font-medium truncate max-w-[60%]">
          {imageAlt}
        </span>
        <button
          onClick={handleClose}
          className="p-2 rounded-full bg-white/10 hover:bg-white/20 text-white transition-all active:scale-95"
          title="关闭 (Esc)"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      {/* 图片展示区 */}
      <div
        className="relative w-full h-full flex items-center justify-center overflow-hidden cursor-grab active:cursor-grabbing p-6"
        onMouseDown={handleMouseDown}
        onDoubleClick={handleReset}
      >
        <img
          src={imageSrc}
          alt={imageAlt}
          draggable={false}
          referrerPolicy="no-referrer"
          className="max-w-[90vw] max-h-[85vh] object-contain transition-transform duration-75 ease-out rounded-lg shadow-2xl"
          style={{
            transform: `translate(${position.x}px, ${position.y}px) scale(${scale}) rotate(${rotation}deg)`,
          }}
        />
      </div>

      {/* 底部悬浮控制栏 */}
      <div className="absolute bottom-8 flex items-center gap-2 px-4 py-2 bg-black/70 border border-white/10 rounded-full shadow-2xl backdrop-blur-xl pointer-events-auto z-10">
        <button
          onClick={handleZoomIn}
          className="p-2 rounded-full text-white/80 hover:text-white hover:bg-white/10 transition-all"
          title="放大"
        >
          <ZoomIn className="w-4 h-4" />
        </button>
        <button
          onClick={handleZoomOut}
          className="p-2 rounded-full text-white/80 hover:text-white hover:bg-white/10 transition-all"
          title="缩小"
        >
          <ZoomOut className="w-4 h-4" />
        </button>
        <span className="text-xs text-white/60 font-mono w-12 text-center">
          {Math.round(scale * 100)}%
        </span>
        <div className="w-[1px] h-4 bg-white/15 my-auto" />
        <button
          onClick={handleReset}
          className="p-2 rounded-full text-white/80 hover:text-white hover:bg-white/10 transition-all"
          title="重置"
        >
          <Maximize2 className="w-4 h-4" />
        </button>
        <button
          onClick={handleRotate}
          className="p-2 rounded-full text-white/80 hover:text-white hover:bg-white/10 transition-all"
          title="旋转"
        >
          <RotateCw className="w-4 h-4" />
        </button>
        <div className="w-[1px] h-4 bg-white/15 my-auto" />
        <button
          onClick={handleDownload}
          className="p-2 rounded-full text-white/80 hover:text-white hover:bg-white/10 transition-all"
          title="下载图片"
        >
          <Download className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}

