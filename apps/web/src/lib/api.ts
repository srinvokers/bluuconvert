// Typed client for the BluuConvert FastAPI backend.
// Base URL: NEXT_PUBLIC_API_URL when set, otherwise same-origin ('') so
// the browser calls the Next.js /api/* rewrite, which proxies to the
// api service. A hardcoded http://localhost:8000 default breaks when
// the page is opened from any other host (e.g. a shared/tunnel URL),
// because the browser would call *its own* localhost.
export const API_BASE =
  (typeof process !== 'undefined' && process.env?.NEXT_PUBLIC_API_URL) ||
  '';

/** Server upload limit (MAX_FILE_MB, default 25 MB): files over this
 * are rejected client-side, before any upload, with a clear message. */
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;

/** Max resize side in px (server limit, see images router). */
export const MAX_RESIZE_SIDE_PX = 4096;

/** One entry of GET /api/v1/formats: `{source, target, engine, status}`. */
export interface FormatInfo { source: string; target: string; engine: string; status: string; }
export interface FormatsResponse { formats?: FormatInfo[]; [k: string]: unknown; }
export interface CapabilitiesResponse { conversions?: Record<string, string[]>; supported_pairs?: Array<[string, string]>; [k: string]: unknown; }
export interface ConversionJob {
  id: string; status: string; source_format?: string; target_format?: string;
  download_url?: string | null; output_filename?: string | null;
  error?: string | null; message?: string | null;
  filename?: string; created_at?: string; [k: string]: unknown;
}
export interface HealthResponse { status: string; [k: string]: unknown; }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  const text = await res.text();
  let data: unknown = text;
  try { data = text ? JSON.parse(text) : null; } catch { /* non-JSON body */ }
  if (!res.ok) {
    const msg = (data as { detail?: string; message?: string } | null)?.detail
      || (data as { message?: string } | null)?.message
      || (typeof data === 'string' ? data : '') || `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export const api = {
  health: () => req<HealthResponse>('/api/v1/health'),
  formats: () => req<FormatsResponse>('/api/v1/formats'),
  capabilities: () => req<CapabilitiesResponse>('/api/v1/capabilities'),
  upload: async (file: File) => {
    const fd = new FormData(); fd.append('file', file);
    return req<{ file_id: string; original_filename: string; size_bytes: number; mime_type: string; source_format: string }>('/api/v1/files/upload', { method: 'POST', body: fd });
  },
  convert: async (file: File, targetFormat: string, opts?: { quality?: number; width?: number; height?: number }) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('target_format', targetFormat);
    if (opts?.quality != null) fd.append('quality', String(opts.quality));
    if (opts?.width != null) fd.append('width', String(opts.width));
    if (opts?.height != null) fd.append('height', String(opts.height));
    return req<ConversionJob>('/api/v1/conversions', { method: 'POST', body: fd });
  },
  getConversion: (id: string) => req<ConversionJob>(`/api/v1/conversions/${encodeURIComponent(id)}`),
  downloadUrl: (id: string) => `${API_BASE}/api/v1/files/${encodeURIComponent(id)}/download`,
  jobDownloadUrl: (job: ConversionJob) =>
    job.download_url
      ? (job.download_url.startsWith('http') ? job.download_url : `${API_BASE}${job.download_url}`)
      : `${API_BASE}/api/v1/files/${encodeURIComponent(job.id)}/download`,
};

/** Hardcoded fallback pairs matching the backend registry
 * (`packages/conversion-types/registry.py`), used when /formats is
 * unreachable. Only pairs the backend actually supports — no `tiff`,
 * no `txt -> pdf`, and the PDF targets the old list hid
 * (`png/jpg/docx/xlsx/pptx/csv`, plus OCR `txt-ocr`). */
export const FALLBACK_FORMATS: Record<string, string[]> = {
  jpg: ['png', 'webp', 'pdf', 'txt'], jpeg: ['png', 'webp', 'pdf', 'txt'],
  png: ['jpg', 'webp', 'pdf', 'txt'], webp: ['png', 'jpg', 'pdf'],
  gif: ['png'], bmp: ['png'],
  pdf: ['txt', 'png', 'jpg', 'docx', 'xlsx', 'pptx', 'csv', 'txt-ocr'],
  csv: ['xlsx'], xlsx: ['csv', 'pdf'],
  docx: ['txt', 'pdf'], pptx: ['pdf'],
};

/** Build a source -> targets map from a GET /api/v1/formats response.
 * Only `status === 'supported'` pairs can actually run
 * (`docker-required` pairs fail with 501). Returns null when the
 * response has no usable pairs, so the caller can fall back to
 * FALLBACK_FORMATS. */
export function pairsFromFormats(r: FormatsResponse): Record<string, string[]> | null {
  const list = r.formats;
  if (!Array.isArray(list) || !list.length) return null;
  const pairs: Record<string, string[]> = {};
  for (const f of list as unknown[]) {
    if (typeof f !== 'object' || f === null) continue;
    const { source, target, status } = f as { source?: unknown; target?: unknown; status?: unknown };
    if (typeof source !== 'string' || typeof target !== 'string') continue;
    if (status !== 'supported') continue;
    (pairs[source] ??= []).push(target);
  }
  return Object.keys(pairs).length ? pairs : null;
}
export const POPULAR_CONVERSIONS: Array<[string, string]> = [
  ['jpg', 'png'], ['png', 'jpg'], ['jpg', 'webp'], ['webp', 'png'],
  ['jpg', 'pdf'], ['pdf', 'txt'], ['csv', 'xlsx'], ['xlsx', 'csv'],
];
export function extOf(filename: string): string {
  const parts = filename.split('.'); return parts.length > 1 ? parts.pop()!.toLowerCase() : '';
}
export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}
