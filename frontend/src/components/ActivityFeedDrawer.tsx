
'use client';

import { useEffect, useState } from 'react';
import {
  Activity,
  X,
  RefreshCw,
  PlusCircle,
  ArrowRight,
  ArrowRightLeft,
  Flag,
  Pencil,
  Clock,
  AlertCircle,
} from 'lucide-react';

import { apiFetch } from '@/lib/api';

const API_URL = 'http://localhost:8000';

type AuditValue = Record<string, unknown>;

interface AuditLog {
  id: string;
  action: string;
  entity_type: string;
  entity_id: string;
  entity_name: string;
  project_id: string;
  actor_id: string | null;
  actor_name: string;
  old_value: AuditValue | null;
  new_value: AuditValue | null;
  timestamp: string;
}

interface ActivityFeedDrawerProps {
  projectId: string;
  projectName: string;
  onClose: () => void;
  refreshKey?: number;
}

const ACTION_CONFIG = {
  TASK_CREATED: {
    label: 'created a task',
    icon: PlusCircle,
    color: 'text-emerald-400',
    background: 'bg-emerald-500/10',
  },
  TASK_MOVED: {
    label: 'moved a task',
    icon: ArrowRightLeft,
    color: 'text-blue-400',
    background: 'bg-blue-500/10',
  },
  TASK_PRIORITY_CHANGED: {
    label: 'changed task priority',
    icon: Flag,
    color: 'text-amber-400',
    background: 'bg-amber-500/10',
  },
  TASK_UPDATED: {
    label: 'updated a task',
    icon: Pencil,
    color: 'text-purple-400',
    background: 'bg-purple-500/10',
  },
};

const DEFAULT_ACTION = {
  label: 'performed an action',
  icon: Activity,
  color: 'text-slate-400',
  background: 'bg-slate-500/10',
};

function getInitials(name: string): string {
  return (
    name
      .trim()
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((word) => word.charAt(0).toUpperCase())
      .join('') || '?'
  );
}

function getAvatarColor(name: string): string {
  const colors = [
    'bg-purple-500/20 text-purple-300',
    'bg-blue-500/20 text-blue-300',
    'bg-emerald-500/20 text-emerald-300',
    'bg-amber-500/20 text-amber-300',
    'bg-pink-500/20 text-pink-300',
    'bg-indigo-500/20 text-indigo-300',
  ];

  const hash = Array.from(name).reduce(
    (total, character) => total + character.charCodeAt(0),
    0
  );

  return colors[hash % colors.length];
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) {
    return 'Not set';
  }

  if (typeof value === 'string') {
    if (value === 'IN_PROGRESS') {
      return 'IN PROGRESS';
    }

    return value || 'Empty';
  }

  if (typeof value === 'object') {
    return JSON.stringify(value);
  }

  return String(value);
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp);

  if (Number.isNaN(date.getTime())) {
    return 'Unknown time';
  }

  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  });
}

function getValueStyle(value: unknown): string {
  switch (value) {
    case 'HIGH':
      return 'bg-red-500/10 text-red-400';

    case 'MEDIUM':
      return 'bg-amber-500/10 text-amber-400';

    case 'LOW':
      return 'bg-slate-700 text-slate-300';

    case 'DONE':
      return 'bg-emerald-500/10 text-emerald-400';

    case 'IN_PROGRESS':
      return 'bg-blue-500/10 text-blue-400';

    default:
      return 'bg-slate-800 text-slate-300';
  }
}

