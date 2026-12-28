'use client';

import { useEffect, useRef, useState } from 'react';
import { Download, FileText, Image as ImageIcon, Paperclip, UploadCloud } from 'lucide-react';
import AttachmentLightbox, {
  isPreviewableImage,
  requestAttachmentUrl,
  startAttachmentDownload,
} from '@/components/AttachmentLightbox';

import { apiFetch, refreshSession } from '@/lib/api';

const MAX_FILE_SIZE = 10 * 1024 * 1024;
const ALLOWED_TYPES = [
  'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'application/pdf',
];

interface Attachment {
  id: string;
  task_id: string;
  uploaded_by: string | null;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
}

interface Props {
  taskId: string;
  canEdit: boolean;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function errorDetail(data: unknown, fallback: string): string {
  if (data && typeof data === 'object' && 'detail' in data &&
      typeof data.detail === 'string') return data.detail;
  return fallback;
}

// XMLHttpRequest exposes actual browser-to-proxy upload progress.
function sendFile(
  url: string,
  file: File,
  signal: AbortSignal,
  onProgress: (percent: number) => void,
): Promise<{ status: number; data: unknown }> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Upload cancelled', 'AbortError'));
      return;
    }
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const cleanup = () => signal.removeEventListener('abort', abort);

    xhr.open('POST', url);
    xhr.responseType = 'json';
    xhr.timeout = 120_000;
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.round(event.loaded / event.total * 100));
      }
    };
    xhr.onload = () => {
      cleanup();
      resolve({ status: xhr.status, data: xhr.response });
    };
    xhr.onerror = () => {
      cleanup();
      reject(new Error('Upload failed due to a network error.'));
    };
    xhr.ontimeout = () => {
      cleanup();
      reject(new Error('Upload timed out. Refresh the attachment list before retrying.'));
    };
    xhr.onabort = () => {
      cleanup();
      reject(new DOMException('Upload cancelled', 'AbortError'));
    };

    signal.addEventListener('abort', abort, { once: true });
    const form = new FormData();
    form.append('file', file);
    // Do not set Content-Type manually; the browser supplies the multipart boundary.
    xhr.send(form);
  });
}

