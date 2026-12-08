'use client';
import { Moon, Sun } from 'lucide-react';
export default function ThemeToggle({ theme, onToggle, label }: { theme: 'light' | 'dark'; onToggle: () => void; label: string }) {
  return (
    <button type="button" onClick={onToggle} aria-label={label} aria-pressed={theme === 'dark'}
      className="rounded-lg border border-gray-300 p-2 dark:border-gray-600">
      {theme === 'dark' ? <Sun className="h-5 w-5" aria-hidden /> : <Moon className="h-5 w-5" aria-hidden />}
    </button>
  );
}
