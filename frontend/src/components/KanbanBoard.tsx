'use client';

import { apiFetch } from '@/lib/api';
import { isTask } from '@/types/task';

import {
  useEffect,
  useRef,
  useState,
} from 'react';

import type {
  Dispatch,
  DragEvent,
  SetStateAction,
} from 'react';

import type {
  Subtask,
  Task,
  TaskStatus,
  TaskPriority,
  TaskMovedEvent,
  TaskEditingLocksByProject,
  FilterAssignee,
} from '@/types/task';

import {
  UserRound,
  CalendarDays,
} from 'lucide-react';

import TaskCard from './TaskCard';
import TaskModal from './TaskModal';

interface Project {
  id: string;
  name: string;
  role?:
    | 'ADMIN'
    | 'PROJECT_MANAGER'
    | 'MEMBER'
    | 'VIEWER'
    | null;
}

interface KanbanBoardProps {
  tasks: Task[];
  projects: Project[];
  setTasks: Dispatch<SetStateAction<Task[]>>;

  onDeleteTask: (task: Task) => Promise<void>;

  onActivityChange?: () => void;

  editingLocksByProject?: TaskEditingLocksByProject;

  latestTaskMovements: {
    current: Map<string, TaskMovedEvent>;
  };

  onEditingTaskChange?: (
    task: {
      project_id: string;
      task_id: string;
    } | null
  ) => void;

  // Filter bar integration
  assignees?: FilterAssignee[];
  filtersActive?: boolean;
  deepLinkProjectId: string;
  deepLinkTaskId: string;
  onCloseDeepLink: () => void;
}

const columns: {
  status: TaskStatus;
  title: string;
  color: string;
}[] = [
  {
    status: 'TODO',
    title: 'To Do',
    color: 'text-amber-400',
  },
  {
    status: 'IN_PROGRESS',
    title: 'In Progress',
    color: 'text-blue-400',
  },
  {
    status: 'DONE',
    title: 'Completed',
    color: 'text-emerald-400',
  },
];

