import { useRef, useState, type DragEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileAudio, UploadCloud, X } from 'lucide-react';
import { ApiError, api, describeError } from '../api/client';
import { formatBytes } from '../format';
import { Banner, Button, Card } from '../ui';
import { ACCEPT_ATTRIBUTE, MAX_UPLOAD_BYTES, checkFile } from '../upload';

export default function UploadCard() {
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);

  const choose = (chosen: File | undefined) => {
    if (!chosen) return;
    const issue = checkFile(chosen);
    setProblem(issue);
    setFile(issue ? null : chosen);
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files[0]);
  };

  const submit = async () => {
    if (!file) return;
    setProblem(null);
    setProgress(0);
    try {
      const accepted = await api.upload(file, title, setProgress);
      navigate(`/meetings/${encodeURIComponent(accepted.meeting_id)}`);
    } catch (error) {
      setProblem(describeError(error instanceof ApiError ? error.code : 'invalid_response'));
      setProgress(null);
    }
  };

  const uploading = progress !== null;

  return (
    <Card title="Upload a recording">
      <div className="stack">
        {file ? (
          <div className="file-chip">
            <FileAudio size={20} aria-hidden />
            <div className="grow">
              <div className="name">{file.name}</div>
              <div className="subtle">{formatBytes(file.size)}</div>
            </div>
            {!uploading && (
              <Button variant="ghost" icon={X} aria-label="Remove file" onClick={() => setFile(null)} />
            )}
          </div>
        ) : (
          <div
            className={`dropzone ${dragging ? 'dragging' : ''}`.trim()}
            role="button"
            tabIndex={0}
            onClick={() => input.current?.click()}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && input.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <UploadCloud size={28} aria-hidden />
            <strong>Drop an English meeting recording here, or click to choose</strong>
            <span className="subtle">WAV, FLAC, MP3 or M4A · up to {formatBytes(MAX_UPLOAD_BYTES)} and 60 minutes</span>
          </div>
        )}
        <input
          ref={input}
          type="file"
          accept={ACCEPT_ATTRIBUTE}
          className="sr-only"
          aria-label="Recording file"
          onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ''; }}
        />
        {problem && <Banner tone="danger">{problem}</Banner>}
        <div className="upload-actions">
          <div className="field">
            <label htmlFor="meeting-title">Title (optional)</label>
            <input id="meeting-title" className="input" maxLength={200} placeholder="Defaults to the file name"
                   value={title} disabled={uploading} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <Button variant="primary" icon={UploadCloud} disabled={!file || uploading} onClick={submit}>
            {uploading ? 'Uploading…' : 'Upload'}
          </Button>
        </div>
        {uploading && (
          <div className="progress" role="progressbar" aria-label="Upload progress"
               aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)}>
            <div style={{ width: `${Math.round(progress * 100)}%` }} />
          </div>
        )}
      </div>
    </Card>
  );
}
