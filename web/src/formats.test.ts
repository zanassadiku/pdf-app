import { describe, expect, it } from 'vitest';
import { sample } from './fixtures';
import { allFormatIds, extensionOf, formatBytes, indexRows, optionFields, sourceFormat } from './formats';

describe('extensionOf', () => {
  it('returns the lower-case last extension', () => {
    expect(extensionOf('Report.PDF')).toBe('pdf');
    expect(extensionOf('a.tar.gz')).toBe('gz');
    expect(extensionOf('noext')).toBe('');
  });
});

describe('sourceFormat', () => {
  it('maps file names to a convertible source format', () => {
    expect(sourceFormat('Report.PDF', sample)).toBe('pdf');
    expect(sourceFormat('photo.jpeg', sample)).toBe('jpg');
  });
  it('returns null for unknown extensions, no extension, or formats with no routes', () => {
    expect(sourceFormat('x.unknown', sample)).toBeNull();
    expect(sourceFormat('README', sample)).toBeNull();
    expect(sourceFormat('song.mp3', sample)).toBeNull(); // known format but nothing converts from it in the sample
  });
});

describe('indexRows', () => {
  it('groups all formats into the four editorial rows in API order', () => {
    const rows = indexRows(allFormatIds(sample), sample);
    expect(rows.map(r => r.group.title)).toEqual(['Documents', 'Images', 'Audio & video', 'Spreadsheets & data']);
    expect(rows.map(r => r.formats)).toEqual([['pdf', 'docx'], ['png', 'jpg'], ['mp3', 'mp4'], ['csv', 'json']]);
  });
  it('skips empty groups', () => {
    const rows = indexRows(['jpg'], sample);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.group.title).toBe('Images');
  });
});

describe('optionFields', () => {
  it('returns options that apply to the target', () => {
    expect(optionFields('png', 'jpg', sample).map(o => o.name)).toEqual(['quality']);
  });
  it('respects the sources restriction', () => {
    expect(optionFields('pdf', 'png', sample).map(o => o.name)).toEqual(['dpi']);
    expect(optionFields('docx', 'png', sample)).toEqual([]);
  });
});

describe('formatBytes', () => {
  it('formats sizes', () => {
    expect(formatBytes(500)).toBe('500 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB');
    expect(formatBytes(200 * 1024 * 1024)).toBe('200 MB');
  });
});
