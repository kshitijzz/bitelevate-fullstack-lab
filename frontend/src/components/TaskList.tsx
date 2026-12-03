'use client';

import {
  useCallback,
  useEffect,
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
  onTasksLoaded: (tasks: Task[]) => void;
}

export default function TaskList({
  projectId,
  projectName,
  onTasksLoaded,
}: TaskListProps) {
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sentinelRef = useRef<HTMLDivElement | null>(null);

  const loadingRef = useRef(false);
  const cursorRef = useRef<string | null>(null);
  const hasMoreRef = useRef(true);

  const loadNextPage = useCallback(async () => {
    if (loadingRef.current || !hasMoreRef.current) return;

    loadingRef.current = true;
    setLoading(true);
    setError(null);

    try {
      const params = new URLSearchParams({
        limit: '20',
      });

      if (cursorRef.current) {
        params.set('cursor', cursorRef.current);
      }

      const response = await fetch(
        `http://localhost:8000/api/v1/projects/${projectId}/tasks?${params}`
      );

      if (!response.ok) {
        throw new Error('Failed to load tasks');
      }

      const data: TaskPaginationResponse =
        await response.json();

      onTasksLoaded(data.items);

      cursorRef.current = data.next_cursor;
      hasMoreRef.current = data.has_more;

      setHasMore(data.has_more);

    } catch (err) {
      console.error('Pagination error:', err);
      setError('Could not load tasks.');
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  }, [projectId, onTasksLoaded]);

  // Load the first page when the component mounts.
  useEffect(() => {
    loadNextPage();
  }, [loadNextPage]);

  // Load additional pages near the viewport.
  useEffect(() => {
    const sentinel = sentinelRef.current;

    if (!sentinel || !hasMore || loading || error) {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) {
          loadNextPage();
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
    <div ref={sentinelRef} className="py-3 text-center">

      {loading && (
        <p className="text-sm text-slate-400">
          Loading more tasks for {projectName}...
        </p>
      )}

      {error && (
        <button
          onClick={loadNextPage}
          className="text-sm text-red-400 hover:text-red-300"
        >
          {error} Retry
        </button>
      )}

      {!hasMore && (
        <p className="text-xs text-slate-500">
          All tasks loaded for {projectName}.
        </p>
      )}

    </div>
  );
}