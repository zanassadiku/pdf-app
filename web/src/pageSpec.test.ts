import { describe, expect, it } from 'vitest';
import { orderToSpec, parsePages, parseRotations, rotationsToSpec, toSpec } from './pageSpec';

describe('toSpec', () => {
  it('collapses sorted unique pages into ranges', () => {
    expect(toSpec([1, 2, 3, 5, 8, 9])).toBe('1-3,5,8-9');
  });
  it('empty, single page, pairs', () => {
    expect(toSpec([])).toBe('');
    expect(toSpec([4])).toBe('4');
    expect(toSpec([2, 4])).toBe('2,4');
    expect(toSpec([6, 7])).toBe('6-7');
  });
  it('sorts and dedupes first', () => {
    expect(toSpec([9, 1, 3, 2, 8, 5])).toBe('1-3,5,8-9');
    expect(toSpec([3, 3, 1, 1, 2])).toBe('1-3');
  });
  it('ignores anything that is not a page number', () => {
    expect(toSpec([0, -1, 1.5, Number.NaN, 2])).toBe('2');
  });
});

describe('orderToSpec', () => {
  it('keeps the order, collapsing only ascending runs', () => {
    expect(orderToSpec([3, 4, 5, 1])).toBe('3-5,1');
    expect(orderToSpec([1, 2, 3, 4])).toBe('1-4');
  });
  it('descending order stays page by page', () => {
    expect(orderToSpec([5, 4, 3, 2, 1])).toBe('5,4,3,2,1');
  });
  it('empty and single', () => {
    expect(orderToSpec([])).toBe('');
    expect(orderToSpec([7])).toBe('7');
  });
  it('mixed runs', () => {
    expect(orderToSpec([2, 3, 1, 7, 8, 9, 4])).toBe('2-3,1,7-9,4');
  });
});

describe('rotationsToSpec', () => {
  it('lists page:angle by page number, 270 sent as -90, 0 omitted', () => {
    expect(rotationsToSpec({ 1: 90, 4: 270 })).toBe('1:90,4:-90');
    expect(rotationsToSpec({ 4: 180, 2: 0, 1: 90 })).toBe('1:90,4:180');
    expect(rotationsToSpec({})).toBe('');
  });
  it('normalises any multiple of 90', () => {
    expect(rotationsToSpec({ 1: 360, 2: -90, 3: 450, 4: -180 })).toBe('2:-90,3:90,4:180');
  });
  it('every emitted part matches the backend rotations grammar', () => {
    const grammar = /^\d+:-?(?:90|180|270)$/;
    for (const part of rotationsToSpec({ 1: 90, 2: 180, 3: 270, 12: 90 }).split(',')) expect(part).toMatch(grammar);
  });
});

describe('parsePages (mirrors the backend page grammar)', () => {
  it('reads ranges, open ranges and single pages, in order, deduped', () => {
    expect(parsePages('1-3,5,8-', 10)).toEqual([1, 2, 3, 5, 8, 9, 10]);
    expect(parsePages('-3', 10)).toEqual([1, 2, 3]);
    expect(parsePages('3-5,1', 10)).toEqual([3, 4, 5, 1]);
    expect(parsePages('2,2,1-2', 10)).toEqual([2, 1]);
    expect(parsePages(' 1 - 2 , 4 ', 10)).toEqual([1, 2, 4]);
  });
  it('empty is no pages', () => {
    expect(parsePages('', 10)).toEqual([]);
    expect(parsePages('   ', 10)).toEqual([]);
  });
  it('null for anything the server would refuse', () => {
    for (const bad of ['abc', '1,,2', '5-3', '0', '11', '1-11', '1-2-3', ',']) expect(parsePages(bad, 10)).toBeNull();
  });
  it('round-trips with the builders', () => {
    expect(parsePages(toSpec([1, 2, 3, 5, 8, 9]), 9)).toEqual([1, 2, 3, 5, 8, 9]);
    expect(parsePages(orderToSpec([3, 4, 5, 1]), 5)).toEqual([3, 4, 5, 1]);
  });
});

describe('parseRotations', () => {
  it('reads page:angle pairs, normalised to 0..270', () => {
    expect(parseRotations('3:90,5:-90', 6)).toEqual({ 3: 90, 5: 270 });
    expect(parseRotations('1:180, 2:270', 6)).toEqual({ 1: 180, 2: 270 });
    expect(parseRotations('', 6)).toEqual({});
  });
  it('null when invalid or out of range', () => {
    for (const bad of ['3:45', '7:90', '0:90', 'x', '3:90,', '3']) expect(parseRotations(bad, 6)).toBeNull();
  });
  it('round-trips with rotationsToSpec', () => {
    expect(parseRotations(rotationsToSpec({ 1: 90, 4: 270 }), 4)).toEqual({ 1: 90, 4: 270 });
  });
});
