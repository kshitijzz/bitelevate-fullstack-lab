'use client';

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import type { KeyboardEvent, PointerEvent } from 'react';
import { createPortal } from 'react-dom';
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Maximize,
  RotateCcw,
  RotateCw,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { apiFetch } from '@/lib/api';

export const PREVIEW_IMAGE_TYPES = [
  'image/jpeg',
  'image/png',
  'image/webp',
  'image/gif',
];

export interface PreviewAttachment {
  id: string;
  filename: string;
  content_type: string;
}

interface LightboxProps {
  endpoint: string;
  attachments: PreviewAttachment[];
  selectedId: string;
  onSelect: (id: string) => void;
  onClose: () => void;
}

type Dimensions = { width: number; height: number };

const TOOL_BUTTON =
  'inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg ' +
  'px-3 py-2 text-sm text-slate-200 hover:bg-slate-700 focus-visible:outline ' +
  'focus-visible:outline-2 focus-visible:outline-purple-400 ' +
  'disabled:cursor-not-allowed disabled:opacity-40';

const MAX_ZOOM = 4;
const ZOOM_STEP = 1.25;

export function isPreviewableImage(attachment: PreviewAttachment) {
  return PREVIEW_IMAGE_TYPES.includes(attachment.content_type);
}

/**
 * Request a fresh, authorized URL from FastAPI via the existing Next.js proxy.
 * Never proxy the image bytes or use the authenticated API client for S3 itself.
 */
export async function requestAttachmentUrl(
  endpoint: string,
  attachmentId: string,
  purpose: 'preview' | 'download',
  signal: AbortSignal,
): Promise<string> {
  const response = await apiFetch(
    `${endpoint}/${encodeURIComponent(attachmentId)}/${purpose}`,
    { signal },
  );

  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    if (
      data &&
      typeof data === 'object' &&
      'detail' in data &&
      typeof data.detail === 'string'
    ) {
      throw new Error(data.detail);
    }
    throw new Error(`Could not ${purpose} attachment (${response.status}).`);
  }

  const data: unknown = await response.json();

  if (
    !data ||
    typeof data !== 'object' ||
    !('url' in data) ||
    typeof data.url !== 'string'
  ) {
    throw new Error('Invalid signed attachment URL.');
  }

  const url = new URL(data.url);

  if (
    !['http:', 'https:'].includes(url.protocol) ||
    url.username ||
    url.password
  ) {
    throw new Error('Invalid signed attachment URL.');
  }

  return url.href;
}

