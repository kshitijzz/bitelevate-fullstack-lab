'use client';

import { apiFetch } from '@/lib/api';

import { useEffect, useRef, useState } from 'react';
import type { Dispatch, DragEvent, SetStateAction } from 'react';

import type { Subtask, Task, TaskStatus, TaskMovedEvent ,TaskEditingLocksByProject} from '@/types/task';

import TaskCard from './TaskCard';
import TaskModal from './TaskModal';

type TaskPriority = 'LOW' | 'MEDIUM' | 'HIGH';

interface Project {
  id: string;
  name: string;
  role?: 'ADMIN' | 'PROJECT_MANAGER' | 'MEMBER' | 'VIEWER' | null;
}

interface KanbanBoardProps {
  tasks: Task[];
  projects: Project[];
  setTasks: Dispatch<SetStateAction<Task[]>>;
  onDeleteTask: (task: Task) => Promise<void>;
  onActivityChange?: () => void;
  editingLocksByProject?: TaskEditingLocksByProject;
  latestTaskMovements: { current: Map<string, TaskMovedEvent> };
  onEditingTaskChange?: (task: {
    project_id: string;
    task_id: string;
  } | null) => void;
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
}: KanbanBoardProps) {
  const [draggedTaskId, setDraggedTaskId] =
    useState<string | null>(null);

  const [highlightedTaskIds, setHighlightedTaskIds] =
    useState<Set<string>>(new Set());
  const highlightTimers = useRef(new Map<string, number>());
  const previousTasksRef = useRef(new Map<string, Task>());
  const localTransitions = useRef(new Map<string, TaskStatus>());

  useEffect(() => {
    const previous = previousTasksRef.current;
    const changed: string[] = [];

    for (const task of tasks) {
      const old = previous.get(task.id);
      if (!old || old.status === task.status) continue;

      if (localTransitions.current.get(task.id) === task.status) {
        localTransitions.current.delete(task.id);
        continue;
      }

      localTransitions.current.delete(task.id);
      changed.push(task.id);
    }

    previousTasksRef.current = new Map(
      tasks.map((task) => [task.id, task])
    );

    if (!changed.length) return;

    setHighlightedTaskIds((current) => new Set([...current, ...changed]));

    for (const id of changed) {
      window.clearTimeout(highlightTimers.current.get(id));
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

  useEffect(() => {
    const timers = highlightTimers.current;
    return () => {
      for (const timer of timers.values()) window.clearTimeout(timer);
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

  const pendingPriorityIds = useRef(new Set<string>());

  const requestVersions = useRef(new Map<string, number>());
  const rollbackCache = useRef(new Map<string, TaskStatus>());

  const selectedTask = tasks.find(
    (task) => task.id === selectedTaskId
  );

  // Check whether the current user can modify a task.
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

  // Announce only writable tasks, and only when the selected
  // task or its write permission changes (not on every task update).
  const editingTaskId = selectedTask && canEditTask(selectedTask)
    ? selectedTask.id
    : null;
  const editingProjectId = editingTaskId
    ? selectedTask?.project_id ?? null
    : null;

  useEffect(() => {
    if (!onEditingTaskChange) return;

    if (!editingTaskId || !editingProjectId) {
      onEditingTaskChange(null);
      return;
    }

    onEditingTaskChange({
      project_id: editingProjectId,
      task_id: editingTaskId,
    });

    return () => onEditingTaskChange(null);
  }, [editingTaskId, editingProjectId, onEditingTaskChange]);

  // Update task priority and automatically generate
  // an audit log through the backend PATCH endpoint.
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
        `http://localhost:8000/api/v1/tasks/${encodeURIComponent(task.id)}`,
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

      const updatedTask: Task = await response.json();
      onActivityChange?.();

      setTasks((previousTasks) =>
        previousTasks.map((item) =>
          item.id === task.id
            ? {
                ...item,
                priority: updatedTask.priority,
                updated_at:
                  item.updated_at && updatedTask.updated_at &&
                  Date.parse(item.updated_at) > Date.parse(updatedTask.updated_at)
                    ? item.updated_at
                    : updatedTask.updated_at ?? item.updated_at,
              }
            : item
        )
      );
    } catch (error) {
      console.error('Priority update failed:', error);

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
  function handleSubtaskUpdated(updatedSubtask: Subtask) {
    setTasks((previousTasks) =>
      previousTasks.map((task) => {
        if (task.id !== updatedSubtask.task_id) {
          return task;
        }

        const exists = task.subtasks.some(
          (subtask) => subtask.id === updatedSubtask.id
        );

        return {
          ...task,
          subtasks: exists
            ? task.subtasks.map((subtask) =>
                subtask.id === updatedSubtask.id
                  ? updatedSubtask
                  : subtask
              )
            : [...task.subtasks, updatedSubtask],
        };
      })
    );
  }

  function handleDragStart(
    event: DragEvent<HTMLDivElement>,
    taskId: string
  ) {
    const task = tasks.find((item) => item.id === taskId);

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
    event.dataTransfer.setData('text/plain', taskId);
    event.dataTransfer.effectAllowed = 'move';
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }

  async function handleDrop(
    event: DragEvent<HTMLDivElement>,
    newStatus: TaskStatus
  ) {
    event.preventDefault();

    const taskId =
      draggedTaskId || event.dataTransfer.getData('text/plain');

    if (!taskId) return;

    const task = tasks.find((item) => item.id === taskId);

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

    requestVersions.current.set(taskId, requestVersion);
    rollbackCache.current.set(taskId, task.status);

    setMovingTaskIds(
      (previous) => new Set([...previous, taskId])
    );

    const movementAtStart = latestTaskMovements.current.get(taskId);
    localTransitions.current.set(taskId, newStatus);

    // Optimistic UI update.
    setTasks((previousTasks) =>
      previousTasks.map((item) =>
        item.id === taskId
          ? { ...item, status: newStatus }
          : item
      )
    );

    setDraggedTaskId(null);

    try {
      const response = await apiFetch(
        `http://localhost:8000/api/v1/tasks/${encodeURIComponent(taskId)}`,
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
        throw new Error('Failed to update task status');
      }

      const updatedTask: Task = await response.json();
      onActivityChange?.();

      // Ignore outdated responses.
      if (
        requestVersions.current.get(taskId) !== requestVersion
      ) {
        console.log('Ignoring outdated task response:', taskId);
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
          if (item.id !== taskId) return item;

          const latest = latestTaskMovements.current.get(taskId);
          if (
            latest && latest !== movementAtStart &&
            Date.parse(latest.updated_at) >= Date.parse(updatedAt)
          ) {
            return item;
          }

          if (
            item.updated_at &&
            new Date(updatedAt).getTime() <
              new Date(item.updated_at).getTime()
          ) {
            console.log('Ignoring stale timestamp:', taskId);
            return item;
          }

          return {
            ...item,
            status: updatedTask.status,
            updated_at: updatedAt,
          };
        })
      );
    } catch (error) {
      console.error('Task update failed:', error);

      // Roll back the optimistic update if the request fails.
      if (
        requestVersions.current.get(taskId) === requestVersion
      ) {
        const previousStatus = rollbackCache.current.get(taskId);

        if (previousStatus) {
          const latest = latestTaskMovements.current.get(taskId);
          const authoritativeMovement = latest && latest !== movementAtStart;
          if (!authoritativeMovement) {
            localTransitions.current.set(taskId, previousStatus);
          }
          setTasks((previousTasks) =>
            previousTasks.map((item) =>
              item.id === taskId && !authoritativeMovement && item.status === newStatus && item.updated_at === task.updated_at
                 ? { ...item, status: previousStatus }
                : item
            )
          );
        }
      }
    } finally {
      if (
        requestVersions.current.get(taskId) === requestVersion
      ) {
        rollbackCache.current.delete(taskId);

        setMovingTaskIds((previous) => {
          const next = new Set(previous);
          next.delete(taskId);
          return next;
        });
      }
    }
  }

  function getProjectName(projectId: string) {
    return (
      projects.find((project) => project.id === projectId)?.name ??
      'Unknown project'
    );
  }

  return (
    <>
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
            (task) => task.status === column.status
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
              <div className="mb-4 flex items-center justify-between border-b border-slate-800 pb-2">
                <h3
                  className={`text-sm font-semibold ${column.color}`}
                >
                  {column.title} ({columnTasks.length})
                </h3>
              </div>

              <div className="min-h-40 space-y-3">
                {columnTasks.map((task) => {
                  const canEdit = canEditTask(task);

                  const isBusy =
                    updatingPriorityIds.has(task.id) ||
                    movingTaskIds.has(task.id);

                  return (
                    <div key={task.id}>
                      <div
                        draggable={canEdit && !isBusy}
                        onDragStart={(event) =>
                          handleDragStart(event, task.id)
                        }
                        onDragEnd={() => setDraggedTaskId(null)}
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
                          project={getProjectName(task.project_id)}
                          priority={task.priority}
                          status={task.status}
                          subtasks={task.subtasks}
                          onClick={() =>
                            setSelectedTaskId(task.id)
                          }
                          canEdit={canEdit}
                          isUpdatingPriority={isBusy}
                          onPriorityChange={(priority) =>
                            void updateTaskPriority(task, priority)
                          }
                        />
                      </div>

                      {/* Only authorized users can delete tasks. */}
                      {canEdit && (
                        <button
                          type="button"
                          onClick={() => void onDeleteTask(task)}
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

                {columnTasks.length === 0 && (
                  <p className="rounded-lg border border-dashed border-slate-800 py-8 text-center text-xs text-slate-600">
                    Drop tasks here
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
      (editingLocksByProject[selectedTask.project_id] ?? [])
        .filter((lock) => lock.task_id === selectedTask.id)
    }
    onClose={() => setSelectedTaskId(null)}
    onSubtaskUpdated={handleSubtaskUpdated}
    onTaskUpdated={(updatedTask) => {
      setTasks((previous) =>
        previous.map((item) => {
          if (
            item.id !== updatedTask.id ||
            item.version > updatedTask.version
          ) {
            return item;
          }

          return {
            ...item,
            description: updatedTask.description,
            version: updatedTask.version,
          };
        })
      );

      onActivityChange?.();
    }}
  />
)}
    </>
  );
}
