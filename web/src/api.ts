import type { CreatedJob, FormatsResponse, JobStatus } from './types';

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export const MSG = {
  network: "Can't reach the server. Check your connection and try again.",
  rate: 'Too many requests. Please wait a minute and try again.',
  generic: 'Something went wrong. Please try again.',
  gone: 'This conversion has expired or was already deleted.',
  tooLarge: 'That file is too large.',
};

/** User-facing sentence for an HTTP failure. Only plain-string API details are shown. */
export function messageFor(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail) return detail; // includes 429s: per-minute and daily-limit messages
  if (status === 429) return MSG.rate;
  return status === 413 ? MSG.tooLarge : MSG.generic;
}

async function request<T>(url: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url);
  } catch {
    throw new ApiError(0, MSG.network);
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON (e.g. a proxy error page) */
  }
  if (!res.ok) throw new ApiError(res.status, messageFor(res.status, body));
  return body as T;
}

export const fetchFormats = () => request<FormatsResponse>('/api/formats');
export const fetchJob = (id: string) => request<JobStatus>(`/api/jobs/${id}`);

export function uploadJob(
  file: File,
  target: string,
  options: Record<string, unknown>,
  onProgress: (percent: number) => void,
): Promise<CreatedJob> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append('file', file, file.name);
    form.append('target', target);
    form.append('options', JSON.stringify(options));
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/jobs');
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () => reject(new ApiError(0, MSG.network));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as CreatedJob);
      else reject(new ApiError(xhr.status, messageFor(xhr.status, body)));
    };
    xhr.send(form);
  });
}

const POLL_MS = 1500;
export const MAX_POLL_FAILURES = 8;

/** Watch a job: SSE first, polling if the stream drops. Returns a stop function. */
export function watchJob(
  jobId: string,
  onUpdate: (job: JobStatus) => void,
  onLost: (message: string) => void,
): () => void {
  let stopped = false;
  let polling = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let es: EventSource | null = null;

  const stop = () => {
    stopped = true;
    es?.close();
    es = null;
    clearTimeout(timer);
  };
  const handle = (job: JobStatus) => {
    if (stopped) return;
    onUpdate(job);
    if (job.status === 'done' || job.status === 'failed') stop();
  };
  const lost = (message: string = MSG.gone) => {
    if (stopped) return;
    stop();
    onLost(message);
  };
  let failures = 0;
  const poll = async () => {
    if (stopped) return;
    try {
      handle(await fetchJob(jobId));
      failures = 0;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return lost(MSG.gone);
      if (++failures >= MAX_POLL_FAILURES) return lost(MSG.network);
    }
    if (!stopped) timer = setTimeout(poll, POLL_MS);
  };
  const startPolling = () => {
    es?.close();
    es = null;
    if (stopped || polling) return;
    polling = true;
    timer = setTimeout(poll, 0);
  };

  if (typeof EventSource === 'undefined') {
    startPolling();
  } else {
    es = new EventSource(`/api/jobs/${jobId}/events`);
    es.onmessage = e => {
      let job: JobStatus;
      try {
        job = JSON.parse(e.data) as JobStatus;
      } catch {
        return startPolling();
      }
      handle(job);
    };
    es.addEventListener('gone', () => lost(MSG.gone));
    es.addEventListener('reconnect', startPolling);
    es.addEventListener('error', startPolling); // covers the named server event and connection errors
  }
  return stop;
}
