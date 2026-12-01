import { useEffect, useRef, type ReactNode } from "react";

export default function Drawer({ open, onClose, title, children }: {
  open: boolean; onClose: () => void; title: string; children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      prev?.focus();
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end no-print" role="dialog" aria-modal="true" aria-label={title}>
      <button className="absolute inset-0 bg-black/40" aria-label="Fermer" onClick={onClose} />
      <div ref={ref} tabIndex={-1}
        className="relative h-full w-full max-w-lg overflow-y-auto bg-panel p-5 shadow-2xl outline-none sm:rounded-l-2xl">
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 className="text-lg font-semibold leading-tight">{title}</h2>
          <button className="btn px-2 py-1" onClick={onClose} aria-label="Fermer le panneau">✕</button>
        </div>
        <div className="space-y-4 text-sm leading-relaxed">{children}</div>
      </div>
    </div>
  );
}
