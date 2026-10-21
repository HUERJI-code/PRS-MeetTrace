import { formatBytes } from './format';

// Mirrors the frozen public AudioPolicy (contract 1.0.0). These are early hints only:
// the backend still decodes and validates every upload.
export const ACCEPTED_EXTENSIONS = ['wav', 'flac', 'mp3', 'm4a'] as const;
export const MAX_UPLOAD_BYTES = 209_715_200;
export const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.map((e) => `.${e}`).join(',');

/** Problem with the chosen file, or null when it may be uploaded. */
export function checkFile(file: File): string | null {
  const extension = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : '';
  if (!(ACCEPTED_EXTENSIONS as readonly string[]).includes(extension)) {
    return 'Choose a WAV, FLAC, MP3 or M4A recording.';
  }
  if (file.size === 0) return 'This file is empty.';
  if (file.size > MAX_UPLOAD_BYTES) {
    return `This file is ${formatBytes(file.size)}; the limit is ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  }
  return null;
}
