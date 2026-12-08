'use client';
import type { Lang } from '@/lib/i18n';
export default function LanguageSwitcher({ lang, onChange, label }: { lang: Lang; onChange: (l: Lang) => void; label: string }) {
  return (
    <label className="flex items-center gap-1 text-sm">
      <span className="sr-only">{label}</span>
      <select value={lang} onChange={(e) => onChange(e.target.value as Lang)} aria-label={label}
        className="rounded-lg border border-gray-300 px-2 py-2 dark:border-gray-600 dark:bg-gray-800">
        <option value="id">ID</option>
        <option value="en">EN</option>
      </select>
    </label>
  );
}
