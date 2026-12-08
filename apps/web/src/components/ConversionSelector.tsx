'use client';
import type { Dict } from '@/lib/i18n';

export default function ConversionSelector({ t, source, targets, value, onChange, disabled }:
  { t: Dict; source: string; targets: string[]; value: string; onChange: (v: string) => void; disabled?: boolean }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <div>
        <label htmlFor="source-format" className="mb-1 block text-sm font-medium">{t.sourceFormat}</label>
        <input id="source-format" value={source || '—'} readOnly aria-readonly
          className="w-full rounded-lg border border-gray-300 bg-gray-50 px-3 py-2 uppercase dark:border-gray-600 dark:bg-gray-800" />
      </div>
      <div>
        <label htmlFor="target-format" className="mb-1 block text-sm font-medium">{t.targetFormat}</label>
        <select id="target-format" value={value} disabled={disabled || !targets.length}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-lg border border-gray-300 px-3 py-2 uppercase dark:border-gray-600 dark:bg-gray-800">
          <option value="">{t.chooseTarget}</option>
          {targets.map((f) => <option key={f} value={f}>{f.toUpperCase()}</option>)}
        </select>
      </div>
    </div>
  );
}
