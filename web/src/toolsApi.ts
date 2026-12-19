import { ApiError, MSG, messageFor } from './api';
import type { ToolsCatalog } from './tools-types';

export async function fetchTools(): Promise<ToolsCatalog> {
  let res: Response;
  try {
    res = await fetch('/api/tools');
  } catch {
    throw new ApiError(0, MSG.network);
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON */
  }
  if (!res.ok) throw new ApiError(res.status, messageFor(res.status, body));
  return body as ToolsCatalog;
}

export function uploadTool(
  toolId: string,
  files: File[],
  options: Record<string, unknown>,
  onProgress: (pct: number) => void,
): { promise: Promise<{ job_id: string }>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<{ job_id: string }>((resolve, reject) => {
    const form = new FormData();
    for (const f of files) form.append('files', f, f.name);
    form.append('options', JSON.stringify(options));
    xhr.open('POST', `/api/tools/${encodeURIComponent(toolId)}`);
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () => reject(new ApiError(0, MSG.network));
    xhr.onabort = () => reject(new ApiError(0, 'Upload cancelled.'));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as { job_id: string });
      else reject(new ApiError(xhr.status, messageFor(xhr.status, body)));
    };
    xhr.send(form);
  });
  return { promise, abort: () => xhr.abort() };
}
