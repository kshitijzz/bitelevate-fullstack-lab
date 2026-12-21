'use client';

import { apiFetch } from '@/lib/api';

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';

import type {
  Task,
  TaskPaginationResponse,
} from '@/types/task';

interface TaskListProps {
  projectId: string;
  projectName: string;
  filterQuery?: string;
  onTasksLoaded: (tasks: Task[]) => void;
}

// Remount pagination when the project or filters change.
// This resets the cursor and cancels outdated requests.
export default function TaskList({
  projectId,
  projectName,
  filterQuery = '',
  onTasksLoaded,
}: TaskListProps) {
  return (
    <PaginatedTaskList
      key={`${projectId}:${filterQuery}`}
      projectId={projectId}
      projectName={projectName}
      filterQuery={filterQuery}
      onTasksLoaded={onTasksLoaded}
    />
  );
}

function PaginatedTaskList({
  projectId,
  projectName,
  filterQuery = '',
  onTasksLoaded,
}: TaskListProps) {
  const [hasMore, setHasMore] = useState(true);

  const [loading, setLoading] = useState(false);

  const [error, setError] = useState<string | null>(
    null
  );

  const [loadedCount, setLoadedCount] = useState(0);

  const sentinelRef = useRef<HTMLDivElement | null>(
    null
  );

  const cursorRef = useRef<string | null>(null);

  const hasMoreRef = useRef(true);

  const mountedRef = useRef(false);

  const activeRequestRef =
    useRef<AbortController | null>(null);

  const onTasksLoadedRef = useRef(onTasksLoaded);

  // Keep the latest callback without restarting pagination.
  useLayoutEffect(() => {
    onTasksLoadedRef.current = onTasksLoaded;
  }, [onTasksLoaded]);

  // Prevent outdated requests from updating the board
  // after filters change or the component unmounts.
  useLayoutEffect(() => {
    mountedRef.current = true;

    return () => {
      mountedRef.current = false;

      activeRequestRef.current?.abort();

      activeRequestRef.current = null;
    };
  }, []);

  const loadNextPage = useCallback(async () => {
    if (
      !mountedRef.current ||
      activeRequestRef.current ||
      !hasMoreRef.current
    ) {
      return;
    }

    const controller = new AbortController();

    activeRequestRef.current = controller;

    setLoading(true);
    setError(null);

    try {
      // Include all active filter parameters.
      const params = new URLSearchParams(filterQuery);

      params.set('limit', '20');

      // Always use the cursor belonging to this filter set.
      params.delete('cursor');

      if (cursorRef.current) {
        params.set('cursor', cursorRef.current);
      }

      const response = await apiFetch(
        `http://localhost:8000/api/v1/projects/${encodeURIComponent(
          projectId
        )}/tasks?${params.toString()}`,
        {
          signal: controller.signal,
          cache: 'no-store',
        }
      );

      if (!response.ok) {
        throw new Error(
          `Failed to load tasks: ${response.status}`
        );
      }

      const data: TaskPaginationResponse =
        await response.json();

      // Ignore stale responses from previous filter selections.
      if (
        controller.signal.aborted ||
        !mountedRef.current ||
        activeRequestRef.current !== controller
      ) {
        return;
      }

      // Prevent an invalid cursor from causing infinite requests.
      if (
        data.has_more &&
        (
          !data.next_cursor ||
          data.next_cursor === cursorRef.current
        )
      ) {
        throw new Error('Invalid pagination cursor');
      }

      // Send matching tasks to the dashboard.
      onTasksLoadedRef.current(data.items);

      setLoadedCount(
        (previous) => previous + data.items.length
      );

      cursorRef.current = data.next_cursor;

      hasMoreRef.current = data.has_more;

      setHasMore(data.has_more);

    } catch (err) {
      // Cancellation is expected when filters change.
      if (
        controller.signal.aborted ||
        !mountedRef.current ||
        activeRequestRef.current !== controller
      ) {
        return;
      }

      console.error('Pagination error:', err);

      setError('Could not load tasks.');

    } finally {
      // An outdated request must not reset a newer request.
      if (
        activeRequestRef.current === controller
      ) {
        activeRequestRef.current = null;

        if (mountedRef.current) {
          setLoading(false);
        }
      }
    }
  }, [projectId, filterQuery]);

  // Load the first page.
  useEffect(() => {
    void loadNextPage();
  }, [loadNextPage]);

  // Automatically load additional matching tasks.
  useEffect(() => {
    const sentinel = sentinelRef.current;

    if (
      !sentinel ||
      !hasMore ||
      loading ||
      error
    ) {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          void loadNextPage();
        }
      },
      {
        root: null,
        rootMargin: '200px',
        threshold: 0,
      }
    );

    observer.observe(sentinel);

    return () => observer.disconnect();

  }, [loadNextPage, hasMore, loading, error]);

  return (
    <div
      ref={sentinelRef}
      className="py-3 text-center"
      aria-live="polite"
    >
      {loading && (
        <p className="text-sm text-slate-400">
          Loading {filterQuery ? 'matching' : 'more'} tasks
          for {projectName}...
        </p>
      )}

      {error && (
        <button
          type="button"
          onClick={() => void loadNextPage()}
          className="text-sm text-red-400 hover:text-red-300"
        >
          {error} Retry
        </button>
      )}

      {!loading && !error && !hasMore && (
        <p className="text-xs text-slate-500">
          {loadedCount === 0
            ? filterQuery
              ? `No matching tasks for ${projectName}.`
              : `No tasks available for ${projectName}.`
            : filterQuery
              ? `All matching tasks loaded for ${projectName}.`
              : `All tasks loaded for ${projectName}.`}
        </p>
      )}
    </div>
  );
}