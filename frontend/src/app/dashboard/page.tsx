'use client';

import { apiFetch } from '@/lib/api';
import { useSearchParams } from 'next/navigation';
import {
  hasTaskFilters,
  matchesTaskFilters,
  readTaskFilters,
  writeTaskFilters,
} from '@/lib/taskFilters';

import ExportModal from '@/components/ExportModal';

import React, {
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';

import {
  Kanban,
  Plus,
  Trash2,
  Activity,
} from 'lucide-react';

import ProjectWebSocketConnections from '@/components/ProjectWebSocketConnections';
import CreateProjectModal from '@/components/CreateProjectModal';
import KanbanBoard from '@/components/KanbanBoard';
import TaskList from '@/components/TaskList';
import FilterBar from '@/components/FilterBar';
import TaskSearchBar from '@/components/TaskSearchBar';
import ActivityFeedDrawer from '@/components/ActivityFeedDrawer';

import type {
  Task,
  TaskMovedEvent,
  TaskEditingLock,
  TaskEditingLocksByProject,
  TaskFilters,
  TaskFilterOptions,
} from '@/types/task';

import {
  isTask,
  isTaskMovedEvent,
  isTaskFilterOptions,
} from '@/types/task';

import type {
  ProjectWebSocketMessage,
} from '@/hooks/useProjectWebSocket';

const API_URL = 'http://localhost:8000';

const UNDO_DURATION_MS = 10_000;

const EMPTY_FILTER_OPTIONS: TaskFilterOptions = {
  current_user_id: '',
  assignees: [],
  labels: [],
};

const taskMetadataInputClass =
  'w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50';

// API health monitoring configuration.
const HEALTH_CHECK_INTERVAL_MS = 5_000;
const HEALTH_CHECK_TIMEOUT_MS = 3_000;

type TaskPriority = 'LOW' | 'MEDIUM' | 'HIGH';

type ProjectRole =
  | 'ADMIN'
  | 'PROJECT_MANAGER'
  | 'MEMBER'
  | 'VIEWER';

interface Project {
  id: string;
  name: string;
  client_name: string;
  description: string | null;
  workspace_id: string;
  created_at: string;
  role: ProjectRole | null;
}

interface DeleteToast {
  taskId: string;
  projectId: string;
  title: string;
  expiresAt: number;
  isRestoring: boolean;
}

// A Suspense boundary is required for useSearchParams on a
// prerendered App Router route.
export default function FullstackDashboard() {
  return (
    <Suspense fallback={
      <div className="min-h-screen bg-slate-950 p-6 text-slate-300">
        Loading dashboard...
      </div>
    }>
      <DashboardContent />
    </Suspense>
  );
}

function DashboardContent() {
  const searchParams = useSearchParams();
  const searchQuery = searchParams?.toString() ?? '';
  const deepLinkProjectId = searchParams?.get('project_id') ?? '';
  const deepLinkTaskId = searchParams?.get('task_id') ?? '';

  const closeDeepLink = useCallback(() => {
    const params = new URLSearchParams(window.location.search);
    params.delete('project_id');
    params.delete('task_id');
    const query = params.toString();
    window.history.replaceState(null, '', window.location.pathname +
      (query ? '?' + query : '') + window.location.hash);
  }, []);

  // The URL is the source of truth for filtering.
  const filters = useMemo(
    () => readTaskFilters(new URLSearchParams(searchQuery)),
    [searchQuery]
  );

  const filterQuery = writeTaskFilters(filters).toString();
  const searchText = (searchParams?.get('q') ?? '').trim().slice(0, 200);
  const searchActive = Boolean(searchText);
  const viewScope = JSON.stringify([filterQuery, searchText]);
  const filtersActive = hasTaskFilters(filters) || searchActive;
  const [searchData, setSearchData] = useState<{
    scope: string;
    results: Task[];
  } | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchRetry, setSearchRetry] = useState(0);

  const handleSearchChange = useCallback((query: string) => {
    const params = new URLSearchParams(window.location.search);
    const normalized = query.trim().slice(0, 200);
    if (normalized) params.set('q', normalized);
    else params.delete('q');
    const suffix = params.toString();
    const nextUrl = window.location.pathname +
      (suffix ? '?' + suffix : '') + window.location.hash;
    const currentUrl = window.location.pathname +
      window.location.search + window.location.hash;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(null, '', nextUrl);
    }
  }, []);
  const [tasks, setTasks] = useState<Task[]>([]);

  const [taskScope, setTaskScope] = useState(viewScope);

  const [filterOptions, setFilterOptions] =
    useState<TaskFilterOptions>(EMPTY_FILTER_OPTIONS);

  const [filterOptionsError, setFilterOptionsError] =
    useState(false);

  const [filterOptionsLoading, setFilterOptionsLoading] =
    useState(true);

  const [filterOptionsRevision, setFilterOptionsRevision] =
    useState(0);

  const refreshFilterOptions = useCallback(() => {
    setFilterOptionsRevision((previous) => previous + 1);
  }, []);

  // Updating browser history preserves unrelated query parameters
  // and allows bookmarking plus browser back/forward navigation.
  const handleFiltersChange = useCallback(
    (next: TaskFilters) => {
      const current = new URLSearchParams(window.location.search);
      const currentFilters = readTaskFilters(current);

      // Preserve other filter choices made while Next.js is
      // still committing the previous search-parameter update.
      const merged: TaskFilters = !hasTaskFilters(next)
        ? next
        : {
            priority: next.priority !== filters.priority
              ? next.priority
              : currentFilters.priority,
            assignee: next.assignee !== filters.assignee
              ? next.assignee
              : currentFilters.assignee,
            due_date: next.due_date !== filters.due_date
              ? next.due_date
              : currentFilters.due_date,
            labels: [
              ...currentFilters.labels.filter((label) =>
                !filters.labels.includes(label) || next.labels.includes(label)
              ),
              ...next.labels.filter((label) => !filters.labels.includes(label)),
            ],
          };

      const query = writeTaskFilters(merged, current).toString();
      const url =
        window.location.pathname +
        (query ? '?' + query : '') +
        window.location.hash;

      const previousUrl =
        window.location.pathname +
        window.location.search +
        window.location.hash;

      if (url !== previousUrl) {
        window.history.pushState(null, '', url);
      }
    },
    [filters]
  );

  // Shared editing state; KanbanBoard will consume this in the next step.
  const [editingTask, setEditingTask] = useState<{
    project_id: string;
    task_id: string;
  } | null>(null);

  // Reset the parent accumulation as well as each TaskList cursor.
  // Updating state during a render of this same component avoids
  // committing a frame containing results from the previous filter.
  if (taskScope !== viewScope) {
    setTaskScope(viewScope);
    setTasks([]);
    setEditingTask(null);
    setSearchData(null);
    setSearchLoading(false);
    setSearchError(null);
  }

  const [editingLocksByProject, setEditingLocksByProject] =
    useState<TaskEditingLocksByProject>({});

  const handleEditingLocksChange = useCallback(
    (projectId: string, locks: TaskEditingLock[]) => {
      setEditingLocksByProject((previous) => {
        if (locks.length === 0) {
          if (!(projectId in previous)) return previous;
          const next = { ...previous };
          delete next[projectId];
          return next;
        }

        return { ...previous, [projectId]: locks };
      });
    },
    []
  );

  const latestTaskMovements = useRef(new Map<string, TaskMovedEvent>());

  const [newTaskTitle, setNewTaskTitle] = useState('');

  const [selectedProjectId, setSelectedProjectId] =
    useState('');

  // Sprint report export
  const [exportProjectId, setExportProjectId] =
    useState('');

  const [isExportModalOpen, setIsExportModalOpen] =
    useState(false);

  const closeExportModal = useCallback(() => {
    setIsExportModalOpen(false);
  }, []);

  const [newTaskPriority, setNewTaskPriority] =
    useState<TaskPriority>('MEDIUM');

  const [newTaskLabels, setNewTaskLabels] = useState('');
  const [newTaskDueDate, setNewTaskDueDate] = useState('');
  const [newTaskAssignee, setNewTaskAssignee] = useState('');

  const [projectOptions, setProjectOptions] = useState<{
    projectId: string;
    options: TaskFilterOptions;
  } | null>(null);

  const [projectOptionsError, setProjectOptionsError] =
    useState(false);

  const [apiStatus, setApiStatus] =
    useState<boolean | null>(null);

  const [projects, setProjects] =
    useState<Project[]>([]);

  const [projectsLoaded, setProjectsLoaded] =
    useState(false);

  const [projectsLoadError, setProjectsLoadError] =
    useState(false);

  const [isModalOpen, setIsModalOpen] =
    useState(false);

  const [isAddingTask, setIsAddingTask] =
    useState(false);

  const [taskError, setTaskError] =
    useState<string | null>(null);

  const [deleteError, setDeleteError] =
    useState<string | null>(null);

  const [deleteToasts, setDeleteToasts] =
    useState<DeleteToast[]>([]);

  const [activityProjectId, setActivityProjectId] =
    useState<string | null>(null);

  const [activityRefreshKey, setActivityRefreshKey] =
    useState(0);

  const [deletingProjectIds, setDeletingProjectIds] =
    useState<Set<string>>(new Set());

  const [projectError, setProjectError] =
    useState<string | null>(null);

  const deletedProjectIds =
    useRef(new Set<string>());

  const pendingProjectIds =
    useRef(new Set<string>());

  const toastProjects =
    useRef(new Map<string, string>());

  const deletedTaskIds =
    useRef(new Set<string>());

  const pendingTaskIds =
    useRef(new Set<string>());

  const toastTimers =
    useRef(new Map<string, number>());

  const projectRequestVersion = useRef(0);

  // Search is global across authorized projects, not just loaded pages.
  // The server owns stemming, ranking and filter evaluation.
  useEffect(() => {
    if (!searchActive || !projectsLoaded || apiStatus !== true) return;

    const controller = new AbortController();
    let disposed = false;
    const stillCurrent = () => {
      const url = new URLSearchParams(window.location.search);
      const currentQuery = (url.get('q') ?? '').trim().slice(0, 200);
      const currentFilters = writeTaskFilters(readTaskFilters(url)).toString();
      return !disposed && !controller.signal.aborted &&
        JSON.stringify([currentFilters, currentQuery]) === viewScope;
    };

    setSearchLoading(true);
    setSearchError(null);

    async function fetchSearch() {
      try {
        const params = new URLSearchParams(filterQuery);
        params.set('q', searchText);
        params.set('limit', '100');
        params.set('highlight', 'true');

        const response = await apiFetch(
          `${API_URL}/api/v1/tasks/search?${params}`,
          { signal: controller.signal, cache: 'no-store' }
        );
        if (!response.ok) {
          throw new Error(`Search failed (HTTP ${response.status})`);
        }
        const data: unknown = await response.json();
        if (!Array.isArray(data) || !data.every(isTask)) {
          throw new Error('Invalid search response');
        }
        if (!stillCurrent()) return;

        const results: Task[] = data
          .filter((task) =>
            !deletedTaskIds.current.has(task.id) &&
            !deletedProjectIds.current.has(task.project_id)
          )
          .map((task) => {
            const latest = latestTaskMovements.current.get(task.id);
            if (latest && latest.project_id === task.project_id &&
                (!task.updated_at || Date.parse(latest.updated_at) > Date.parse(task.updated_at))) {
              return { ...task, status: latest.new_status, updated_at: latest.updated_at };
            }
            return task;
          });

        // Preserve a newer local or WebSocket update on a stale response.
        setTasks((previous) => {
          const current = new Map(previous.map((task) => [task.id, task]));
          return results.map((result) => {
            const existing = current.get(result.id);
            if (existing && (
              existing.version > result.version ||
              (existing.updated_at && result.updated_at &&
                Date.parse(existing.updated_at) > Date.parse(result.updated_at))
            )) {
              return existing;
            }
            return result;
          });
        });
        setSearchData({ scope: viewScope, results });
      } catch (error) {
        if (stillCurrent()) {
          console.error('Task search failed:', error);
          setSearchError('Could not search tasks. Please try again.');
        }
      } finally {
        if (stillCurrent()) setSearchLoading(false);
      }
    }

    void fetchSearch();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [
    searchActive, searchText, filterQuery, viewScope,
    projects, projectsLoaded, apiStatus, activityRefreshKey,
    filterOptionsRevision, searchRetry,
  ]);

  // Search membership and ordering come from PostgreSQL. Do not insert
  // freshly created/restored unrelated tasks into a search result.
  const visibleTasks = useMemo(() => {
    const projectIds = new Set(projects.map((project) => project.id));
    const eligible = (task: Task) =>
      projectIds.has(task.project_id) &&
      matchesTaskFilters(task, filters, filterOptions.current_user_id);

    if (!searchActive) return tasks.filter(eligible);
    if (searchData?.scope !== viewScope) return [];

    const current = new Map(tasks.map((task) => [task.id, task]));
    return searchData.results.flatMap((result) => {
      const task = current.get(result.id);
      if (!task || !eligible(task)) return [];

      // An edit can invalidate an earlier highlight. Never render it
      // against different text while waiting for the next search response.
      const unchangedText = task.title === result.title &&
        task.description === result.description;
      return [{
        ...task,
        search_highlight: unchangedText ? result.search_highlight : null,
      }];
    });
  }, [
    tasks, projects, filters, filterOptions.current_user_id,
    searchActive, searchData, viewScope,
  ]);

  const activityProject = projects.find(
    (project) => project.id === activityProjectId
  );

  const refreshActivity = useCallback(() => {
    setActivityRefreshKey(
      (previous) => previous + 1
    );
  }, []);

  const handleWebSocketMessage = useCallback(
  (message: ProjectWebSocketMessage) => {
    // Ignore unrelated or malformed events.
    if (!isTaskMovedEvent(message)) {
      return;
    }

    const event = message;

    // Ignore events for locally deleted tasks
    // or deleted projects.
    if (
      deletedTaskIds.current.has(event.task_id) ||
      deletedProjectIds.current.has(event.project_id)
    ) {
      return;
    }

    const previousEvent =
      latestTaskMovements.current.get(event.task_id);

    // Ignore older movement events.
    if (
      previousEvent &&
      Date.parse(previousEvent.updated_at) >
        Date.parse(event.updated_at)
    ) {
      return;
    }

    latestTaskMovements.current.set(
      event.task_id,
      event
    );

    // Update the shared dashboard task state.
    setTasks((previousTasks) =>
      previousTasks.map((task) => {
        if (
          task.id !== event.task_id ||
          task.project_id !== event.project_id
        ) {
          return task;
        }

        // Prevent older events from overwriting
        // newer task updates.
        if (
          task.updated_at &&
          Date.parse(task.updated_at) >
            Date.parse(event.updated_at)
        ) {
          return task;
        }

        if (
          task.status === event.new_status &&
          task.updated_at === event.updated_at
        ) {
          return task;
        }

        return {
          ...task,
          status: event.new_status,
          updated_at: event.updated_at,
        };
      })
    );

    // A completed task can become overdue again when reopened.
    // It may not be present in the loaded filtered pages, so fetch
    // that one task rather than reloading the whole dashboard.
    const activeFilters = readTaskFilters(
      new URLSearchParams(window.location.search)
    );

    if (
      activeFilters.due_date === 'overdue' &&
      event.old_status === 'DONE' &&
      event.new_status !== 'DONE'
    ) {
      void (async () => {
        try {
          const response = await apiFetch(
            `${API_URL}/api/v1/tasks/${encodeURIComponent(
              event.task_id
            )}/editing-context`,
            { cache: 'no-store' }
          );

          if (!response.ok) return;

          const data = await response.json();

          if (
            !isTask(data.task) ||
            data.task.project_id !== event.project_id ||
            latestTaskMovements.current.get(event.task_id) !== event ||
            deletedTaskIds.current.has(event.task_id) ||
            deletedProjectIds.current.has(event.project_id)
          ) {
            return;
          }

          const task: Task = data.task;
          const currentFilters = readTaskFilters(
            new URLSearchParams(window.location.search)
          );

          if (!matchesTaskFilters(task, currentFilters, data.current_user_id)) {
            return;
          }

          setTasks((previous) => {
            const existing = previous.find((item) => item.id === task.id);
            if (existing && existing.version >= task.version) {
              return previous;
            }
            return [...previous.filter((item) => item.id !== task.id), task];
          });
        } catch (error) {
          console.warn('Unable to refresh reopened task:', error);
        }
      })();
    }

    // Refresh the activity feed for remote movements.
    refreshActivity();
  },
  [refreshActivity]
);

  const closeActivity = useCallback(() => {
    setActivityProjectId(null);
  }, []);

  const writableProjects = projects.filter(
    (project) =>
      (
        project.role === 'ADMIN' ||
        project.role === 'PROJECT_MANAGER' ||
        project.role === 'MEMBER'
      ) &&
      !deletingProjectIds.has(project.id)
  );

  // Stop announcing editing if the task disappears or write access is lost.
  useEffect(() => {
    if (!editingTask) return;

    const project = projects.find(
      (item) => item.id === editingTask.project_id
    );

    const canWrite = project && (
      project.role === 'ADMIN' ||
      project.role === 'PROJECT_MANAGER' ||
      project.role === 'MEMBER'
    );

    const isLinkedTask = editingTask.task_id === deepLinkTaskId &&
      editingTask.project_id === deepLinkProjectId;
    if (!canWrite || (!isLinkedTask && !visibleTasks.some(
      (task) => task.id === editingTask.task_id &&
        task.project_id === editingTask.project_id
    ))) {
      setEditingTask(null);
    }
  }, [editingTask, projects, visibleTasks, deepLinkTaskId, deepLinkProjectId]);

  const hasSelectedProject = writableProjects.some(
    (project) => project.id === selectedProjectId
  );

  // Only administrators and project managers
  // are allowed to generate sprint reports.
  const exportableProjects = projects.filter(
    (project) =>
      (project.role === 'ADMIN' ||
        project.role === 'PROJECT_MANAGER') &&
      !deletingProjectIds.has(project.id)
  );

  const canExportSelectedProject =
    exportableProjects.some(
      (project) => project.id === exportProjectId
    );


  useEffect(() => {
    if (!canExportSelectedProject) {
      setIsExportModalOpen(false);
      setExportProjectId('');
    }
  }, [canExportSelectedProject]);

  // Load options across all authorized projects, not just the
  // currently paginated tasks. Refresh after metadata-producing
  // mutations, project changes, or reconnecting.
  useEffect(() => {
    if (!projectsLoaded || apiStatus !== true) return;

    const controller = new AbortController();
    let disposed = false;

    async function fetchOptions() {
      setFilterOptionsLoading(true);
      setFilterOptionsError(false);

      try {
        const response = await apiFetch(
          `${API_URL}/api/v1/tasks/filter-options`,
          { signal: controller.signal, cache: 'no-store' }
        );
        if (!response.ok) throw new Error('Failed to load filter options');
        const data: unknown = await response.json();
        if (!isTaskFilterOptions(data)) throw new Error('Invalid filter options');
        if (!disposed) setFilterOptions(data);
      } catch (error) {
        if (!disposed && !controller.signal.aborted) {
          console.warn('Filter options could not be loaded:', error);
          setFilterOptionsError(true);
        }
      } finally {
        if (!disposed) setFilterOptionsLoading(false);
      }
    }

    void fetchOptions();

    return () => {
      disposed = true;
      controller.abort();
    };
  }, [projects, projectsLoaded, apiStatus, filterOptionsRevision]);

  // The new-task form must use members of the selected project
  // because the backend validates project membership on assignment.
  useEffect(() => {
    if (!hasSelectedProject || apiStatus !== true) return;

    const controller = new AbortController();
    let disposed = false;
    setProjectOptionsError(false);

    async function fetchProjectOptions() {
      try {
        const params = new URLSearchParams({
          project_id: selectedProjectId,
        });

        const response = await apiFetch(
          `${API_URL}/api/v1/tasks/filter-options?${params}`,
          { signal: controller.signal, cache: 'no-store' }
        );

        if (!response.ok) throw new Error('Failed to load project members');

        const data: unknown = await response.json();
        if (!isTaskFilterOptions(data)) throw new Error('Invalid project options');

        if (!disposed) {
          setProjectOptions({
            projectId: selectedProjectId,
            options: data,
          });
        }
      } catch (error) {
        if (!disposed && !controller.signal.aborted) {
          setProjectOptionsError(true);
          console.warn('Project members could not be loaded:', error);
        }
      }
    }

    void fetchProjectOptions();

    return () => {
      disposed = true;
      controller.abort();
    };
  }, [
    hasSelectedProject,
    selectedProjectId,
    apiStatus,
    filterOptionsRevision,
  ]);

  const availableProjectMembers =
    projectOptions?.projectId === selectedProjectId
      ? projectOptions.options.assignees
      : [];

  // Fetch projects without clearing existing data
  // during temporary backend failures.
  const fetchProjects = useCallback(async () => {
    const requestVersion =
      ++projectRequestVersion.current;

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/projects`
      );

      if (!response.ok) {
        throw new Error('Failed to fetch projects');
      }

      const data: Project[] = await response.json();

      // Ignore older responses when a newer request
      // has already been started.
      if (
        requestVersion !== projectRequestVersion.current
      ) {
        return;
      }

      const visibleProjects = data.filter(
        (project) =>
          !deletedProjectIds.current.has(project.id)
      );

      const visibleProjectIds = new Set(
        visibleProjects.map((project) => project.id)
      );

      setProjects(visibleProjects);

      // Remove tasks belonging to projects that
      // are no longer accessible.
      setTasks((previous) =>
        previous.filter((task) =>
          visibleProjectIds.has(task.project_id)
        )
      );

      setProjectsLoaded(true);
      setProjectsLoadError(false);

    } catch (error) {
      if (
        requestVersion !== projectRequestVersion.current
      ) {
        return;
      }

      // Preserve the last successfully loaded data.
      setProjectsLoadError(true);

      console.warn(
        'Unable to fetch projects:',
        error
      );
    }
  }, []);

  // Continuously monitor backend availability.
  // Automatically reload projects after recovery.
  useEffect(() => {
    let disposed = false;

    let previousStatus: boolean | null = null;

    let needsProjectReload = true;

    let healthTimer: number | undefined;

    let activeController: AbortController | null =
      null;

    async function checkAPI() {
      if (disposed) return;

      const controller = new AbortController();

      activeController = controller;

      const timeout = window.setTimeout(() => {
        controller.abort();
      }, HEALTH_CHECK_TIMEOUT_MS);

      let isHealthy = false;

      try {
        const response = await fetch(
          `${API_URL}/health`,
          {
            cache: 'no-store',
            signal: controller.signal,
          }
        );

        isHealthy = response.ok;

      } catch {
        isHealthy = false;

      } finally {
        window.clearTimeout(timeout);

        if (activeController === controller) {
          activeController = null;
        }
      }

      if (disposed) return;

      setApiStatus(isHealthy);

      const hasRecovered =
        isHealthy && previousStatus !== true;

      previousStatus = isHealthy;

      if (!isHealthy) {
        needsProjectReload = true;
      }

      // Fetch projects on initial connection
      // and whenever the backend recovers.
      if (
        isHealthy &&
        (hasRecovered || needsProjectReload)
      ) {
        needsProjectReload = false;

        void fetchProjects();
      }

      // Recursive setTimeout prevents overlapping
      // health check requests.
      healthTimer = window.setTimeout(() => {
        void checkAPI();
      }, HEALTH_CHECK_INTERVAL_MS);
    }

    void checkAPI();

    return () => {
      disposed = true;

      window.clearTimeout(healthTimer);

      activeController?.abort();

      // Invalidate pending project responses.
      projectRequestVersion.current += 1;
    };

  }, [fetchProjects]);

  // Retry project loading if the health endpoint
  // succeeds but the authenticated project API fails.
  useEffect(() => {
    if (
      apiStatus !== true ||
      !projectsLoadError
    ) {
      return;
    }

    const retryTimer = window.setInterval(() => {
      void fetchProjects();
    }, HEALTH_CHECK_INTERVAL_MS);

    return () => {
      window.clearInterval(retryTimer);
    };

  }, [
    apiStatus,
    projectsLoadError,
    fetchProjects,
  ]);

  // Clean up undo timers when the dashboard unmounts.
  useEffect(() => {
    const timers = toastTimers.current;

    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }

      timers.clear();
    };
  }, []);

  const handleTasksLoaded = useCallback(
  (newTasks: Task[]) => {
    const visibleTasks = newTasks
      .filter(
        (task) =>
          !deletedTaskIds.current.has(task.id) &&
          !deletedProjectIds.current.has(
            task.project_id
          )
      )
      .map((task) => {
        const movement =
          latestTaskMovements.current.get(task.id);

        if (
          !movement ||
          movement.project_id !== task.project_id
        ) {
          return task;
        }

        if (
          task.updated_at &&
          Date.parse(task.updated_at) >
            Date.parse(movement.updated_at)
        ) {
          return task;
        }

        return {
          ...task,
          status: movement.new_status,
          updated_at: movement.updated_at,
        };
      });

    setTasks((previousTasks) => {
      const existingIds = new Set(
        previousTasks.map((task) => task.id)
      );

      const uniqueTasks = visibleTasks.filter(
        (task) => !existingIds.has(task.id)
      );

      return [
        ...previousTasks,
        ...uniqueTasks,
      ];
    });
  },
  []
);

  function dismissDeleteToast(taskId: string) {
    toastProjects.current.delete(taskId);

    const timer =
      toastTimers.current.get(taskId);

    if (timer !== undefined) {
      window.clearTimeout(timer);

      toastTimers.current.delete(taskId);
    }

    setDeleteToasts((previous) =>
      previous.filter(
        (toast) => toast.taskId !== taskId
      )
    );
  }

  async function deleteProject(project: Project) {
    if (project.role !== 'ADMIN') {
      setProjectError(
        'Only administrators can delete projects from the dashboard.'
      );

      return;
    }

    if (
      pendingProjectIds.current.has(project.id) ||
      deletedProjectIds.current.has(project.id)
    ) {
      return;
    }

    if (
      !window.confirm(
        `Delete "${project.name}"?\n\nAll associated tasks and subtasks will be permanently deleted. This cannot be undone.`
      )
    ) {
      return;
    }

    pendingProjectIds.current.add(project.id);

    setDeletingProjectIds(
      (previous) =>
        new Set([...previous, project.id])
    );

    setProjectError(null);

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/projects/${encodeURIComponent(
          project.id
        )}`,
        {
          method: 'DELETE',
        }
      );

      if (response.status === 403) {
        setProjectError(
          'You do not have permission to delete this project.'
        );

        await fetchProjects();

        return;
      }

      if (!response.ok) {
        throw new Error(
          `Project deletion failed: ${response.status}`
        );
      }

      deletedProjectIds.current.add(project.id);

      setActivityProjectId((current) =>
        current === project.id
          ? null
          : current
      );

      setProjects((previous) =>
        previous.filter(
          (item) => item.id !== project.id
        )
      );

      setTasks((previous) =>
        previous.filter(
          (task) =>
            task.project_id !== project.id
        )
      );

      for (
        const [taskId, projectId]
        of toastProjects.current
      ) {
        if (projectId === project.id) {
          dismissDeleteToast(taskId);
        }
      }

      setDeleteToasts((previous) =>
        previous.filter(
          (toast) =>
            toast.projectId !== project.id
        )
      );

    } catch (error) {
      console.error(
        'Error deleting project:',
        error
      );

      setProjectError(
        'Could not delete the project. Please try again.'
      );

    } finally {
      pendingProjectIds.current.delete(
        project.id
      );

      setDeletingProjectIds((previous) => {
        const next = new Set(previous);

        next.delete(project.id);

        return next;
      });
    }
  }

  async function deleteTask(task: Task) {
    if (
      deletedProjectIds.current.has(
        task.project_id
      ) ||
      pendingTaskIds.current.has(task.id) ||
      deletedTaskIds.current.has(task.id)
    ) {
      return;
    }

    pendingTaskIds.current.add(task.id);

    setDeleteError(null);

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/tasks/${encodeURIComponent(
          task.id
        )}`,
        {
          method: 'DELETE',
        }
      );

      if (!response.ok) {
        throw new Error(
          `Delete failed with status ${response.status}`
        );
      }

      deletedTaskIds.current.add(task.id);

      refreshFilterOptions();

      setTasks((previous) =>
        previous.filter(
          (item) => item.id !== task.id
        )
      );

      if (
        deletedProjectIds.current.has(
          task.project_id
        )
      ) {
        return;
      }

      const toast: DeleteToast = {
        taskId: task.id,
        projectId: task.project_id,
        title: task.title,
        expiresAt:
          Date.now() + UNDO_DURATION_MS,
        isRestoring: false,
      };

      const timer = window.setTimeout(
        () => dismissDeleteToast(task.id),
        UNDO_DURATION_MS
      );

      toastTimers.current.set(
        task.id,
        timer
      );

      toastProjects.current.set(
        task.id,
        task.project_id
      );

      setDeleteToasts((previous) => [
        ...previous,
        toast,
      ]);

    } catch (error) {
      console.error(
        'Error deleting task:',
        error
      );

      setDeleteError(
        'Could not delete the task. Please try again.'
      );

    } finally {
      pendingTaskIds.current.delete(task.id);
    }
  }

  async function undoDelete(toast: DeleteToast) {
    const {
      taskId,
      expiresAt,
    } = toast;

    if (
      deletedProjectIds.current.has(
        toast.projectId
      )
    ) {
      dismissDeleteToast(taskId);

      return;
    }

    if (
      pendingTaskIds.current.has(taskId) ||
      !deletedTaskIds.current.has(taskId)
    ) {
      return;
    }

    if (Date.now() >= expiresAt) {
      dismissDeleteToast(taskId);

      return;
    }

    pendingTaskIds.current.add(taskId);

    setDeleteError(null);

    setDeleteToasts((previous) =>
      previous.map((item) =>
        item.taskId === taskId
          ? {
              ...item,
              isRestoring: true,
            }
          : item
      )
    );

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/tasks/${encodeURIComponent(
          taskId
        )}/restore`,
        {
          method: 'POST',
        }
      );

      if (!response.ok) {
        throw new Error(
          `Restore failed with status ${response.status}`
        );
      }

      const restoredTask: Task =
        await response.json();

      if (
        deletedProjectIds.current.has(
          restoredTask.project_id
        )
      ) {
        dismissDeleteToast(taskId);

        return;
      }

      deletedTaskIds.current.delete(taskId);

      // Do not let an old saved movement overwrite a restored task.
      latestTaskMovements.current.delete(taskId);

      refreshFilterOptions();

      setTasks((previous) => [
        ...previous.filter(
          (task) => task.id !== taskId
        ),
        restoredTask,
      ]);

      dismissDeleteToast(taskId);

    } catch (error) {
      console.error(
        'Error restoring task:',
        error
      );

      setDeleteError(
        'Could not restore the task.'
      );

      setDeleteToasts((previous) =>
        previous.map((item) =>
          item.taskId === taskId
            ? {
                ...item,
                isRestoring: false,
              }
            : item
        )
      );

    } finally {
      pendingTaskIds.current.delete(taskId);
    }
  }

  async function addTask(
    event: React.FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();

    const title = newTaskTitle.trim();

    if (!title || isAddingTask) {
      return;
    }

    setTaskError(null);

    if (!hasSelectedProject) {
      setTaskError(
        'Please select a project you can edit.'
      );

      return;
    }

    if (
      newTaskAssignee &&
      !availableProjectMembers.some((member) => member.id === newTaskAssignee)
    ) {
      setTaskError('Please choose an assignee from the selected project.');
      return;
    }

    setIsAddingTask(true);

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/tasks`,
        {
          method: 'POST',

          headers: {
            'Content-Type': 'application/json',
          },

          body: JSON.stringify({
            title,
            status: 'TODO',
            project_id: selectedProjectId,
            priority: newTaskPriority,
            assignee_id: newTaskAssignee || null,
            labels: Array.from(new Set(
              newTaskLabels
                .split(',')
                .map((label) => label.trim().toLowerCase())
                .filter(Boolean)
            )),
            due_date: newTaskDueDate || null,
          }),
        }
      );

      if (response.status === 403) {
        setTaskError(
          'You do not have permission to create tasks in this project.'
        );

        await fetchProjects();

        return;
      }

      if (!response.ok) {
        throw new Error(
          'Failed to create task'
        );
      }

      const newTask: Task =
        await response.json();

      handleTasksLoaded([newTask]);

      refreshActivity();

      setNewTaskTitle('');

      setNewTaskPriority('MEDIUM');
      setNewTaskAssignee('');
      setNewTaskLabels('');
      setNewTaskDueDate('');
      refreshFilterOptions();

    } catch (error) {
      console.error(
        'Error creating task:',
        error
      );

      setTaskError(
        'Could not create task. Please try again.'
      );

    } finally {
      setIsAddingTask(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col">

      {/* Dashboard header */}
      <header className="min-h-16 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900 px-6 py-3">

        <div className="flex items-center gap-3">

          <div className="w-8 h-8 rounded-lg bg-purple-600 flex items-center justify-center font-bold text-white">
            <Kanban className="w-5 h-5" />
          </div>

          <h1 className="font-bold text-slate-100 text-lg">
            SprintPulse SaaS
          </h1>

        </div>

        <div className="flex items-center gap-3">

          <span className="text-xs bg-purple-950 text-purple-400 border border-purple-800 px-3 py-1 rounded-full font-medium">
            Acme Global Workspace
          </span>

        </div>


        {/* Sprint report export controls */}

        {exportableProjects.length > 0 && (
          <div className="flex flex-wrap items-center gap-3">

            <select
              aria-label="Select project to export"
              value={exportProjectId}
              disabled={isExportModalOpen}
              onChange={(event) => {
                setExportProjectId(event.target.value);
              }}
              className="
                rounded-lg border border-slate-800
                bg-slate-950 px-4 py-2
                text-sm text-slate-100
                focus:border-purple-500
                focus:outline-none
                disabled:opacity-50
              "
            >
              <option value="" disabled>
                Select project to export
              </option>

              {exportableProjects.map((project) => (
                <option
                  key={project.id}
                  value={project.id}
                >
                  {project.name}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={
                !canExportSelectedProject ||
                apiStatus !== true ||
                isExportModalOpen
              }
              onClick={() => {
                setIsExportModalOpen(true);
              }}
              className="
                flex items-center justify-center gap-2
                rounded-lg bg-purple-600 px-4 py-2
                text-sm font-semibold text-white
                transition hover:bg-purple-500
                disabled:cursor-not-allowed
                disabled:opacity-50
              "
            >
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" x2="12" y1="15" y2="3" />
              </svg>

              Export Report
            </button>

          </div>
        )}

      </header>

      <main className="flex-1 p-6 max-w-7xl w-full mx-auto space-y-6">

        {/* Board heading and WebSocket status */}
        <div className="flex items-center justify-between">

          <div>

            <div className="flex flex-wrap items-center gap-3">

              <h2 className="text-2xl font-bold text-slate-100">
                Project Tasks &amp; Kanban Board
              </h2>

              <ProjectWebSocketConnections
                projects={projects}
                onMessage={handleWebSocketMessage}
                editingTask={editingTask}
                onEditingLocksChange={handleEditingLocksChange}
              />

            </div>

            <p className="text-sm text-slate-400">
              Fullstack integration connecting Next.js frontend to FastAPI backend.
            </p>

          </div>

          <button
            type="button"
            onClick={() => setIsModalOpen(true)}
            className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-semibold text-white hover:bg-purple-500"
          >
            <Plus className="w-4 h-4" />
            Create Project
          </button>

        </div>

        {/* Backend availability notice */}
        {apiStatus === false && (
          <div
            role="status"
            className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-500/20 bg-amber-500/10 px-4 py-3 text-sm text-amber-300"
          >

            <span
              aria-hidden="true"
              className="h-2 w-2 rounded-full bg-amber-400 animate-pulse"
            />

            <span>
              Backend unavailable. Attempting to reconnect automatically.
              {projects.length > 0 &&
                ' Previously loaded data is still visible.'}
            </span>

          </div>
        )}

        {/* Projects section */}
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">

          <h3 className="mb-4 text-lg font-semibold text-white">
            Your Projects ({projects.length})
          </h3>

          {projectError && (
            <div
              role="alert"
              className="mb-4 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-400"
            >
              {projectError}
            </div>
          )}

          {projects.length === 0 ? (

            <p className="text-sm text-slate-400">

              {apiStatus === false
                ? 'Backend unavailable. Waiting for reconnection...'
                : apiStatus === null
                  ? 'Connecting to the backend...'
                  : projectsLoadError
                    ? 'Unable to load projects. Retrying automatically...'
                    : !projectsLoaded
                      ? 'Loading projects...'
                      : 'No projects found. Create your first project!'}

            </p>

          ) : (

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">

              {projects.map((project) => (

                <div
                  key={project.id}
                  className="rounded-lg border border-slate-800 bg-slate-950 p-4"
                >

                  <div className="flex items-start justify-between gap-2">

                    <h4 className="font-semibold text-white">
                      {project.name}
                    </h4>

                    {project.role && (

                      <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-1 text-[10px] font-semibold text-slate-300">

                        {project.role.replace(
                          /_/g,
                          ' '
                        )}

                      </span>

                    )}

                  </div>

                  <p className="mt-2 text-sm text-slate-400">
                    Client: {project.client_name}
                  </p>

                  <div className="mt-4 flex flex-wrap items-center gap-2">

                    <button
                      type="button"
                      onClick={() =>
                        setActivityProjectId(
                          project.id
                        )
                      }
                      disabled={
                        deletingProjectIds.has(
                          project.id
                        )
                      }
                      className="flex items-center gap-2 rounded-lg border border-purple-500/20 bg-purple-500/10 px-3 py-2 text-xs font-medium text-purple-300 hover:bg-purple-500/20 disabled:opacity-50"
                    >
                      <Activity className="h-4 w-4" />
                      Activity
                    </button>

                    {project.role === 'ADMIN' && (

                      <button
                        type="button"
                        onClick={() =>
                          deleteProject(project)
                        }
                        disabled={
                          deletingProjectIds.has(
                            project.id
                          )
                        }
                        aria-label={`Delete project ${project.name}`}
                        className="flex items-center gap-2 rounded-lg border border-red-900 bg-red-950/40 px-3 py-2 text-xs font-semibold text-red-400 hover:bg-red-950 disabled:cursor-not-allowed disabled:opacity-50"
                      >

                        <Trash2 className="h-4 w-4" />

                        {deletingProjectIds.has(
                          project.id
                        )
                          ? 'Deleting...'
                          : 'Delete Project'}

                      </button>

                    )}

                  </div>

                </div>

              ))}

            </div>

          )}

        </div>

        {/* Task creation form */}
        <div className="space-y-2">

          <form
            onSubmit={addTask}
            className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900 p-4"
          >

            {/* Task title */}
            <input
              type="text"
              aria-label="Task title"
              placeholder="Add new task title..."
              value={newTaskTitle}
              disabled={isAddingTask}
              onChange={(event) =>
                setNewTaskTitle(
                  event.target.value
                )
              }
              className="min-w-0 flex-1 rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50"
            />

            {/* Project selection */}
            <select
              aria-label="Select project"
              value={
                hasSelectedProject
                  ? selectedProjectId
                  : ''
              }
              disabled={
                isAddingTask ||
                writableProjects.length === 0
              }
              onChange={(event) => {
                setSelectedProjectId(event.target.value);
                setNewTaskAssignee('');
                setProjectOptions(null);
                setProjectOptionsError(false);
              }}
              className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50 lg:max-w-56"
            >

              <option value="" disabled>
                Select Project
              </option>

              {writableProjects.map((project) => (

                <option
                  key={project.id}
                  value={project.id}
                >
                  {project.name}
                </option>

              ))}

            </select>

            {/* Priority selection */}
            <select
              aria-label="Select priority"
              value={newTaskPriority}
              disabled={isAddingTask}
              onChange={(event) =>
                setNewTaskPriority(
                  event.target.value as TaskPriority
                )
              }
              className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50"
            >

              <option value="LOW">
                Low Priority
              </option>

              <option value="MEDIUM">
                Medium Priority
              </option>

              <option value="HIGH">
                High Priority
              </option>

            </select>

            {/* Optional task metadata */}
            <label className="flex min-w-44 flex-col gap-1 text-xs text-slate-400">
              Assignee
              <select
                aria-label="Task assignee"
                value={newTaskAssignee}
                onChange={(event) => setNewTaskAssignee(event.target.value)}
                disabled={
                  isAddingTask ||
                  !hasSelectedProject ||
                  projectOptions?.projectId !== selectedProjectId
                }
                className={taskMetadataInputClass}
              >
                <option value="">Unassigned</option>
                {availableProjectMembers.map((member) => (
                  <option key={member.id} value={member.id}>
                    {member.name}
                    {member.id === projectOptions?.options.current_user_id
                      ? ' (Me)'
                      : ''}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex min-w-44 flex-1 flex-col gap-1 text-xs text-slate-400">
              Labels
              <input
                type="text"
                aria-label="Task labels"
                placeholder="backend, bug"
                value={newTaskLabels}
                onChange={(event) => setNewTaskLabels(event.target.value)}
                disabled={isAddingTask}
                className={taskMetadataInputClass}
              />
            </label>

            <label className="flex min-w-40 flex-col gap-1 text-xs text-slate-400">
              Due date
              <input
                type="date"
                aria-label="Task due date"
                value={newTaskDueDate}
                onChange={(event) => setNewTaskDueDate(event.target.value)}
                disabled={isAddingTask}
                className={taskMetadataInputClass + ' [color-scheme:dark]'}
              />
            </label>

            {projectOptionsError && (
              <p className="w-full text-xs text-amber-300">
                Unable to load project members. You can still create an unassigned task.
              </p>
            )}

            {/* Submit button */}
            <button
              type="submit"
              disabled={
                isAddingTask ||
                !newTaskTitle.trim() ||
                !hasSelectedProject
              }
              className="flex items-center justify-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-purple-500 disabled:cursor-not-allowed disabled:opacity-50"
            >

              <Plus className="h-4 w-4" />

              {isAddingTask
                ? 'Adding...'
                : 'Add Task'}

            </button>

          </form>

          {taskError && (

            <p
              className="text-sm text-red-400"
              role="alert"
            >
              {taskError}
            </p>

          )}

        </div>

        {/* PostgreSQL full-text search, synchronized with the URL */}
        <TaskSearchBar value={searchText} onChange={handleSearchChange} />
        {/* Multi-criteria filters, shared through URL search params */}
        <FilterBar
          filters={filters}
          options={filterOptions}
          onChange={handleFiltersChange}
        />

        {filterOptionsLoading && projectsLoaded && (
          <p role="status" className="text-xs text-slate-400">
            Loading filter options...
          </p>
        )}

        {filterOptionsError && (
          <div role="alert" className="flex items-center gap-2 text-sm text-amber-300">
            Could not load assignees and labels.
            <button
              type="button"
              onClick={refreshFilterOptions}
              className="underline hover:text-white"
            >
              Retry
            </button>
          </div>
        )}

        {searchActive ? (
          <div className="space-y-2 text-sm text-slate-400" aria-live="polite">
            {apiStatus === false ? (
              <p>Search is unavailable while the API is offline.</p>
            ) : searchError ? (
              <p role="alert" className="text-red-400">
                {searchError}{' '}
                <button type="button" className="underline" onClick={() => setSearchRetry((n) => n + 1)}>
                  Retry
                </button>
              </p>
            ) : searchLoading || searchData?.scope !== viewScope ? (
              <p role="status">Searching tasks...</p>
            ) : (
              <p>
                {visibleTasks.length === 0
                  ? 'No matching tasks found.'
                  : `${visibleTasks.length} matching task${visibleTasks.length === 1 ? '' : 's'}`}
                {searchData.results.length === 100 && ' · Showing up to 100 results. Refine your search to narrow them.'}
              </p>
            )}
          </div>
        ) : filtersActive && (
          <p className="text-sm text-slate-400" aria-live="polite">
            {visibleTasks.length} matching task{visibleTasks.length === 1 ? '' : 's'} loaded
          </p>
        )}

        {/* Keep the underlying state for local optimistic updates and rollback. */}
        <KanbanBoard
          tasks={visibleTasks}
          projects={projects}
          setTasks={setTasks}
          onDeleteTask={deleteTask}
          onActivityChange={refreshActivity}
          latestTaskMovements={latestTaskMovements}
          editingLocksByProject={editingLocksByProject}
          onEditingTaskChange={setEditingTask}
          assignees={filterOptions.assignees}
          filtersActive={filtersActive}
          deepLinkProjectId={deepLinkProjectId}
          deepLinkTaskId={deepLinkTaskId}
          onCloseDeepLink={closeDeepLink}
        />

        {/* Normal cursor pagination resumes when search is cleared. */}
        {!searchActive && (
          <div className="space-y-2">
            {projects.map((project) => (
              <TaskList
                key={`${project.id}:${filterQuery}`}
                projectId={project.id}
                projectName={project.name}
                filterQuery={filterQuery}
                onTasksLoaded={handleTasksLoaded}
              />
            ))}
          </div>
        )}

      </main>

      {/* Activity feed drawer */}
      {activityProject && (

        <ActivityFeedDrawer
          key={activityProject.id}
          projectId={activityProject.id}
          projectName={activityProject.name}
          refreshKey={activityRefreshKey}
          onClose={closeActivity}
        />

      )}

      {/* Project creation modal */}
      {isModalOpen && (

        <CreateProjectModal
          onClose={() =>
            setIsModalOpen(false)
          }
          onProjectCreated={fetchProjects}
        />

      )}

      {/* Sprint report export modal */}
      {isExportModalOpen && canExportSelectedProject && (
        <ExportModal
          key={exportProjectId}
          isOpen={isExportModalOpen}
          projectId={exportProjectId}
          onClose={closeExportModal}
        />
      )}

      {/* Delete errors and undo notifications */}
      <div className="fixed inset-x-4 bottom-4 z-[60] space-y-2 sm:left-auto sm:right-6 sm:w-96">

        {deleteError && (

          <div
            role="alert"
            className="rounded-lg border border-red-800 bg-slate-950 px-4 py-3 text-sm text-red-300 shadow-lg"
          >
            {deleteError}
          </div>

        )}

        {deleteToasts.map((toast) => (

          <div
            key={toast.taskId}
            className="flex items-center justify-between gap-4 rounded-lg border border-slate-700 bg-slate-900 px-4 py-3 shadow-lg"
          >

            <div
              role="status"
              className="min-w-0"
            >

              <p className="text-sm font-semibold text-white">
                Task Deleted
              </p>

              <p className="truncate text-xs text-slate-400">
                {toast.title}
              </p>

            </div>

            <button
              type="button"
              disabled={toast.isRestoring}
              onClick={() => undoDelete(toast)}
              aria-label={`Undo deletion of ${toast.title}`}
              className="shrink-0 rounded-md px-3 py-2 text-sm font-semibold text-purple-300 hover:bg-purple-950 focus-visible:outline focus-visible:outline-purple-400 disabled:opacity-50"
            >

              {toast.isRestoring
                ? 'Restoring...'
                : 'Undo'}

            </button>

          </div>

        ))}

      </div>

      {/* Live API health indicator */}
      <footer className="border-t border-slate-800 bg-slate-900 px-6 py-3 flex justify-end">

        <span
          role="status"
          aria-live="polite"
          className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold ${
            apiStatus === true
              ? 'border-green-800 bg-green-950 text-green-400'
              : apiStatus === false
                ? 'border-red-800 bg-red-950 text-red-400'
                : 'border-slate-700 bg-slate-800 text-slate-300'
          }`}
        >

          <span aria-hidden="true">
            ●
          </span>

          {apiStatus === null
            ? 'Checking API...'
            : apiStatus
              ? 'API Connected'
              : 'API Disconnected'}

        </span>

      </footer>

    </div>
  );
}
