'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FileText, RefreshCw, Shield, Zap, Globe, X } from 'lucide-react';
import UploadDropzone from '@/components/UploadDropzone';
import ConversionSelector from '@/components/ConversionSelector';
import JobCard from '@/components/JobCard';
import ThemeToggle from '@/components/ThemeToggle';
import LanguageSwitcher from '@/components/LanguageSwitcher';
import { api, extOf, formatBytes, FALLBACK_FORMATS, POPULAR_CONVERSIONS, pairsFromFormats, MAX_UPLOAD_BYTES, MAX_RESIZE_SIDE_PX } from '@/lib/api';
import type { ConversionJob } from '@/lib/api';
import { getDict, type Lang } from '@/lib/i18n';

type Theme = 'light' | 'dark';

export default function Home() {
  const [lang, setLang] = useState<Lang>('id');
  const [theme, setTheme] = useState<Theme>('light');
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState('');
  const [pairs, setPairs] = useState<Record<string, string[]>>({});
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [query, setQuery] = useState('');
  const [quality, setQuality] = useState(90);
  const [width, setWidth] = useState('');
  const [height, setHeight] = useState('');
  const [busy, setBusy] = useState(false);
  // Honest progress: the old bar jumped 10 -> 70 -> 100 by poll
  // count, which faked knowledge of how far along the server was.
  // Instead show elapsed time + the live job status, with an
  // indeterminate bar (no fake percentage).
  const [elapsed, setElapsed] = useState(0);
  const [liveStatus, setLiveStatus] = useState('');
  const startedAtRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const [job, setJob] = useState<ConversionJob | null>(null);
  const [error, setError] = useState('');
  const [history, setHistory] = useState<ConversionJob[]>([]);
  const t = getDict(lang);
  const source = file ? extOf(file.name) : '';

  useEffect(() => {
    try {
      const l = localStorage.getItem('oc-lang'); if (l === 'id' || l === 'en') setLang(l);
      const th = localStorage.getItem('oc-theme');
      if (th === 'dark' || th === 'light') setTheme(th as Theme);
      else if (window.matchMedia('(prefers-color-scheme: dark)').matches) setTheme('dark');
      const h = localStorage.getItem('oc-history'); if (h) setHistory(JSON.parse(h));
    } catch { /* storage unavailable */ }
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    try { localStorage.setItem('oc-theme', theme); } catch { /* ignore */ }
  }, [theme]);

  useEffect(() => { try { localStorage.setItem('oc-lang', lang); } catch { /* ignore */ } }, [lang]);

  useEffect(() => {
    api.health().then(() => setApiOnline(true)).catch(() => setApiOnline(false));
    api.formats().then((r) => {
      // /formats returns {formats: [{source, target, engine, status}]}.
      // Parse it into a source -> targets map (supported pairs only);
      // on a bad/empty response the FALLBACK_FORMATS pairs are used.
      const p = pairsFromFormats(r);
      if (p) setPairs(p);
    }).catch(() => { /* fallback pairs used below */ });
  }, []);

  const availableTargets = useMemo(() => {
    if (!source) return [];
    // Prefer the backend's own pair list; fall back to the hardcoded
    // pairs (same shape, from the registry) when /formats is unreachable.
    return pairs[source] ?? FALLBACK_FORMATS[source] ?? [];
  }, [source, pairs]);

  const pushHistory = useCallback((j: ConversionJob) => {
    setHistory((prev) => {
      const next = [j, ...prev.filter((x) => x.id !== j.id)].slice(0, 20);
      try { localStorage.setItem('oc-history', JSON.stringify(next)); } catch { /* ignore */ }
      return next;
    });
  }, []);

  const removeFromHistory = useCallback((id: string) => {
    setHistory((prev) => {
      const next = prev.filter((x) => x.id !== id);
      try { localStorage.setItem('oc-history', JSON.stringify(next)); } catch { /* ignore */ }
      return next;
    });
    setJob((cur) => (cur && cur.id === id ? null : cur));
  }, []);

  // Client-side size gate: reject files over the 25 MB server limit
  // before any upload, with a clear message.
  const handleFile = useCallback((f: File) => {
    if (f.size > MAX_UPLOAD_BYTES) {
      setFile(null); setTarget(''); setJob(null);
      setError(t.fileTooLarge);
      return;
    }
    setFile(f); setTarget(''); setJob(null); setError('');
  }, [t]);

  // Width/height are validated client-side (positive integers, max
  // 4096/side — the server limit) with an inline message, instead
  // of letting the server 422 after the upload.
  const dimError = useMemo(() => {
    for (const v of [width, height]) {
      if (v === '') continue;
      if (!/^\d+$/.test(v) || Number(v) < 1 || Number(v) > MAX_RESIZE_SIDE_PX) return t.invalidDims;
    }
    return '';
  }, [width, height, t]);

  const stopTimer = useCallback(() => {
    if (timerRef.current !== null) { clearInterval(timerRef.current); timerRef.current = null; }
    startedAtRef.current = null;
  }, []);

  useEffect(() => () => stopTimer(), [stopTimer]);

  const doConvert = useCallback(async () => {
    if (!file) { setError(t.noFile); return; }
    if (!target) { setError(t.noTarget); return; }
    if (dimError) { setError(dimError); return; }
    setError(''); setBusy(true); setJob(null); setLiveStatus('');
    startedAtRef.current = Date.now();
    setElapsed(0);
    timerRef.current = setInterval(() => {
      if (startedAtRef.current !== null) {
        setElapsed(Math.floor((Date.now() - startedAtRef.current) / 1000));
      }
    }, 500);
    try {
      const j = await api.convert(file, target, {
        quality: quality || undefined,
        width: width ? Number(width) : undefined,
        height: height ? Number(height) : undefined,
      });
      setLiveStatus(j.status);
      // Poll until terminal (completed/failed) — bounded, 30s max.
      let current = j;
      for (let i = 0; i < 15; i++) {
        if (current.status === 'completed' || current.status === 'done' || current.status === 'success' || current.status === 'failed' || current.status === 'error') break;
        await new Promise((r) => setTimeout(r, 2000));
        try { current = await api.getConversion(current.id); setLiveStatus(current.status); } catch { break; }
      }
      const done = { ...current, filename: file.name, source_format: source, target_format: target };
      setJob(done); pushHistory(done);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      const failed: ConversionJob = { id: `local-${Date.now()}`, status: 'failed', error: msg, filename: file.name, source_format: source, target_format: target };
      setJob(failed); pushHistory(failed);
    } finally { stopTimer(); setBusy(false); }
  }, [file, target, quality, width, height, source, t, pushHistory, dimError, stopTimer]);

  const filteredPopular = POPULAR_CONVERSIONS.filter(([a, b]) =>
    !query || `${a} ${b} ${a} to ${b} ${a} ke ${b}`.toLowerCase().includes(query.toLowerCase()));

  const isImage = file && /^(jpg|jpeg|png|webp|gif|bmp|tiff)$/.test(source);

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-gray-200 bg-white/90 backdrop-blur dark:border-gray-800 dark:bg-gray-950/90">
        <nav className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3" aria-label="Main">
          <a href="#" className="text-xl font-bold text-blue-600">OpenConvert</a>
          <div className="hidden gap-6 text-sm md:flex">
            <a href="#convert" className="hover:text-blue-600">{t.navConvert}</a>
            <a href="#history" className="hover:text-blue-600">{t.navDashboard}</a>
            <a href="#features" className="hover:text-blue-600">{t.navFeatures}</a>
            <a href="#privacy" className="hover:text-blue-600">{t.navPrivacy}</a>
          </div>
          <div className="flex items-center gap-2">
            <LanguageSwitcher lang={lang} onChange={setLang} label={t.language} />
            <ThemeToggle theme={theme} onToggle={() => setTheme(theme === 'dark' ? 'light' : 'dark')} label={t.theme} />
          </div>
        </nav>
      </header>

      <main className="mx-auto max-w-6xl px-4">
        <section className="py-12 text-center">
          <h1 className="text-4xl font-bold md:text-5xl">{t.heroTitle}</h1>
          <p className="mx-auto mt-4 max-w-2xl text-gray-600 dark:text-gray-300">{t.heroSub}</p>
          {apiOnline === false && <p role="alert" className="mx-auto mt-4 max-w-2xl rounded-lg bg-yellow-100 px-3 py-2 text-sm text-yellow-900 dark:bg-yellow-900 dark:text-yellow-100">{t.apiOffline}</p>}
        </section>

        <section id="convert" aria-label={t.navConvert} className="rounded-2xl border border-gray-200 p-4 dark:border-gray-700 md:p-6">
          <UploadDropzone t={t} onFile={handleFile} />
          {file && (
            <div className="mt-4 rounded-xl bg-gray-50 p-4 dark:bg-gray-900" aria-label={t.fileLabel}>
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-start gap-3">
                  <FileText className="mt-0.5 h-6 w-6 text-blue-500" aria-hidden />
                  <div>
                    <p className="font-medium">{file.name}</p>
                    <p className="text-sm text-gray-500">{formatBytes(file.size)} · {file.type || source.toUpperCase()}</p>
                  </div>
                </div>
                <button type="button" onClick={() => { setFile(null); setTarget(''); setJob(null); }} aria-label={t.removeFile} className="rounded-lg border p-1.5"><X className="h-4 w-4" aria-hidden /></button>
              </div>
              <div className="mt-4">
                <ConversionSelector t={t} source={source} targets={availableTargets} value={target} onChange={setTarget} disabled={busy} />
              </div>
              {isImage && (
                <div className="mt-4 grid gap-4 sm:grid-cols-3">
                  <div>
                    <label htmlFor="quality" className="mb-1 block text-sm font-medium">{t.quality} ({quality}%)</label>
                    <input id="quality" type="range" min={10} max={100} value={quality} onChange={(e) => setQuality(Number(e.target.value))} className="w-full" />
                  </div>
                  <div>
                    <label htmlFor="width" className="mb-1 block text-sm font-medium">{t.width}</label>
                    <input id="width" type="number" min={1} max={MAX_RESIZE_SIDE_PX} value={width} onChange={(e) => setWidth(e.target.value)} placeholder="auto" aria-invalid={!!dimError} className="w-full rounded-lg border px-3 py-2 dark:border-gray-600 dark:bg-gray-800" />
                  </div>
                  <div>
                    <label htmlFor="height" className="mb-1 block text-sm font-medium">{t.height}</label>
                    <input id="height" type="number" min={1} max={MAX_RESIZE_SIDE_PX} value={height} onChange={(e) => setHeight(e.target.value)} placeholder="auto" aria-invalid={!!dimError} className="w-full rounded-lg border px-3 py-2 dark:border-gray-600 dark:bg-gray-800" />
                  </div>
                </div>
              )}
              {dimError && <p role="alert" className="mt-2 text-sm text-red-600">{dimError}</p>}
              <button type="button" onClick={doConvert} disabled={busy || !target || !!dimError}
                className="mt-4 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-5 py-2.5 font-medium text-white disabled:opacity-50">
                {busy && <RefreshCw className="h-4 w-4 animate-spin" aria-hidden />} {busy ? t.converting : t.convert}
              </button>
              {busy && (
                <div className="mt-4" role="status" aria-label={t.status}>
                  <div className="h-2 overflow-hidden rounded-full bg-gray-200 dark:bg-gray-700"><div className="h-full w-full animate-pulse bg-blue-600" /></div>
                  <p className="mt-1 text-sm text-gray-500">{t.processing}… · {elapsed}s{liveStatus ? ` · ${liveStatus}` : ''}</p>
                </div>
              )}
              {error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
              {job && <div className="mt-4"><JobCard t={t} job={job} onRetry={doConvert} onRemove={(j) => removeFromHistory(j.id)} /></div>}
            </div>
          )}
        </section>

        <section className="mt-10" aria-label={t.popular}>
          <h2 className="text-2xl font-bold">{t.popular}</h2>
          <label htmlFor="conv-search" className="sr-only">{t.searchPlaceholder}</label>
          <input id="conv-search" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t.searchPlaceholder}
            className="mt-3 w-full rounded-lg border px-3 py-2 dark:border-gray-600 dark:bg-gray-800" />
          <div className="mt-4 flex flex-wrap gap-2">
            {filteredPopular.map(([a, b]) => {
              // A chip is only meaningful for the file that is
              // actually selected: disabled until a file is chosen,
              // and never for a pair the file cannot convert to
              // (setting such a target used to silently do nothing).
              const enabled = !!file && source === a && availableTargets.includes(b);
              return (
                <button key={`${a}-${b}`} type="button" disabled={!enabled}
                  title={!file ? t.pickFileFirst : undefined}
                  onClick={() => { document.getElementById('convert')?.scrollIntoView({ behavior: 'smooth' }); setTarget(b); }}
                  className="rounded-full border border-gray-300 px-3 py-1.5 text-sm uppercase hover:border-blue-500 hover:text-blue-600 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-gray-300 disabled:hover:text-inherit dark:border-gray-600">
                  {a} → {b}
                </button>
              );
            })}
            {filteredPopular.length === 0 && <p className="text-sm text-gray-500">—</p>}
          </div>
          {!file && <p className="mt-2 text-sm text-gray-500">{t.pickFileFirst}</p>}
          <h3 className="mt-8 text-lg font-semibold">{t.categories}</h3>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <div className="rounded-xl border p-4 dark:border-gray-700"><p className="font-medium">{t.catImages}</p><p className="text-sm text-gray-500">JPG · PNG · WEBP · GIF · BMP · TIFF</p></div>
            <div className="rounded-xl border p-4 dark:border-gray-700"><p className="font-medium">{t.catDocuments}</p><p className="text-sm text-gray-500">PDF · TXT</p></div>
            <div className="rounded-xl border p-4 dark:border-gray-700"><p className="font-medium">{t.catSpreadsheets}</p><p className="text-sm text-gray-500">CSV · XLSX</p></div>
          </div>
        </section>

        <section id="features" className="mt-12" aria-label={t.featuresTitle}>
          <h2 className="text-2xl font-bold">{t.featuresTitle}</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-3">
            <div className="rounded-xl border p-5 dark:border-gray-700"><Zap className="h-6 w-6 text-blue-500" aria-hidden /><h3 className="mt-2 font-semibold">{t.f1t}</h3><p className="text-sm text-gray-600 dark:text-gray-300">{t.f1d}</p></div>
            <div className="rounded-xl border p-5 dark:border-gray-700"><Shield className="h-6 w-6 text-blue-500" aria-hidden /><h3 className="mt-2 font-semibold">{t.f2t}</h3><p className="text-sm text-gray-600 dark:text-gray-300">{t.f2d}</p></div>
            <div className="rounded-xl border p-5 dark:border-gray-700"><Globe className="h-6 w-6 text-blue-500" aria-hidden /><h3 className="mt-2 font-semibold">{t.f3t}</h3><p className="text-sm text-gray-600 dark:text-gray-300">{t.f3d}</p></div>
          </div>
        </section>

        <section id="history" className="mt-12" aria-label={t.history}>
          <div className="flex items-center justify-between">
            <h2 className="text-2xl font-bold">{t.history}</h2>
            {history.length > 0 && <button type="button" onClick={() => { setHistory([]); try { localStorage.removeItem('oc-history'); } catch { /* ignore */ } }} className="text-sm text-red-600">{t.clearHistory}</button>}
          </div>
          {history.length === 0 ? <p className="mt-3 text-gray-500">{t.historyEmpty}</p> : (
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              {history.map((j) => <JobCard key={j.id} t={t} job={j} onRemove={(jj) => removeFromHistory(jj.id)} />)}
            </div>
          )}
        </section>

        <section id="privacy" className="mt-12 rounded-2xl bg-gray-50 p-6 dark:bg-gray-900" aria-label={t.privacyTitle}>
          <h2 className="text-2xl font-bold">{t.privacyTitle}</h2>
          <p className="mt-2 text-gray-600 dark:text-gray-300">{t.privacyBody}</p>
        </section>
      </main>

      <footer className="mt-12 border-t border-gray-200 py-6 text-center text-sm text-gray-500 dark:border-gray-800">
        {t.footer}
      </footer>
    </div>
  );
}