export default function TaskAttachments({ taskId, canEdit }: Props) {
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [upload, setUpload] = useState<{ name: string; progress: number } | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const uploadRef = useRef<AbortController | null>(null);
  const downloadRef = useRef<AbortController | null>(null);

  const endpoint = `/api/v1/tasks/${encodeURIComponent(taskId)}/attachments`;
  const uploadUrl = `/api/backend/tasks/${encodeURIComponent(taskId)}/attachments`;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setListError(null);
    void (async () => {
      try {
        const response = await apiFetch(endpoint, { signal: controller.signal });
        if (!response.ok) throw new Error('Could not load attachments.');
        const data: Attachment[] = await response.json();
        if (!controller.signal.aborted) setAttachments(data);
      } catch (err) {
        if (!controller.signal.aborted) {
          setListError(err instanceof Error ? err.message : 'Could not load attachments.');
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [endpoint, retry]);

  useEffect(() => () => {
    uploadRef.current?.abort();
    downloadRef.current?.abort();
  }, []);

  async function uploadFile(file: File) {
    if (!canEdit || loading || uploadRef.current) return;
    setError(null);
    if (file.size === 0) {
      setError('Empty files are not allowed.');
      return;
    }
    if (file.size > MAX_FILE_SIZE) {
      setError('File size exceeds the 10 MB limit.');
      return;
    }
    if (!ALLOWED_TYPES.includes(file.type)) {
      setError('Choose a JPEG, PNG, WEBP, GIF or PDF file.');
      return;
    }
    const controller = new AbortController();
    uploadRef.current = controller;
    const signal = controller.signal;
    setUpload({ name: file.name, progress: 0 });
    const progress = (value: number) => {
      if (!signal.aborted) setUpload({ name: file.name, progress: value });
    };
    try {
      let response = await sendFile(uploadUrl, file, signal, progress);
      if (response.status === 401 && !signal.aborted) {
        if (!await refreshSession()) {
          if (!signal.aborted) window.location.replace('/login');
          return;
        }
        if (signal.aborted) return;
        progress(0);
        response = await sendFile(uploadUrl, file, signal, progress);
      }
      if (signal.aborted) return;
      if (response.status === 401) {
        window.location.replace('/login');
        return;
      }
      if (response.status !== 201) {
        throw new Error(errorDetail(response.data, `Upload failed (${response.status}).`));
      }
      const attachment = response.data as Attachment | null;
      if (!attachment || typeof attachment.id !== 'string') {
        setRetry((old) => old + 1);
        return;
      }
      setAttachments((previous) => [attachment, ...previous.filter(a => a.id !== attachment.id)]);
    } catch (err) {
      if (!signal.aborted) setError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      if (uploadRef.current === controller) uploadRef.current = null;
      if (!signal.aborted) setUpload(null);
    }
  }

  async function download(attachment: Attachment) {
    if (downloadRef.current) return;

    const controller = new AbortController();
    downloadRef.current = controller;
    setDownloading(attachment.id);
    setError(null);

    try {
      const url = await requestAttachmentUrl(
        endpoint, attachment.id, 'download', controller.signal,
      );
      if (!controller.signal.aborted) {
        startAttachmentDownload(url, attachment.filename);
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : 'Download failed.');
      }
    } finally {
      if (downloadRef.current === controller) downloadRef.current = null;
      if (!controller.signal.aborted) setDownloading(null);
    }
  }

  const disabled = loading || !!upload || !!listError;

  return (
    <section className="mt-6 border-t border-slate-800 pt-5">
      <h3 className="flex items-center gap-2 font-semibold text-white">
        <Paperclip className="h-5 w-5 text-purple-400" />
        Attachments ({attachments.length})
      </h3>
      {canEdit && (
        <div
          onDragOver={(event) => {
            event.preventDefault();
            event.stopPropagation();
            if (!disabled) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            event.stopPropagation();
            setDragging(false);
            if (disabled) return;
            if (event.dataTransfer.files.length !== 1) {
              setError('Please upload one file at a time.');
              return;
            }
            void uploadFile(event.dataTransfer.files[0]);
          }}
          className={`mt-3 rounded-lg border-2 border-dashed p-5 text-center transition-colors ${
            dragging ? 'border-purple-400 bg-purple-500/10' : 'border-slate-700 bg-slate-950'
          } ${disabled ? 'opacity-60' : ''}`}
        >
          <UploadCloud className="mx-auto mb-2 h-7 w-7 text-purple-400" aria-hidden="true" />
          <p className="text-sm text-slate-200">Drag and drop a file here</p>
          <button type="button" disabled={disabled} onClick={() => inputRef.current?.click()}
            className="mt-2 rounded-lg bg-purple-600 px-4 py-2 text-sm text-white hover:bg-purple-500 disabled:cursor-not-allowed">
            Choose file
          </button>
          <input ref={inputRef} type="file" accept={ALLOWED_TYPES.join(',')} hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = '';
              if (file && !disabled) void uploadFile(file);
            }} />
          <p className="mt-2 text-xs text-slate-400">JPEG, PNG, WEBP, GIF or PDF · Max 10 MB</p>
        </div>
      )}
      {upload && (
        <div className="mt-3 rounded-lg bg-slate-950 p-3" aria-live="polite">
          <div className="flex justify-between gap-2 text-xs text-slate-300">
            <span className="min-w-0 break-all">{upload.progress === 100 ? 'Processing' : 'Uploading'} {upload.name}</span>
            <span>{upload.progress}%</span>
          </div>
          <div role="progressbar" aria-label="Attachment upload progress" aria-valuenow={upload.progress}
            aria-valuemin={0} aria-valuemax={100} className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
            <div className="h-full rounded-full bg-purple-500 transition-all" style={{ width: `${upload.progress}%` }} />
          </div>
        </div>
      )}
      {loading && <p className="mt-3 text-sm text-slate-400">Loading attachments...</p>}
      {listError && (
        <div role="alert" className="mt-3 text-sm text-red-400">
          {listError}{' '}
          <button type="button" onClick={() => setRetry(old => old + 1)} className="underline">Retry</button>
        </div>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {!loading && !listError && attachments.length === 0 && (
        <p className="mt-3 text-sm text-slate-500">No attachments yet.</p>
      )}
      <ul className="mt-3 space-y-2">
        {attachments.map(attachment => (
          <li key={attachment.id} className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-950 p-3">
            {isPreviewableImage(attachment) ? (
              <button
                type="button"
                onClick={(event) => {
                  // Preserve the exact trigger for focus restoration after close.
                  event.currentTarget.focus({ preventScroll: true });
                  setPreviewId(attachment.id);
                }}
                aria-label={`Preview ${attachment.filename}`}
                aria-haspopup="dialog"
                className="flex min-w-0 flex-1 items-center gap-3 rounded text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-purple-400"
              >
                <ImageIcon className="h-5 w-5 shrink-0 text-purple-400" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="break-all text-sm text-purple-300 hover:underline">{attachment.filename}</p>
                  <p className="text-xs text-slate-400">{formatSize(attachment.size_bytes)} · Preview image</p>
                </div>
              </button>
            ) : (
              <>
                <FileText className="h-5 w-5 shrink-0 text-purple-400" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <p className="break-all text-sm text-slate-200">{attachment.filename}</p>
                  <p className="text-xs text-slate-400">{formatSize(attachment.size_bytes)}</p>
                </div>
              </>
            )}
            <button type="button" onClick={() => void download(attachment)} disabled={downloading !== null}
              aria-label={`Download ${attachment.filename}`}
              className="rounded p-2 text-slate-300 hover:bg-slate-800 disabled:opacity-50">
              {downloading === attachment.id ? <span className="text-xs">Wait...</span> : <Download className="h-4 w-4" />}
            </button>
          </li>
        ))}
      </ul>
      {previewId !== null && (
        <AttachmentLightbox
          endpoint={endpoint}
          attachments={attachments}
          selectedId={previewId}
          onSelect={setPreviewId}
          onClose={() => setPreviewId(null)}
        />
      )}
    </section>
  );
}