/** S3's attachment Content-Disposition forces cross-origin downloads. */
export function startAttachmentDownload(url: string, filename: string) {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.referrerPolicy = 'no-referrer';
  anchor.rel = 'noopener noreferrer';

  // A native modal makes the rest of the document inert while open.
  const container =
    document.querySelector('dialog[data-attachment-lightbox][open]') ??
    document.body;
  container.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

function ImagePreview({
  attachment,
  endpoint,
}: {
  attachment: PreviewAttachment;
  endpoint: string;
}) {
  const stageRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{
    pointerId: number;
    x: number;
    y: number;
    left: number;
    top: number;
  } | null>(null);

  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [natural, setNatural] = useState<Dimensions | null>(null);
  const [viewport, setViewport] = useState<Dimensions>({ width: 0, height: 0 });
  // null means fit-to-viewport; 1 is original image size in CSS pixels.
  const [zoom, setZoom] = useState<number | null>(null);
  const [rotation, setRotation] = useState(0);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setUrl(null);
    setError(null);
    setNatural(null);

    void (async () => {
      try {
        const previewUrl = await requestAttachmentUrl(
          endpoint,
          attachment.id,
          'preview',
          controller.signal,
        );
        if (!controller.signal.aborted) setUrl(previewUrl);
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Could not load preview.');
        }
      }
    })();

    return () => controller.abort();
  }, [endpoint, attachment.id, attempt]);

  useLayoutEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;

    const update = () => {
      const width = stage.clientWidth;
      const height = stage.clientHeight;
      setViewport((old) =>
        old.width === width && old.height === height
          ? old
          : { width, height },
      );
    };

    update();
    const observer = new ResizeObserver(update);
    observer.observe(stage);
    return () => observer.disconnect();
  }, []);

  const sideways = rotation % 180 !== 0;
  const rotatedWidth = natural ? (sideways ? natural.height : natural.width) : 0;
  const rotatedHeight = natural ? (sideways ? natural.width : natural.height) : 0;

  const fitScale =
    rotatedWidth > 0 && rotatedHeight > 0 && viewport.width > 0 && viewport.height > 0
      ? Math.min(1, viewport.width / rotatedWidth, viewport.height / rotatedHeight)
      : 1;
  const scale = zoom ?? fitScale;
  const minimumZoom = Math.min(0.1, fitScale);
  const canvasWidth = Math.max(viewport.width, Math.ceil(rotatedWidth * scale));
  const canvasHeight = Math.max(viewport.height, Math.ceil(rotatedHeight * scale));
  const isFitMode = zoom === null;
  const canPan =
    !isFitMode &&
    (canvasWidth > viewport.width || canvasHeight > viewport.height);
  const ready =
    natural !== null &&
    viewport.width > 0 &&
    viewport.height > 0 &&
    !error;

  // Center the image after changing scale, rotation or viewport constraints.
  useLayoutEffect(() => {
    const stage = stageRef.current;
    if (!stage || !ready) return;

    // Fit mode must not introduce scroll offsets or scrollbar resize loops.
    if (isFitMode) {
      stage.scrollLeft = 0;
      stage.scrollTop = 0;
      return;
    }

    stage.scrollLeft = Math.max(0, (stage.scrollWidth - stage.clientWidth) / 2);
    stage.scrollTop = Math.max(0, (stage.scrollHeight - stage.clientHeight) / 2);
  }, [canvasWidth, canvasHeight, rotation, scale, ready, isFitMode]);

  function adjustZoom(factor: number) {
    setZoom((old) =>
      Math.max(minimumZoom, Math.min(MAX_ZOOM, (old ?? fitScale) * factor)),
    );
  }

  function beginPan(event: PointerEvent<HTMLDivElement>) {
    // Touch users pan using native scrolling; mouse/pen users drag.
    if (!ready || !canPan || event.pointerType === 'touch' || event.button !== 0) {
      return;
    }
    const stage = event.currentTarget;
    // Keep native scrollbars usable.
    if (
      event.clientX >= stage.getBoundingClientRect().left + stage.clientWidth ||
      event.clientY >= stage.getBoundingClientRect().top + stage.clientHeight
    ) {
      return;
    }
    event.preventDefault();
    stage.setPointerCapture(event.pointerId);
    dragRef.current = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      left: stage.scrollLeft,
      top: stage.scrollTop,
    };
    setDragging(true);
  }

  function movePan(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    event.currentTarget.scrollLeft = drag.left - (event.clientX - drag.x);
    event.currentTarget.scrollTop = drag.top - (event.clientY - drag.y);
  }

  function endPan(event: PointerEvent<HTMLDivElement>) {
    if (dragRef.current?.pointerId !== event.pointerId) return;
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setDragging(false);
  }

  return (
    <>
      <div
        ref={stageRef}
        role="region"
        aria-label="Image preview viewport"
        tabIndex={0}
        className={`relative min-h-0 min-w-0 flex-1 overscroll-contain bg-slate-950
          focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2
          focus-visible:outline-purple-400
          ${isFitMode ? 'overflow-hidden' : 'overflow-auto'}
          ${ready && canPan ? (dragging ? 'cursor-grabbing' : 'cursor-grab') : ''}`}
        onPointerDown={beginPan}
        onPointerMove={movePan}
        onPointerUp={endPan}
        onPointerCancel={endPan}
        onLostPointerCapture={endPan}
      >
        {url && !error && (
          <div
            className="relative select-none overflow-hidden"
            style={{
              width: isFitMode ? '100%' : canvasWidth,
              height: isFitMode ? '100%' : canvasHeight,
              minWidth: '100%',
              minHeight: '100%',
            }}
          >
            {/* Use the original signed image; Next Image would proxy private URLs. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={url}
              alt={attachment.filename}
              draggable={false}
              referrerPolicy="no-referrer"
              onLoad={(event) => {
                const image = event.currentTarget;
                setNatural({ width: image.naturalWidth, height: image.naturalHeight });
              }}
              onError={() => {
                setNatural(null);
                setError('Could not open image. Retry to request a fresh preview URL.');
              }}
              className="pointer-events-none absolute left-1/2 top-1/2 max-w-none select-none"
              style={{
                visibility: ready ? 'visible' : 'hidden',
                width: natural ? natural.width * scale : 1,
                height: natural ? natural.height * scale : 1,
                transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
              }}
            />
          </div>
        )}

        {!ready && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-5 text-center">
            {error ? (
              <>
                <p role="alert" className="text-sm text-red-300">{error}</p>
                <button
                  type="button"
                  onClick={() => {
                    setZoom(null);
                    setRotation(0);
                    setAttempt((old) => old + 1);
                  }}
                  className="rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-500"
                >
                  Retry preview
                </button>
              </>
            ) : (
              <p role="status" className="text-sm text-slate-300">Loading image preview…</p>
            )}
          </div>
        )}
      </div>

      <div
        role="group"
        aria-label="Image adjustments"
        className="flex shrink-0 flex-wrap items-center justify-center gap-1 border-t border-slate-800 bg-slate-900 px-2 py-2 sm:gap-2"
      >
        <button type="button" className={TOOL_BUTTON}
          aria-label="Zoom out" title="Zoom out"
          disabled={!ready || scale <= minimumZoom}
          onClick={() => adjustZoom(1 / ZOOM_STEP)}>
          <ZoomOut className="h-5 w-5" aria-hidden="true" />
        </button>
        <span className="min-w-12 text-center text-sm tabular-nums text-slate-200" aria-live="polite">
          {ready ? `${Number((scale * 100).toPrecision(3))}%` : '—'}
        </span>
        <button type="button" className={TOOL_BUTTON}
          aria-label="Zoom in" title="Zoom in"
          disabled={!ready || scale >= MAX_ZOOM}
          onClick={() => adjustZoom(ZOOM_STEP)}>
          <ZoomIn className="h-5 w-5" aria-hidden="true" />
        </button>
        <button type="button" className={TOOL_BUTTON}
          disabled={!ready} aria-label="Fit image to viewport" aria-pressed={zoom === null}
          title="Fit image to viewport"
          onClick={() => setZoom(null)}>
          <Maximize className="h-4 w-4" aria-hidden="true" /> Fit
        </button>
        <button type="button" className={TOOL_BUTTON}
          disabled={!ready} aria-label="View original resolution" aria-pressed={zoom === 1}
          title="Original resolution (100%)"
          onClick={() => setZoom(1)}>
          100%
        </button>
        <button type="button" className={TOOL_BUTTON}
          disabled={!ready} aria-label="Rotate counterclockwise" title="Rotate counterclockwise"
          onClick={() => setRotation((old) => (old + 270) % 360)}>
          <RotateCcw className="h-5 w-5" aria-hidden="true" />
        </button>
        <button type="button" className={TOOL_BUTTON}
          disabled={!ready} aria-label="Rotate clockwise" title="Rotate clockwise"
          onClick={() => setRotation((old) => (old + 90) % 360)}>
          <RotateCw className="h-5 w-5" aria-hidden="true" />
        </button>
        {natural && (
          <span className="text-xs text-slate-400">{natural.width} × {natural.height} px</span>
        )}
      </div>
    </>
  );
}

export default function AttachmentLightbox({
  endpoint,
  attachments,
  selectedId,
  onSelect,
  onClose,
}: LightboxProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const previousRef = useRef<HTMLButtonElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const downloadRef = useRef<AbortController | null>(null);
  const titleId = useId();
  const helpId = useId();
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  const images = attachments.filter(isPreviewableImage);
  const index = images.findIndex((attachment) => attachment.id === selectedId);
  const current = images[index];

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    // Native showModal supplies modal semantics and makes the background inert.
    const previousFocus = document.activeElement;
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    dialog.showModal();
    closeRef.current?.focus({ preventScroll: true });

    return () => {
      if (dialog.open) dialog.close();
      document.body.style.overflow = oldOverflow;
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) {
        previousFocus.focus({ preventScroll: true });
      }
    };
  }, []);

  useEffect(() => () => downloadRef.current?.abort(), []);

  function cycle(direction: -1 | 1) {
    if (images.length < 2 || index < 0) return;
    const nextIndex = (index + direction + images.length) % images.length;
    setDownloadError(null);
    // ImagePreview remounts, so move focus to a persistent navigation control.
    (direction === -1 ? previousRef : nextRef).current?.focus({ preventScroll: true });
    onSelect(images[nextIndex].id);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }

    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      event.stopPropagation();
      if (!event.repeat) cycle(event.key === 'ArrowLeft' ? -1 : 1);
      return;
    }

    if (event.key === 'Tab') {
      // Explicit wraparound in addition to the native dialog's modal focus handling.
      const focusable = Array.from(
        event.currentTarget.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => element.getClientRects().length > 0);
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;

      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  }

  async function downloadCurrent() {
    if (!current || downloadRef.current) return;
    const attachment = current;
    const controller = new AbortController();
    downloadRef.current = controller;
    setDownloading(true);
    setDownloadError(null);

    try {
      const url = await requestAttachmentUrl(endpoint, attachment.id, 'download', controller.signal);
      if (!controller.signal.aborted) startAttachmentDownload(url, attachment.filename);
    } catch (err) {
      if (!controller.signal.aborted) {
        setDownloadError(err instanceof Error ? err.message : 'Download failed.');
      }
    } finally {
      if (downloadRef.current === controller) downloadRef.current = null;
      if (!controller.signal.aborted) setDownloading(false);
    }
  }

  return createPortal(
    <dialog
      ref={dialogRef}
      data-attachment-lightbox
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={helpId}
      className="fixed inset-0 m-auto h-[100dvh] max-h-none w-full max-w-none flex-col overflow-hidden rounded-none border-0 bg-slate-900 p-0 text-white shadow-2xl backdrop:bg-black/80 open:flex sm:h-[94dvh] sm:w-[96vw] sm:rounded-xl sm:border sm:border-slate-700"
      onKeyDown={handleKeyDown}
      onCancel={(event) => {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}
      onClick={(event) => event.stopPropagation()}
    >
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-800 p-3 sm:px-5">
        <div className="min-w-0 flex-1">
          <h2 id={titleId} className="break-all text-sm font-semibold sm:text-base">
            {current?.filename ?? 'Image preview'}
          </h2>
          {current && (
            <p aria-live="polite" aria-atomic="true" className="mt-1 text-xs text-slate-400">
              {index + 1} of {images.length} images
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button type="button" className={TOOL_BUTTON}
            aria-label="Download image" title="Download image"
            aria-disabled={downloading || !current}
            disabled={!current}
            onClick={() => void downloadCurrent()}>
            <Download className="h-5 w-5" aria-hidden="true" />
            <span className="hidden sm:inline">{downloading ? 'Preparing…' : 'Download'}</span>
          </button>
          <button ref={closeRef} type="button" className={TOOL_BUTTON}
            aria-label="Close image preview" title="Close image preview (Esc)" onClick={onClose}>
            <X className="h-6 w-6" aria-hidden="true" />
          </button>
        </div>
      </header>

      {current ? (
        <>
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-800 px-3 py-1">
            <button type="button" className={TOOL_BUTTON}
              ref={previousRef} disabled={images.length < 2} aria-label="Previous image"
              onClick={() => cycle(-1)}>
              <ChevronLeft className="h-5 w-5" aria-hidden="true" /> Previous
            </button>
            <button type="button" className={TOOL_BUTTON}
              ref={nextRef} disabled={images.length < 2} aria-label="Next image"
              onClick={() => cycle(1)}>
              Next <ChevronRight className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>

          {/* Remount on navigation to reset zoom/rotation and abort stale requests. */}
          <ImagePreview key={current.id} attachment={current} endpoint={endpoint} />
        </>
      ) : (
        <p role="status" className="flex flex-1 items-center justify-center p-4 text-slate-300">
          This image is no longer available.
        </p>
      )}

      {downloadError && (
        <p role="alert" className="shrink-0 px-4 py-2 text-center text-sm text-red-300">{downloadError}</p>
      )}
      <p id={helpId} className="shrink-0 px-3 py-2 text-center text-xs text-slate-400">
        Drag or scroll to pan · Left/Right arrows to navigate · Esc to close
      </p>
    </dialog>,
    document.body,
  );
}
