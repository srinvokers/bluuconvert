'use client';
import { useState } from 'react';
import { Download, RotateCcw } from 'lucide-react';
import type { ConversionJob } from '@/lib/api';
import { api } from '@/lib/api';
import type { Dict } from '@/lib/i18n';

export default function JobCard({ t, job, onRetry, onRemove }: { t: Dict; job: ConversionJob; onRetry?: () => void; onRemove?: (job: ConversionJob) => void }) {
  const done = job.status === 'completed' || job.status === 'done' || job.status === 'success';
  const failed = job.status === 'failed' || job.status === 'error';
  // Server keeps files for 1 h (RETENTION_HOURS); a history entry
  // older than that 404s/410s on download. The download is checked
  // first instead of navigating to a dead link: on failure the card
  // switches to an "expired" state with a Remove action.
  const [expired, setExpired] = useState(false);
  const [checking, setChecking] = useState(false);

  const handleDownload = async (e: React.MouseEvent) => {
    e.preventDefault();
    const url = api.jobDownloadUrl(job);
    setChecking(true);
    try {
      const res = await fetch(url);
      if (!res.ok) { setExpired(true); return; }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objectUrl;
      a.download = job.output_filename ?? job.filename ?? 'download';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch {
      setExpired(true);
    } finally {
      setChecking(false);
    }
  };

  return (
    <article className="rounded-xl border border-gray-200 p-4 dark:border-gray-700" aria-label={`${job.source_format ?? ''} to ${job.target_format ?? ''}`}>
      <div className="flex items-center justify-between gap-2">
        <p className="font-medium uppercase">{job.source_format ?? '?'} → {job.target_format ?? '?'}</p>
        <span className={`rounded-full px-2 py-0.5 text-xs ${done ? 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200' : failed ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200' : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'}`}>
          {done ? t.done : failed ? t.failed : t.processing}
        </span>
      </div>
      <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">{job.filename ?? job.id}</p>
      {job.error && <p role="alert" className="mt-2 text-sm text-red-600">{job.error}</p>}
      {expired && <p role="alert" className="mt-2 text-sm text-red-600">{t.downloadExpired}</p>}
      <div className="mt-3 flex gap-2">
        {done && !expired && (
          <a href={api.jobDownloadUrl(job)} onClick={handleDownload} className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm text-white disabled:opacity-50" aria-disabled={checking}>
            <Download className="h-4 w-4" aria-hidden /> {checking ? t.processing : t.download}
          </a>
        )}
        {expired && onRemove && (
          <button type="button" onClick={() => onRemove(job)} className="inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-sm">
            {t.removeEntry}
          </button>
        )}
        {onRetry && (
          <button type="button" onClick={onRetry} className="inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-sm">
            <RotateCcw className="h-4 w-4" aria-hidden /> {t.retry}
          </button>
        )}
      </div>
    </article>
  );
}
