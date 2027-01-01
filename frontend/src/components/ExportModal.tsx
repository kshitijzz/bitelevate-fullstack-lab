
'use client';

import {
  useEffect,
  useRef,
  useState,
} from 'react';

import { apiFetch } from '@/lib/api';


// ============================================================
// Types
// ============================================================

type ReportFormat = 'CSV' | 'PDF';

type JobStatus =
  | 'PENDING'
  | 'PROCESSING'
  | 'COMPLETED'
  | 'FAILED';

type ExportState =
  | 'IDLE'
  | 'SUBMITTING'
  | 'POLLING'
  | 'DOWNLOADING'
  | 'SUCCESS'
  | 'ERROR';

interface ExportModalProps {
  isOpen: boolean;
  projectId: string;
  onClose: () => void;
}

interface ReportResponse {
  id: string;
  status: JobStatus;
  progress_pct: number;
}

interface JobStatusResponse {
  status: JobStatus;
  progress_pct: number;
}

interface TokenResponse {
  token: string;
  expires_at: string;
}

interface DownloadResponse {
  url: string;
  filename: string;
  expires_in: number;
}


// ============================================================
// Configuration
// ============================================================

const POLLING_INTERVAL_MS = 2000;

const MAX_POLLING_DURATION_MS = 10 * 60 * 1000;

const MAX_CONSECUTIVE_FAILURES = 3;


// ============================================================
// API response helper
// ============================================================

async function readResponse<T>(
  response: Response,
): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(
      () => null,
    );

    throw new Error(
      typeof body?.detail === 'string'
        ? body.detail
        : `Request failed (${response.status})`,
    );
  }

  return response.json() as Promise<T>;
}


// ============================================================
// Export modal
// ============================================================

