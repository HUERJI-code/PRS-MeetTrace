import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ApiError, api } from '../api/client';
import { V, status } from '../test/fixtures';
import { MAX_UPLOAD_BYTES } from '../upload';
import UploadCard from './UploadCard';

function Landed() {
  const { meetingId } = useParams();
  return <p>Landed on {meetingId}</p>;
}

function renderCard() {
  return render(
    <MemoryRouter>
      <Routes>
        <Route path="/" element={<UploadCard />} />
        <Route path="/meetings/:meetingId" element={<Landed />} />
      </Routes>
    </MemoryRouter>,
  );
}

function sized(name: string, size: number) {
  const file = new File(['x'], name);
  Object.defineProperty(file, 'size', { value: size });
  return file;
}

describe('UploadCard', () => {
  it('rejects unsupported and oversized files before uploading', async () => {
    const upload = vi.spyOn(api, 'upload');
    renderCard();
    const picker = screen.getByLabelText('Recording file');
    await userEvent.upload(picker, new File(['x'], 'notes.txt'), { applyAccept: false });
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a WAV, FLAC, MP3 or M4A recording.');
    await userEvent.upload(picker, sized('long.wav', MAX_UPLOAD_BYTES + 1));
    expect(screen.getByRole('alert')).toHaveTextContent('the limit is 200 MB');
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
    expect(upload).not.toHaveBeenCalled();
  });

  it('uploads with a title, shows measured progress and opens the meeting', async () => {
    let report: ((f: number) => void) | undefined;
    let finish: (() => void) | undefined;
    vi.spyOn(api, 'upload').mockImplementation((_file, _title, onProgress) => new Promise((resolve) => {
      report = onProgress;
      finish = () => resolve({ ...V, meeting_id: 'mtg_9', status: status('mtg_9', { stage: 'upload' }),
                              status_url: '/api/v1/meetings/mtg_9/status' });
    }));
    renderCard();
    await userEvent.upload(screen.getByLabelText('Recording file'), new File(['abc'], 'sync.m4a'));
    expect(screen.getByText('sync.m4a')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Title (optional)'), 'Weekly sync');
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(api.upload).toHaveBeenCalledWith(expect.any(File), 'Weekly sync', expect.any(Function));
    const bar = screen.getByRole('progressbar', { name: 'Upload progress' });
    expect(bar).toHaveAttribute('aria-valuenow', '0');
    report?.(0.4);
    expect(await screen.findByRole('progressbar')).toHaveAttribute('aria-valuenow', '40');
    finish?.();
    expect(await screen.findByText('Landed on mtg_9')).toBeInTheDocument();
  });

  it('shows the mapped server error and allows another attempt', async () => {
    vi.spyOn(api, 'upload').mockRejectedValue(new ApiError('unsupported_audio', 'raw', 415));
    renderCard();
    await userEvent.upload(screen.getByLabelText('Recording file'), new File(['abc'], 'clip.wav'));
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('not a supported recording');
    expect(screen.getByRole('button', { name: 'Upload' })).toBeEnabled();
  });

  it('accepts a dropped file', async () => {
    renderCard();
    const zone = screen.getByRole('button', { name: /Drop an English meeting recording/ });
    const file = new File(['abc'], 'drop.flac');
    const { fireEvent } = await import('@testing-library/react');
    fireEvent.drop(zone, { dataTransfer: { files: [file] } });
    expect(await screen.findByText('drop.flac')).toBeInTheDocument();
  });
});
