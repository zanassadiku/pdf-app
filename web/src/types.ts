export type Category = 'document' | 'image' | 'audio' | 'video' | 'data';

export interface FormatInfo {
  category: Category;
  mime: string;
  lossy: boolean;
}

export interface OptionSpec {
  type: 'int' | 'float' | 'bool' | 'enum';
  min?: number;
  max?: number;
  values?: string[];
  targets: string[];
  sources?: string[];
}

export interface FormatsResponse {
  formats: Record<string, FormatInfo>;
  targets: Record<string, string[]>;
  warnings: Record<string, Record<string, string[]>>;
  options: Record<string, OptionSpec>;
  max_mb: Record<string, number>;
}

export interface JobStatus {
  id: string;
  status: 'queued' | 'processing' | 'done' | 'failed';
  progress: number;
  source_format: string;
  target_format: string;
  warnings: string[];
  error: string;
  download_url?: string;
  /** PDF tool jobs only. */
  tool?: string;
  /** Tool result facts, e.g. compress: { before, after } in bytes. */
  meta?: Record<string, unknown>;
}

export interface CreatedJob {
  job_id: string;
  source_format: string;
  target_format: string;
  warnings: string[];
}
