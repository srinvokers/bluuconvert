'use client';
import { useRef, useState } from 'react';
import { UploadCloud } from 'lucide-react';
import type { Dict } from '@/lib/i18n';

export default function UploadDropzone({ t, onFile }: { t: Dict; onFile: (f: File) => void }) {
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  return (
    <div
      role="button" tabIndex={0} aria-label={t.dropTitle}
      onClick={() => inputRef.current?.click()}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click(); }}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files?.[0]; if (f) onFile(f); }}
      className={`cursor-pointer rounded-2xl border-2 border-dashed p-8 text-center transition ${drag ? 'border-blue-500 bg-blue-50 dark:bg-blue-950' : 'border-gray-300 dark:border-gray-600 hover:border-blue-400'}`}
    >
      <UploadCloud className="mx-auto mb-3 h-10 w-10 text-blue-500" aria-hidden />
      <p className="font-semibold">{t.dropTitle}</p>
      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">{t.dropSub}</p>
      <span className="mt-4 inline-block rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white">{t.browse}</span>
      <input ref={inputRef} type="file" className="hidden" aria-label={t.browse}
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ''; }} />
    </div>
  );
}
