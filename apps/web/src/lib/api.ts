// Typed client for the OpenConvert FastAPI backend.
// Base URL: NEXT_PUBLIC_API_URL, default http://localhost:8000
export const API_BASE =
  (typeof process !== 'undefined' && process.env?.NEXT_PUBLIC_API_URL) ||
  'http://localhost:8000';

export interface FormatInfo { name: string; extension: string; mime_type?: string; category?: string; }
export interface FormatsResponse { formats?: FormatInfo[] | string[]; [k: string]: unknown; }
export interface CapabilitiesResponse { conversions?: Record<string, string[]>; supported_pairs?: Array<[string, string]>; [k: string]: unknown; }
export interface ConversionJob {
  id: string; status: string; source_format?: string; target_format?: string;
  download_url?: string | null; error?: string | null; message?: string | null;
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
    return req<{ id: string; [k: string]: unknown }>('/api/v1/files/upload', { method: 'POST', body: fd });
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

/** Hardcoded fallback pairs matching the backend contract, used when /formats is unreachable. */
export const FALLBACK_FORMATS: Record<string, string[]> = {
  jpg: ['png', 'webp', 'pdf'], jpeg: ['png', 'webp', 'pdf'],
  png: ['jpg', 'webp', 'pdf'], webp: ['png', 'jpg', 'pdf'],
  gif: ['png', 'jpg'], bmp: ['png', 'jpg'], tiff: ['png', 'jpg'],
  pdf: ['txt'], csv: ['xlsx'], xlsx: ['csv'], txt: ['pdf'],
};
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
