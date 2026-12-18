import type { FormatsResponse } from './types';

const f = (category: FormatsResponse['formats'][string]['category'], mime: string, lossy = false) => ({ category, mime, lossy });

/** Small, consistent stand-in for GET /api/formats, used by unit tests. */
export const sample: FormatsResponse = {
  formats: {
    pdf: f('document', 'application/pdf'),
    docx: f('document', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    png: f('image', 'image/png'),
    jpg: f('image', 'image/jpeg', true),
    mp3: f('audio', 'audio/mpeg', true),
    mp4: f('video', 'video/mp4', true),
    csv: f('data', 'text/csv'),
    json: f('data', 'application/json'),
  },
  targets: {
    pdf: ['docx', 'png'],
    docx: ['pdf'],
    png: ['jpg', 'pdf'],
    jpg: ['png'],
    mp4: ['mp3'],
    csv: ['json'],
    json: ['csv'],
  },
  warnings: { png: { jpg: ['JPG is lossy and cannot store transparency.'] } },
  options: {
    quality: { type: 'int', min: 1, max: 100, targets: ['jpg'] },
    dpi: { type: 'int', min: 1, max: 1200, targets: ['png'], sources: ['pdf'] },
    lossless: { type: 'bool', targets: ['webp'] },
    bitrate: { type: 'enum', values: ['64k', '128k'], targets: ['mp3'] },
  },
  max_mb: { pdf: 200, docx: 100, png: 50, jpg: 50, mp3: 200, mp4: 200, csv: 100, json: 100 },
};
