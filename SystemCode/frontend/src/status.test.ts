import { describe, expect, it } from 'vitest';
import { formatBytes, formatTime } from './format';
import { isActive, stepStates } from './status';
import { status } from './test/fixtures';
import { MAX_UPLOAD_BYTES, checkFile } from './upload';

describe('stepStates', () => {
  it('marks earlier stages done and the current one in progress', () => {
    expect(stepStates(status('m', { stage: 'asr', status: 'processing' }))).toEqual(
      ['done', 'done', 'done', 'current', 'pending', 'pending', 'pending', 'pending']);
  });

  it('marks the failing stage and all stages when done', () => {
    expect(stepStates(status('m', { stage: 'audio', status: 'failed' }))[1]).toBe('failed');
    expect(stepStates(status('m', { stage: 'summary', status: 'partial_success' }))[7]).toBe('failed');
    expect(new Set(stepStates(status('m', { stage: 'done', status: 'completed' })))).toEqual(new Set(['done']));
  });

  it('treats only queued and processing as active', () => {
    expect(isActive(status('m', { status: 'queued' }))).toBe(true);
    expect(isActive(status('m', { status: 'processing' }))).toBe(true);
    expect(isActive(status('m', { status: 'partial_success' }))).toBe(false);
  });
});

describe('checkFile', () => {
  const sized = (name: string, size: number) => {
    const file = new File(['x'], name);
    Object.defineProperty(file, 'size', { value: size });
    return file;
  };

  it('accepts supported extensions case-insensitively up to the limit', () => {
    expect(checkFile(sized('a.WAV', 10))).toBeNull();
    expect(checkFile(sized('a.m4a', MAX_UPLOAD_BYTES))).toBeNull();
  });

  it('rejects other extensions, empty and oversized files', () => {
    expect(checkFile(sized('a.ogg', 10))).toMatch(/WAV, FLAC, MP3 or M4A/);
    expect(checkFile(sized('noextension', 10))).toMatch(/WAV/);
    expect(checkFile(sized('a.mp3', 0))).toBe('This file is empty.');
    expect(checkFile(sized('a.flac', MAX_UPLOAD_BYTES + 1))).toMatch(/limit is 200 MB/);
  });
});

describe('format', () => {
  it('formats bytes and original-timeline seconds', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(MAX_UPLOAD_BYTES)).toBe('200 MB');
    expect(formatTime(0)).toBe('0:00');
    expect(formatTime(754.9)).toBe('12:34');
    expect(formatTime(3723)).toBe('1:02:03');
  });
});
