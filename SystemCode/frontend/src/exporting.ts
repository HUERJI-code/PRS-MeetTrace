import { describeError, type ApiError } from './api/client';

export type ExportFormat = 'json' | 'txt';

export const FORMATS: Array<{ value: ExportFormat; label: string; hint: string }> = [
  { value: 'txt', label: 'Text', hint: 'Readable transcript with times, speakers and summary sources.' },
  { value: 'json', label: 'JSON', hint: 'Complete structured data for other tools or archiving.' },
];

export function exportErrorMessage(error: ApiError): string {
  // An older server without the export routes answers with the base 404.
  if (error.status === 404 && error.code === 'invalid_request') return 'Export is not available on this server yet.';
  if (error.code === 'version_conflict') return 'The transcript or summary changed. Reload the page to export the current version.';
  return describeError(error.code);
}

/** Same-origin download; the server's Content-Disposition names the file. */
export function startDownload(url: string): void {
  const link = document.createElement('a');
  link.href = url;
  link.download = '';
  link.rel = 'noopener';
  document.body.append(link);
  link.click();
  link.remove();
}