export default function ExportModal({
  isOpen,
  projectId,
  onClose,
}: ExportModalProps) {

  const [format, setFormat] =
    useState<ReportFormat>('PDF');

  const [state, setState] =
    useState<ExportState>('IDLE');

  const [progress, setProgress] =
    useState(0);

  const [jobStatus, setJobStatus] =
    useState<JobStatus>('PENDING');

  const [error, setError] =
    useState<string | null>(null);

  const controllerRef =
    useRef<AbortController | null>(null);

  const timerRef =
    useRef<ReturnType<typeof setTimeout> | null>(
      null,
    );

  const closeButtonRef =
    useRef<HTMLButtonElement | null>(null);

  const dialogRef =
    useRef<HTMLDivElement | null>(null);


  // ==========================================================
  // Cancel polling and in-flight requests
  // ==========================================================

  function cancelOperation() {

    controllerRef.current?.abort();

    controllerRef.current = null;

    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }


  function handleClose() {

    cancelOperation();

    onClose();
  }


  // ==========================================================
  // Modal lifecycle
  // ==========================================================

  useEffect(() => {

    if (!isOpen) {
      return;
    }

    setState('IDLE');
    setProgress(0);
    setJobStatus('PENDING');
    setError(null);

    const previousFocus =
      document.activeElement as HTMLElement | null;

    const previousOverflow =
      document.body.style.overflow;

    document.body.style.overflow = 'hidden';

    closeButtonRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {

      if (event.key === 'Escape') {
        event.preventDefault();
        cancelOperation();
        onClose();
      }

      if (event.key === 'Tab') {

        const elements =
          dialogRef.current?.querySelectorAll<HTMLElement>(
            'button:not([disabled]), ' +
            'input:not([disabled]), ' +
            'select:not([disabled]), ' +
            '[tabindex="0"]',
          );

        if (!elements?.length) {
          return;
        }

        const first = elements[0];
        const last = elements[elements.length - 1];

        if (
          event.shiftKey &&
          document.activeElement === first
        ) {
          event.preventDefault();
          last.focus();
        } else if (
          !event.shiftKey &&
          document.activeElement === last
        ) {
          event.preventDefault();
          first.focus();
        }
      }
    }

    document.addEventListener(
      'keydown',
      handleKeyDown,
    );

    return () => {

      cancelOperation();

      document.removeEventListener(
        'keydown',
        handleKeyDown,
      );

      document.body.style.overflow =
        previousOverflow;

      previousFocus?.focus();
    };

  }, [isOpen, projectId, onClose]);


  // ==========================================================
  // Secure automatic download
  // ==========================================================

  async function downloadReport(
    reportId: string,
    signal: AbortSignal,
  ) {

    if (signal.aborted) {
      return;
    }

    setState('DOWNLOADING');

    const reportPath =
      `/api/v1/projects/${encodeURIComponent(projectId)}` +
      `/reports/${encodeURIComponent(reportId)}`;

    // Step 1: Request a secure download token.
    const tokenResponse = await apiFetch(
      `${reportPath}/token`,
      {
        method: 'POST',
        signal,
      },
    );

    const tokenData =
      await readResponse<TokenResponse>(
        tokenResponse,
      );

    if (signal.aborted) {
      return;
    }

    // Step 2: Exchange token for a presigned URL.
    const downloadResponse = await apiFetch(
      `${reportPath}/download`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          token: tokenData.token,
        }),
        signal,
      },
    );

    const downloadData =
      await readResponse<DownloadResponse>(
        downloadResponse,
      );

    if (signal.aborted) {
      return;
    }

    const url = new URL(downloadData.url);

    if (
      url.protocol !== 'http:' &&
      url.protocol !== 'https:'
    ) {
      throw new Error('Invalid download URL');
    }

    // Step 3: Trigger browser download.
    const link = document.createElement('a');

    link.href = url.toString();
    link.download = downloadData.filename;
    link.rel = 'noopener noreferrer';

    document.body.appendChild(link);

    try {
      link.click();
    } finally {
      link.remove();
    }

    setProgress(100);
    setState('SUCCESS');
  }


  // ==========================================================
  // Start export and poll job status
  // ==========================================================

  async function startExport() {

    // Prevent duplicate export requests.
    if (controllerRef.current !== null) {
      return;
    }

    const controller = new AbortController();

    controllerRef.current = controller;

    const signal = controller.signal;

    setState('SUBMITTING');
    setProgress(0);
    setJobStatus('PENDING');
    setError(null);

    function failOperation(cause: unknown) {

      if (signal.aborted) {
        return;
      }

      setError(
        cause instanceof Error
          ? cause.message
          : 'Report export failed',
      );

      setState('ERROR');

      cancelOperation();
    }

    try {

      // Request asynchronous report generation.
      const response = await apiFetch(
        `/api/v1/projects/${encodeURIComponent(projectId)}/reports`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ format }),
          signal,
        },
      );

      const report =
        await readResponse<ReportResponse>(
          response,
        );

      if (signal.aborted) {
        return;
      }

      setProgress(report.progress_pct);
      setJobStatus(report.status);
      setState('POLLING');

      const reportId = report.id;

      const startedAt = Date.now();

      let consecutiveFailures = 0;

      async function finishDownload() {

        await downloadReport(reportId, signal);

        if (!signal.aborted) {
          cancelOperation();
        }
      }

      function scheduleNextPoll() {

        if (signal.aborted) {
          return;
        }

        timerRef.current = setTimeout(
          pollJobStatus,
          POLLING_INTERVAL_MS,
        );
      }


      // ======================================================
      // Poll every two seconds without overlapping requests
      // ======================================================

      async function pollJobStatus() {

        timerRef.current = null;

        if (signal.aborted) {
          return;
        }

        if (
          Date.now() - startedAt >=
          MAX_POLLING_DURATION_MS
        ) {
          failOperation(
            new Error(
              'Report generation timed out. ' +
              'The background job may still be running.',
            ),
          );
          return;
        }

        let job: JobStatusResponse;

        try {

          const statusResponse = await apiFetch(
            `/api/v1/jobs/${encodeURIComponent(reportId)}/status`,
            {
              method: 'GET',
              signal,
            },
          );

          if (
            [400, 401, 403, 404, 422].includes(
              statusResponse.status,
            )
          ) {
            failOperation(
              new Error(
                `Unable to access export job (${statusResponse.status})`,
              ),
            );
            return;
          }

          job =
            await readResponse<JobStatusResponse>(
              statusResponse,
            );

          consecutiveFailures = 0;

        } catch (cause) {

          if (signal.aborted) {
            return;
          }

          consecutiveFailures += 1;

          if (
            consecutiveFailures >=
            MAX_CONSECUTIVE_FAILURES
          ) {
            failOperation(cause);
            return;
          }

          scheduleNextPoll();
          return;
        }

        if (signal.aborted) {
          return;
        }

        setJobStatus(job.status);

        setProgress(previous =>
          Math.max(
            previous,
            Math.min(100, Math.max(0, job.progress_pct)),
          ),
        );

        if (job.status === 'FAILED') {

          failOperation(
            new Error(
              'Report generation failed. Please try again.',
            ),
          );

          return;
        }

        if (job.status === 'COMPLETED') {

          try {
            await finishDownload();
          } catch (cause) {
            failOperation(cause);
          }

          return;
        }

        scheduleNextPoll();
      }

      // A fast worker may finish before the POST returns.
      if (report.status === 'COMPLETED') {

        await finishDownload();

      } else if (report.status === 'FAILED') {

        failOperation(
          new Error('Report generation failed'),
        );

      } else {

        scheduleNextPoll();
      }

    } catch (cause) {

      failOperation(cause);
    }
  }


  // ==========================================================
  // UI helpers
  // ==========================================================

  const isBusy =
    state === 'SUBMITTING' ||
    state === 'POLLING' ||
    state === 'DOWNLOADING';

  function getStatusMessage(): string {

    switch (state) {

      case 'IDLE':
        return 'Choose a format to export your sprint report.';

      case 'SUBMITTING':
        return 'Submitting export request...';

      case 'DOWNLOADING':
        return 'Preparing your secure download...';

      case 'SUCCESS':
        return 'Your report download has been initiated.';

      case 'ERROR':
        return error ?? 'Export failed.';

      case 'POLLING':

        if (jobStatus === 'PENDING') {
          return 'Waiting for a background worker...';
        }

        if (progress < 50) {
          return 'Generating sprint report...';
        }

        if (progress < 85) {
          return 'Uploading report to secure storage...';
        }

        return 'Finalizing your report...';

      default:
        return '';
    }
  }


  if (!isOpen) {
    return null;
  }


  // ==========================================================
  // Modal UI
  // ==========================================================

  return (

    <div
      className="fixed inset-0 z-50 flex items-center
                 justify-center bg-black/50 p-4 backdrop-blur-sm"
      onClick={event => {
        if (event.target === event.currentTarget) {
          handleClose();
        }
      }}
    >

      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-modal-title"
        className="w-full max-w-md rounded-2xl
                   bg-white p-6 shadow-2xl"
      >

        {/* Header */}

        <div className="flex items-start justify-between">

          <div>
            <h2
              id="export-modal-title"
              className="text-xl font-semibold text-gray-900"
            >
              Export Sprint Report
            </h2>

            <p className="mt-1 text-sm text-gray-500">
              Generate and download your project report.
            </p>
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            onClick={handleClose}
            aria-label="Close export modal"
            className="rounded-lg px-3 py-1 text-xl
                       text-gray-500 hover:bg-gray-100"
          >
            &times;
          </button>

        </div>


        {/* Format selection */}

        <div className="mt-6">

          <p className="mb-2 text-sm font-medium text-gray-700">
            File format
          </p>

          <div className="grid grid-cols-2 gap-3">

            {(['CSV', 'PDF'] as const).map(option => (

              <button
                key={option}
                type="button"
                disabled={isBusy}
                aria-pressed={format === option}
                onClick={() => setFormat(option)}
                className={`rounded-xl border p-4 text-left
                  transition disabled:cursor-not-allowed
                  disabled:opacity-60 ${
                    format === option
                      ? 'border-blue-500 bg-blue-50 ring-1 ring-blue-500'
                      : 'border-gray-200 hover:bg-gray-50'
                  }`}
              >

                <span className="block font-semibold text-gray-900">
                  {option}
                </span>

                <span className="mt-1 block text-xs text-gray-500">
                  {option === 'CSV'
                    ? 'Spreadsheet data'
                    : 'Formatted report'}
                </span>

              </button>

            ))}

          </div>

        </div>


        {/* Progress tracking */}

        {state !== 'IDLE' && (

          <div className="mt-6">

            <div className="mb-2 flex justify-between">

              <span className="text-sm font-medium text-gray-700">
                Export progress
              </span>

              <span className="text-sm font-semibold text-gray-900">
                {progress}%
              </span>

            </div>

            <div
              role="progressbar"
              aria-label="Report export progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progress}
              className="h-3 overflow-hidden rounded-full bg-gray-200"
            >

              <div
                style={{ width: `${progress}%` }}
                className={`h-full rounded-full transition-all
                  duration-500 ease-out ${
                    state === 'ERROR'
                      ? 'bg-red-500'
                      : state === 'SUCCESS'
                        ? 'bg-green-500'
                        : 'bg-blue-500'
                  }`}
              />

            </div>

          </div>

        )}


        {/* Status message */}

        <div
          role={state === 'ERROR' ? 'alert' : 'status'}
          aria-live="polite"
          className={`mt-4 rounded-lg p-3 text-sm ${
            state === 'ERROR'
              ? 'bg-red-50 text-red-700'
              : state === 'SUCCESS'
                ? 'bg-green-50 text-green-700'
                : 'bg-gray-50 text-gray-600'
          }`}
        >
          {getStatusMessage()}
        </div>


        {/* Cancellation information */}

        {isBusy && (

          <p className="mt-3 text-xs text-gray-500">
            Closing this window stops progress tracking
            and automatic downloading. The background
            report job may continue running.
          </p>

        )}


        {/* Actions */}

        <div className="mt-6 flex justify-end gap-3">

          <button
            type="button"
            onClick={handleClose}
            className="rounded-lg border border-gray-300
                       px-4 py-2 text-sm font-medium
                       text-gray-700 hover:bg-gray-50"
          >
            {isBusy ? 'Cancel' : 'Close'}
          </button>

          {state !== 'SUCCESS' && (

            <button
              type="button"
              onClick={startExport}
              disabled={isBusy}
              className="flex items-center gap-2 rounded-lg
                         bg-blue-600 px-4 py-2 text-sm
                         font-medium text-white hover:bg-blue-700
                         disabled:cursor-not-allowed
                         disabled:opacity-60"
            >

              {isBusy && (
                <span
                  aria-hidden="true"
                  className="h-4 w-4 animate-spin rounded-full
                             border-2 border-white
                             border-t-transparent"
                />
              )}

              {isBusy
                ? 'Exporting...'
                : state === 'ERROR'
                  ? 'Try Again'
                  : 'Export Report'}

            </button>

          )}

        </div>

      </div>

    </div>
  );
}