export default function KanbanBoard({
  tasks,
  projects,
  setTasks,
  onDeleteTask,
  onActivityChange,
  latestTaskMovements,
  onEditingTaskChange,
  editingLocksByProject = {},
  assignees = [],
  filtersActive = false,
  deepLinkProjectId,
  deepLinkTaskId,
  onCloseDeepLink,
}: KanbanBoardProps) {
  const [draggedTaskId, setDraggedTaskId] =
    useState<string | null>(null);

  const [highlightedTaskIds, setHighlightedTaskIds] =
    useState<Set<string>>(new Set());

  const highlightTimers =
    useRef(new Map<string, number>());

  const previousTasksRef =
    useRef(new Map<string, Task>());

  const localTransitions =
    useRef(new Map<string, TaskStatus>());

  // Highlight tasks moved by other connected users.
  useEffect(() => {
    const previous = previousTasksRef.current;

    const changed: string[] = [];

    for (const task of tasks) {
      const old = previous.get(task.id);

      if (!old || old.status === task.status) {
        continue;
      }

      if (
        localTransitions.current.get(task.id) ===
        task.status
      ) {
        localTransitions.current.delete(task.id);

        continue;
      }

      localTransitions.current.delete(task.id);

      changed.push(task.id);
    }

    previousTasksRef.current = new Map(
      tasks.map((task) => [task.id, task])
    );

    if (!changed.length) {
      return;
    }

    setHighlightedTaskIds(
      (current) => new Set([...current, ...changed])
    );

    for (const id of changed) {
      window.clearTimeout(
        highlightTimers.current.get(id)
      );

      const timer = window.setTimeout(() => {
        highlightTimers.current.delete(id);

        setHighlightedTaskIds((current) => {
          const next = new Set(current);

          next.delete(id);

          return next;
        });

      }, 900);

      highlightTimers.current.set(id, timer);
    }
  }, [tasks]);

  // Clean up highlight timers.
  useEffect(() => {
    const timers = highlightTimers.current;

    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }

      timers.clear();
    };
  }, []);

  const [selectedTaskId, setSelectedTaskId] =
    useState<string | null>(null);

  const [updatingPriorityIds, setUpdatingPriorityIds] =
    useState<Set<string>>(new Set());

  const [priorityError, setPriorityError] =
    useState<string | null>(null);

  const [movingTaskIds, setMovingTaskIds] =
    useState<Set<string>>(new Set());

  const pendingPriorityIds =
    useRef(new Set<string>());

  const requestVersions =
    useRef(new Map<string, number>());

  const rollbackCache =
    useRef(new Map<string, TaskStatus>());

  // A linked task may not be in any currently loaded cursor page.
  const [linkedTask, setLinkedTask] = useState<Task | null>(null);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [linkRetry, setLinkRetry] = useState(0);
  const [linkLoading, setLinkLoading] = useState(false);

  useEffect(() => {
    setLinkedTask(null);
    setLinkError(null);
    setLinkLoading(false);
    if (!deepLinkTaskId && !deepLinkProjectId) return;
    if (!deepLinkTaskId || !deepLinkProjectId) {
      setLinkError('This task link is incomplete.');
      return;
    }

    const controller = new AbortController();
    let disposed = false;
    setLinkLoading(true);

    async function loadLinkedTask() {
      try {
        const response = await apiFetch(
          `/api/v1/tasks/${encodeURIComponent(deepLinkTaskId)}/editing-context`,
          { signal: controller.signal }
        );
        if (response.status === 403 || response.status === 404) {
          if (!disposed) setLinkError('This task is unavailable or you do not have access.');
          return;
        }
        if (!response.ok) throw new Error('Could not open linked task');
        const data = await response.json();

        if (!isTask(data.task) ||
            data.task.id !== deepLinkTaskId ||
            data.task.project_id !== deepLinkProjectId) {
          throw new Error('Invalid task link');
        }

        if (!disposed) {
          setSelectedTaskId(null);
          setLinkedTask(data.task);
        }
      } catch (error) {
        if (!disposed && !controller.signal.aborted) {
          setLinkError('Could not open this task. Please try again.');
        }
      } finally {
        if (!disposed) setLinkLoading(false);
      }
    }

    void loadLinkedTask();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [deepLinkProjectId, deepLinkTaskId, linkRetry]);

  const activeLinkedTask =
    linkedTask?.id === deepLinkTaskId && linkedTask.project_id === deepLinkProjectId
      ? linkedTask
      : null;

  const selectedTask = activeLinkedTask ?? tasks.find(
    (task) => task.id === selectedTaskId
  );

  function closeSelectedTask() {
    setSelectedTaskId(null);
    if (activeLinkedTask) {
      setLinkedTask(null);
      onCloseDeepLink();
    }
  }

  // Close a selected task if it no longer matches
  // the active filters or has been deleted.
  useEffect(() => {
    if (selectedTaskId && !selectedTask) {
      setSelectedTaskId(null);
    }
  }, [selectedTaskId, selectedTask]);

  // Clear drag state when the task is no longer visible.
  useEffect(() => {
    if (
      draggedTaskId &&
      !tasks.some((task) => task.id === draggedTaskId)
    ) {
      setDraggedTaskId(null);
    }
  }, [draggedTaskId, tasks]);

  // Check role-based write permissions.
  function canEditTask(task: Task): boolean {
    const project = projects.find(
      (item) => item.id === task.project_id
    );

    return (
      project?.role === 'ADMIN' ||
      project?.role === 'PROJECT_MANAGER' ||
      project?.role === 'MEMBER'
    );
  }

  // Announce editing only when the selected task
  // and its permissions allow modification.
  const editingTaskId =
    selectedTask && canEditTask(selectedTask)
      ? selectedTask.id
      : null;

  const editingProjectId = editingTaskId
    ? selectedTask?.project_id ?? null
    : null;

  useEffect(() => {
    if (!onEditingTaskChange) {
      return;
    }

    if (!editingTaskId || !editingProjectId) {
      onEditingTaskChange(null);

      return;
    }

    onEditingTaskChange({
      project_id: editingProjectId,
      task_id: editingTaskId,
    });

    return () => onEditingTaskChange(null);

  }, [
    editingTaskId,
    editingProjectId,
    onEditingTaskChange,
  ]);

  // Update task priority.
  async function updateTaskPriority(
    task: Task,
    newPriority: TaskPriority
  ) {
    if (
      !canEditTask(task) ||
      task.priority === newPriority ||
      pendingPriorityIds.current.has(task.id) ||
      rollbackCache.current.has(task.id)
    ) {
      return;
    }

    pendingPriorityIds.current.add(task.id);

    setUpdatingPriorityIds(
      (previous) => new Set([...previous, task.id])
    );

    setPriorityError(null);

    try {
      const response = await apiFetch(
        `http://localhost:8000/api/v1/tasks/${encodeURIComponent(
          task.id
        )}`,
        {
          method: 'PATCH',

          headers: {
            'Content-Type': 'application/json',
          },

          body: JSON.stringify({
            priority: newPriority,
          }),
        }
      );

      if (response.status === 403) {
        setPriorityError(
          'You do not have permission to update this task.'
        );

        return;
      }

      if (!response.ok) {
        throw new Error(
          `Priority update failed: ${response.status}`
        );
      }

      const updatedTask: Task =
        await response.json();

      setTasks((previousTasks) =>
        previousTasks.map((item) => {
          if (
            item.id !== task.id ||
            item.version > updatedTask.version
          ) {
            return item;
          }

          const hasNewerTimestamp = Boolean(
            item.updated_at &&
            updatedTask.updated_at &&
            Date.parse(item.updated_at) >
              Date.parse(updatedTask.updated_at)
          );

          return {
            ...item,

            priority: updatedTask.priority,

            version: Math.max(
              item.version,
              updatedTask.version
            ),

            updated_at: hasNewerTimestamp
              ? item.updated_at
              : updatedTask.updated_at ??
                item.updated_at,
          };
        })
      );

      onActivityChange?.();

    } catch (error) {
      console.error(
        'Priority update failed:',
        error
      );

      setPriorityError(
        'Could not update task priority. Please try again.'
      );

    } finally {
      pendingPriorityIds.current.delete(task.id);

      setUpdatingPriorityIds((previous) => {
        const next = new Set(previous);

        next.delete(task.id);

        return next;
      });
    }
  }

  // Preserve existing subtask functionality.
  function handleSubtaskUpdated(
    updatedSubtask: Subtask
  ) {
    function updateSubtask(task: Task): Task {
      if (task.id !== updatedSubtask.task_id) return task;
      const exists = task.subtasks.some((subtask) => subtask.id === updatedSubtask.id);
      return {
        ...task,
        subtasks: exists
          ? task.subtasks.map((subtask) =>
              subtask.id === updatedSubtask.id ? updatedSubtask : subtask
            )
          : [...task.subtasks, updatedSubtask],
      };
    }

    setTasks((previous) => previous.map(updateSubtask));
    setLinkedTask((previous) => previous ? updateSubtask(previous) : null);
  }

  // Start dragging a task.
  function handleDragStart(
    event: DragEvent<HTMLDivElement>,
    taskId: string
  ) {
    const task = tasks.find(
      (item) => item.id === taskId
    );

    if (
      !task ||
      !canEditTask(task) ||
      pendingPriorityIds.current.has(taskId) ||
      rollbackCache.current.has(taskId)
    ) {
      event.preventDefault();

      return;
    }

    setDraggedTaskId(taskId);

    event.dataTransfer.setData(
      'text/plain',
      taskId
    );

    event.dataTransfer.effectAllowed = 'move';
  }

  function handleDragOver(
    event: DragEvent<HTMLDivElement>
  ) {
    event.preventDefault();

    event.dataTransfer.dropEffect = 'move';
  }

  // Move task between Kanban columns.
  async function handleDrop(
    event: DragEvent<HTMLDivElement>,
    newStatus: TaskStatus
  ) {
    event.preventDefault();

    const taskId =
      draggedTaskId ||
      event.dataTransfer.getData('text/plain');

    if (!taskId) {
      return;
    }

    const task = tasks.find(
      (item) => item.id === taskId
    );

    if (
      !task ||
      !canEditTask(task) ||
      pendingPriorityIds.current.has(taskId) ||
      rollbackCache.current.has(taskId) ||
      task.status === newStatus
    ) {
      setDraggedTaskId(null);

      return;
    }

    const requestVersion =
      (requestVersions.current.get(taskId) ?? 0) + 1;

    requestVersions.current.set(
      taskId,
      requestVersion
    );

    rollbackCache.current.set(
      taskId,
      task.status
    );

    setMovingTaskIds(
      (previous) => new Set([...previous, taskId])
    );

    const movementAtStart =
      latestTaskMovements.current.get(taskId);

    localTransitions.current.set(
      taskId,
      newStatus
    );

    // Optimistic UI update.
    setTasks((previousTasks) =>
      previousTasks.map((item) =>
        item.id === taskId
          ? {
              ...item,
              status: newStatus,
            }
          : item
      )
    );

    setDraggedTaskId(null);

    try {
      const response = await apiFetch(
        `http://localhost:8000/api/v1/tasks/${encodeURIComponent(
          taskId
        )}`,
        {
          method: 'PATCH',

          headers: {
            'Content-Type': 'application/json',
          },

          body: JSON.stringify({
            status: newStatus,
          }),
        }
      );

      if (!response.ok) {
        throw new Error(
          'Failed to update task status'
        );
      }

      const updatedTask: Task =
        await response.json();

      // Ignore outdated responses.
      if (
        requestVersions.current.get(taskId) !==
        requestVersion
      ) {
        return;
      }

      const updatedAt = updatedTask.updated_at;

      if (typeof updatedAt !== 'string') {
        throw new Error(
          'Missing or invalid updated_at in API response'
        );
      }

      setTasks((previousTasks) =>
        previousTasks.map((item) => {
          if (item.id !== taskId) {
            return item;
          }

          const latest =
            latestTaskMovements.current.get(taskId);

          const hasNewerMovement =
            latest &&
            latest !== movementAtStart &&
            Date.parse(latest.updated_at) >
              Date.parse(updatedAt);

          if (
            hasNewerMovement ||
            item.version > updatedTask.version
          ) {
            return item;
          }

          if (
            item.updated_at &&
            Date.parse(updatedAt) <
              Date.parse(item.updated_at)
          ) {
            return item;
          }

          return {
            ...item,

            status: updatedTask.status,

            updated_at: updatedAt,

            version: updatedTask.version,
          };
        })
      );

      onActivityChange?.();

    } catch (error) {
      console.error(
        'Task update failed:',
        error
      );

      // Roll back the optimistic status update.
      if (
        requestVersions.current.get(taskId) ===
        requestVersion
      ) {
        const previousStatus =
          rollbackCache.current.get(taskId);

        if (previousStatus) {
          const latest =
            latestTaskMovements.current.get(taskId);

          const authoritativeMovement =
            latest &&
            latest !== movementAtStart;

          if (!authoritativeMovement) {
            localTransitions.current.set(
              taskId,
              previousStatus
            );
          }

          setTasks((previousTasks) =>
            previousTasks.map((item) =>
              item.id === taskId &&
              !authoritativeMovement &&
              item.status === newStatus &&
              item.updated_at === task.updated_at
                ? {
                    ...item,
                    status: previousStatus,
                  }
                : item
            )
          );
        }
      }

    } finally {
      if (
        requestVersions.current.get(taskId) ===
        requestVersion
      ) {
        rollbackCache.current.delete(taskId);

        localTransitions.current.delete(taskId);

        setMovingTaskIds((previous) => {
          const next = new Set(previous);

          next.delete(taskId);

          return next;
        });
      }
    }
  }

  function getProjectName(
    projectId: string
  ): string {
    return (
      projects.find(
        (project) => project.id === projectId
      )?.name ?? 'Unknown project'
    );
  }

  // Resolve assignee ID to a readable name.
  function getAssigneeName(
    assigneeId: string | null
  ): string {
    if (!assigneeId) {
      return 'Unassigned';
    }

    return (
      assignees.find(
        (assignee) => assignee.id === assigneeId
      )?.name ?? 'Assigned user'
    );
  }

  const today = new Date()
    .toISOString()
    .slice(0, 10);

  return (
    <>
      {/* Direct email link status */}
      {(deepLinkTaskId || deepLinkProjectId) && (
        <>
          {linkLoading && <p role="status" className="mb-3 text-sm text-slate-400">Opening linked task...</p>}
          {linkError && (
            <div role="alert" className="mb-4 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-400">
              {linkError}{' '}
              <button type="button" className="underline" onClick={() => setLinkRetry((value) => value + 1)}>Retry</button>
              {' · '}
              <button type="button" className="underline" onClick={onCloseDeepLink}>Dismiss</button>
            </div>
          )}
        </>
      )}

      {/* Priority update error */}
      {priorityError && (
        <div
          role="alert"
          className="mb-4 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-400"
        >
          {priorityError}
        </div>
      )}

      {/* Kanban board */}
      <div className="grid grid-cols-1 gap-6 md:grid-cols-3">

        {columns.map((column) => {
          const columnTasks = tasks.filter(
            (task) =>
              task.status === column.status
          );

          return (
            <div
              key={column.status}
              onDragOver={handleDragOver}
              onDrop={(event) =>
                handleDrop(event, column.status)
              }
              className="min-h-64 rounded-xl border border-slate-800 bg-slate-900/80 p-4 transition-colors hover:border-purple-500/40"
            >
              {/* Column header */}
              <div className="mb-4 flex items-center justify-between border-b border-slate-800 pb-2">

                <h3
                  className={`text-sm font-semibold ${column.color}`}
                >
                  {column.title} ({columnTasks.length})
                </h3>

              </div>

              {/* Tasks */}
              <div className="min-h-40 space-y-3">

                {columnTasks.map((task) => {
                  const canEdit = canEditTask(task);

                  const isBusy =
                    updatingPriorityIds.has(task.id) ||
                    movingTaskIds.has(task.id);

                  const isOverdue =
                    Boolean(
                      task.due_date &&
                      task.due_date < today &&
                      task.status !== 'DONE'
                    );

                  return (
                    <div key={task.id}>

                      <div
                        draggable={canEdit && !isBusy}

                        onDragStart={(event) =>
                          handleDragStart(
                            event,
                            task.id
                          )
                        }

                        onDragEnd={() =>
                          setDraggedTaskId(null)
                        }

                        className={`transition-all duration-300 ${
                          canEdit && !isBusy
                            ? 'cursor-grab active:cursor-grabbing'
                            : 'cursor-default'
                        } ${
                          draggedTaskId === task.id
                            ? 'scale-95 opacity-40'
                            : ''
                        } ${
                          highlightedTaskIds.has(task.id)
                            ? 'rounded-lg ring-2 ring-emerald-400/70 shadow-lg shadow-emerald-500/20'
                            : ''
                        }`}
                      >
                        <TaskCard
                          title={task.title}
                          searchHighlight={task.search_highlight}
                          project={getProjectName(
                            task.project_id
                          )}
                          priority={task.priority}
                          status={task.status}
                          subtasks={task.subtasks}

                          onClick={() =>
                            setSelectedTaskId(task.id)
                          }

                          canEdit={canEdit}
                          isUpdatingPriority={isBusy}

                          onPriorityChange={(priority) =>
                            void updateTaskPriority(
                              task,
                              priority
                            )
                          }
                        />

                        {/* Task filtering metadata */}
                        <div className="mt-2 rounded-lg border border-slate-800 bg-slate-950/50 px-3 py-2">

                          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">

                            {/* Assignee */}
                            <span className="inline-flex items-center gap-1.5">

                              <UserRound className="h-3.5 w-3.5" />

                              {getAssigneeName(
                                task.assignee_id
                              )}

                            </span>

                            {/* Due date */}
                            {task.due_date && (
                              <span
                                className={`inline-flex items-center gap-1.5 ${
                                  isOverdue
                                    ? 'text-red-400'
                                    : 'text-slate-400'
                                }`}
                              >

                                <CalendarDays className="h-3.5 w-3.5" />

                                {task.due_date}

                                {isOverdue && ' · Overdue'}

                              </span>
                            )}

                          </div>

                          {/* Task labels */}
                          {task.labels.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1.5">

                              {task.labels.map((label) => (
                                <span
                                  key={label}
                                  className="rounded-full border border-purple-900 bg-purple-950/60 px-2 py-0.5 text-xs font-medium text-purple-300"
                                >
                                  {label}
                                </span>
                              ))}

                            </div>
                          )}

                        </div>

                      </div>

                      {/* Delete task */}
                      {canEdit && (
                        <button
                          type="button"

                          onClick={() =>
                            void onDeleteTask(task)
                          }

                          disabled={isBusy}

                          aria-label={`Delete ${task.title}`}

                          className="mt-1 rounded px-3 py-1 text-xs font-medium text-red-400 hover:bg-red-950 hover:text-red-300 focus-visible:outline focus-visible:outline-red-400 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Delete
                        </button>
                      )}

                    </div>
                  );
                })}

                {/* Empty column */}
                {columnTasks.length === 0 && (
                  <p className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-500">

                    {filtersActive
                      ? 'No matching loaded tasks'
                      : 'Drop tasks here'}

                  </p>
                )}

              </div>

            </div>
          );
        })}

      </div>

      {/* Task description and checklist modal */}
      {selectedTask && (
        <TaskModal
          key={selectedTask.id}

          task={selectedTask}

          canEdit={canEditTask(selectedTask)}

          editingLocks={
            (
              editingLocksByProject[
                selectedTask.project_id
              ] ?? []
            ).filter(
              (lock) =>
                lock.task_id === selectedTask.id
            )
          }

          onClose={closeSelectedTask}

          onSubtaskUpdated={handleSubtaskUpdated}

          onTaskUpdated={(updatedTask) => {
            function mergeTask(item: Task): Task {
              if (item.id !== updatedTask.id ||
                  item.project_id !== updatedTask.project_id ||
                  item.version > updatedTask.version) return item;

              return {
                ...item,
                description: updatedTask.description,
                assignee_id: updatedTask.assignee_id,
                version: updatedTask.version,
                updated_at: item.updated_at && updatedTask.updated_at &&
                  Date.parse(item.updated_at) > Date.parse(updatedTask.updated_at)
                    ? item.updated_at
                    : updatedTask.updated_at ?? item.updated_at,
              };
            }

            setTasks((previous) => previous.map(mergeTask));
            setLinkedTask((previous) => previous ? mergeTask(previous) : null);
            onActivityChange?.();
          }}
        />
      )}

    </>
  );
}