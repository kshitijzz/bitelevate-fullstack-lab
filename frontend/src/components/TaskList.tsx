
'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

interface Task {
  id: string;
  title: string;
  status: 'TODO' | 'IN_PROGRESS' | 'DONE';
  project_id: string;
  priority: 'HIGH' | 'MEDIUM' | 'LOW';
  created_at?: string;
  updated_at?: string;
}

interface TaskPaginationResponse {
  items: Task[];
  next_cursor: string | null;
  has_more: boolean;
}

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
  const [cursor, setCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const sentinelRef = useRef<HTMLDivElement | null>(null);
  const loadingRef = useRef(false);

  const loadNextPage = useCallback(async () => {
    if (loadingRef.current || !hasMore) return;

    loadingRef.current = true;
    setLoading(true);
    setError(null);

    try {
      const params = new URLSearchParams({ limit: '20' });

      if (cursor) {
        params.set('cursor', cursor);
      }

      const response = await fetch(
        `http://localhost:8000/api/v1/projects/${projectId}/tasks?${params}`
      );

      if (!response.ok) {
        throw new Error('Failed to load tasks');
      }

      const data: TaskPaginationResponse = await response.json();

      onTasksLoaded(data.items);
      setCursor(data.next_cursor);
      setHasMore(data.has_more);
    } catch (err) {
      console.error('Pagination error:', err);
      setError('Could not load tasks.');
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  }, [projectId, cursor, hasMore, onTasksLoaded]);

  // Load the first page when this project is mounted.
  useEffect(() => {
    loadNextPage();
  }, [loadNextPage]);

  // Load another page when the sentinel approaches the viewport.
  useEffect(() => {
    const sentinel = sentinelRef.current;

    if (!sentinel || !hasMore) return;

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
  }, [loadNextPage, hasMore]);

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