function ActivityCard({ log }: { log: AuditLog }) {
  const config =
    ACTION_CONFIG[
      log.action as keyof typeof ACTION_CONFIG
    ] ?? DEFAULT_ACTION;

  const ActionIcon = config.icon;

  const changedFields = Array.from(
    new Set([
      ...Object.keys(log.old_value ?? {}),
      ...Object.keys(log.new_value ?? {}),
    ])
  );

  return (
    <article className="flex items-start gap-3">
      {/* User avatar */}
      <div
        title={log.actor_name}
        className={`flex h-10 w-10 shrink-0 items-center
          justify-center rounded-full text-sm font-semibold
          ${getAvatarColor(log.actor_name)}`}
      >
        {getInitials(log.actor_name)}
      </div>

      {/* Activity card */}
      <div className="min-w-0 flex-1 rounded-xl border
        border-slate-800 bg-slate-900/70 p-4">

        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="break-words text-sm text-slate-400">
              <span className="font-semibold text-slate-100">
                {log.actor_name}
              </span>{' '}
              {config.label}
            </p>

            <p className="mt-1 break-words text-sm
              font-medium text-purple-300">
              {log.entity_name}
            </p>
          </div>

          <div className={`shrink-0 rounded-lg p-2
            ${config.background}`}>
            <ActionIcon
              className={`h-4 w-4 ${config.color}`}
            />
          </div>
        </div>

        {/* Creation details */}
        {log.action === 'TASK_CREATED' ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {['status', 'priority'].map((field) => {
              const value = log.new_value?.[field];

              if (value === undefined || value === null) {
                return null;
              }

              return (
                <span
                  key={field}
                  className={`rounded-md px-2 py-1
                    text-xs font-medium ${getValueStyle(value)}`}
                >
                  {formatValue(value)}
                </span>
              );
            })}
          </div>
        ) : (
          /* Old and new values */
          <div className="mt-3 space-y-3">
            {changedFields.map((field) => (
              <div key={field}>
                <p className="mb-1 text-xs capitalize
                  text-slate-500">
                  {field.replace(/_/g, ' ')}
                </p>

                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`max-w-full break-words
                      rounded-md px-2 py-1 text-xs
                      ${getValueStyle(log.old_value?.[field])}`}
                  >
                    {formatValue(log.old_value?.[field])}
                  </span>

                  <ArrowRight className="h-3 w-3 shrink-0
                    text-slate-500" />

                  <span
                    className={`max-w-full break-words
                      rounded-md px-2 py-1 text-xs
                      ${getValueStyle(log.new_value?.[field])}`}
                  >
                    {formatValue(log.new_value?.[field])}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Timestamp */}
        <div className="mt-3 flex items-center gap-1.5
          text-xs text-slate-500">
          <Clock className="h-3 w-3" />

          <time dateTime={log.timestamp}>
            {formatTimestamp(log.timestamp)}
          </time>
        </div>
      </div>
    </article>
  );
}

export default function ActivityFeedDrawer({
  projectId,
  projectName,
  onClose,
  refreshKey = 0,
}: ActivityFeedDrawerProps) {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadCount, setReloadCount] = useState(0);

  useEffect(() => {
    let cancelled = false;

    async function fetchActivity() {
      setIsLoading(true);
      setError(null);

      try {
        const response = await apiFetch(
          `${API_URL}/api/v1/projects/${encodeURIComponent(
            projectId
          )}/activity?limit=100`
        );

        if (response.status === 401) {
          throw new Error(
            'Your session has expired. Please log in again.'
          );
        }

        if (response.status === 403) {
          throw new Error(
            'You do not have permission to view this activity.'
          );
        }

        if (!response.ok) {
          throw new Error('Failed to load project activity.');
        }

        const data: AuditLog[] = await response.json();

        if (!Array.isArray(data)) {
          throw new Error('Invalid activity response.');
        }

        if (!cancelled) {
          setLogs(data);
        }
      } catch (err) {
        if (!cancelled) {
          setLogs([]);

          setError(
            err instanceof Error
              ? err.message
              : 'Something went wrong.'
          );
        }
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void fetchActivity();

    return () => {
      cancelled = true;
    };
  }, [projectId, refreshKey, reloadCount]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        onClose();
      }
    }

    window.addEventListener('keydown', handleKeyDown);

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      {/* Backdrop */}
      <button
        type="button"
        aria-label="Close activity feed"
        onClick={onClose}
        className="absolute inset-0 bg-black/60 backdrop-blur-sm"
      />

      {/* Drawer */}
      <aside
        role="dialog"
        aria-label={`${projectName} activity feed`}
        aria-modal="true"
        className="relative flex h-full w-full max-w-md
          flex-col border-l border-slate-800 bg-slate-950
          shadow-2xl"
      >
        {/* Header */}
        <header className="flex items-center justify-between
          gap-3 border-b border-slate-800 p-5">

          <div className="flex min-w-0 items-center gap-3">
            <div className="rounded-xl bg-purple-500/10 p-3">
              <Activity className="h-6 w-6 text-purple-400" />
            </div>

            <div className="min-w-0">
              <h2 className="text-lg font-semibold text-white">
                Project Activity
              </h2>

              <p className="truncate text-sm text-slate-400">
                {projectName}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              title="Refresh activity"
              aria-label="Refresh activity"
              disabled={isLoading}
              onClick={() => setReloadCount((count) => count + 1)}
              className="rounded-lg p-2 text-slate-400
                transition hover:bg-slate-800 hover:text-white
                disabled:opacity-50"
            >
              <RefreshCw
                className={`h-5 w-5 ${
                  isLoading ? 'animate-spin' : ''
                }`}
              />
            </button>

            <button
              type="button"
              title="Close activity"
              aria-label="Close activity"
              onClick={onClose}
              className="rounded-lg p-2 text-slate-400
                transition hover:bg-slate-800 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </header>

        {/* Activity feed */}
        <div
          aria-busy={isLoading}
          className="flex-1 overflow-y-auto overscroll-contain p-5"
        >
          {isLoading ? (
            <div className="flex flex-col items-center
              justify-center py-16 text-slate-400">
              <RefreshCw className="mb-3 h-7 w-7
                animate-spin text-purple-400" />

              <p className="text-sm">Loading activity...</p>
            </div>
          ) : error ? (
            <div role="alert" className="rounded-xl border
              border-red-500/20 bg-red-500/5 p-5 text-center">

              <AlertCircle className="mx-auto mb-3 h-8 w-8
                text-red-400" />

              <p className="text-sm text-red-300">
                {error}
              </p>

              <button
                type="button"
                onClick={() => setReloadCount((count) => count + 1)}
                className="mt-4 rounded-lg bg-slate-800
                  px-4 py-2 text-sm text-white hover:bg-slate-700"
              >
                Try Again
              </button>
            </div>
          ) : logs.length === 0 ? (
            <div className="flex flex-col items-center
              justify-center py-16 text-center">

              <Activity className="mb-4 h-10 w-10
                text-slate-600" />

              <h3 className="font-medium text-slate-300">
                No activity yet
              </h3>

              <p className="mt-2 max-w-xs text-sm text-slate-500">
                Task creation, updates and movements will
                appear here automatically.
              </p>
            </div>
          ) : (
            <>
              <p className="mb-5 text-xs font-semibold
                uppercase tracking-wider text-slate-500">
                Recent Activity
              </p>

              <div className="space-y-4">
                {logs.map((log) => (
                  <ActivityCard key={log.id} log={log} />
                ))}
              </div>
            </>
          )}
        </div>

        {/* Footer */}
        <footer className="border-t border-slate-800
          p-4 text-center text-xs text-slate-500">
          {isLoading
            ? 'Loading project activity'
            : error
              ? 'Activity unavailable'
              : `Showing ${logs.length} recent ${
                  logs.length === 1 ? 'event' : 'events'
                }`}
        </footer>
      </aside>
    </div>
  );
}

