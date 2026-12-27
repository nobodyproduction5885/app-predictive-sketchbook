let token = '';
export function setToken(value: string): void { token = value; }
export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch('/api' + path, {
    method, credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-Sketchbook-Token': token},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({message: 'The local host did not respond correctly.'}));
    throw new Error(result.message || 'Request failed.');
  }
  return response.json() as Promise<T>;
}
export async function upload<T>(path: string, file: File, extraHeaders: Record<string, string> = {}): Promise<T> {
  const response = await fetch('/api' + path, {method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/octet-stream', ...extraHeaders, 'X-Sketchbook-Token': token}, body: file});
  if (!response.ok) {
    const result = await response.json().catch(() => ({message: 'Upload failed.'}));
    throw new Error(result.message);
  }
  return response.json() as Promise<T>;
}
export function mediaUrl(project: string, hash: string): string {
  return `/api/projects/${encodeURIComponent(project)}/media/${encodeURIComponent(hash)}`;
}
export async function saveDownload(path: string, name: string): Promise<void> {
  const response = await fetch('/api' + path, {credentials: 'same-origin'});
  if (!response.ok) {
    const result = await response.json().catch(() => ({message: 'Export failed.'}));
    throw new Error(result.message);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = name;
  anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 60000);
}
export function chooseFile(accept: string): Promise<File | null> {
  return new Promise(resolve => {
    const input = document.createElement('input'); input.type = 'file'; input.accept = accept;
    input.addEventListener('change', () => resolve(input.files?.[0] || null), {once: true});
    input.addEventListener('cancel', () => resolve(null), {once: true}); input.click();
  });
}

/** Secure UUID fallback for embedded contexts that expose getRandomValues but not randomUUID. */
export function requestId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
