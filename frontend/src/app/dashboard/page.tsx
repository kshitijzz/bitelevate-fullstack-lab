'use client';
import { apiFetch } from '@/lib/api';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Kanban, Plus, Trash2, Activity } from 'lucide-react';

import CreateProjectModal from '@/components/CreateProjectModal';
import KanbanBoard from '@/components/KanbanBoard';
import TaskList from '@/components/TaskList';

import type { Task } from '@/types/task';

import ActivityFeedDrawer from '@/components/ActivityFeedDrawer';

const API_URL = 'http://localhost:8000';
const UNDO_DURATION_MS = 10_000;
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

export default function FullstackDashboard() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [newTaskPriority, setNewTaskPriority] =useState<TaskPriority>('MEDIUM');
  const [apiStatus, setApiStatus] = useState<boolean | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isAddingTask, setIsAddingTask] = useState(false);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteToasts, setDeleteToasts] = useState<DeleteToast[]>([]);
  const [activityProjectId, setActivityProjectId] =useState<string | null>(null);

  const [activityRefreshKey, setActivityRefreshKey] =useState(0);

  const [deletingProjectIds, setDeletingProjectIds] = useState<Set<string>>(new Set());
  const [projectError, setProjectError] = useState<string | null>(null);
  const deletedProjectIds = useRef(new Set<string>());
  const pendingProjectIds = useRef(new Set<string>());
  const toastProjects = useRef(new Map<string, string>());

  const deletedTaskIds = useRef(new Set<string>());
  const pendingTaskIds = useRef(new Set<string>());
  const toastTimers = useRef(new Map<string, number>());
  
  const activityProject = projects.find(
  (project) => project.id === activityProjectId
  );

  const refreshActivity = useCallback(() => {
    setActivityRefreshKey((previous) => previous + 1);
  }, []);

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

  const hasSelectedProject = writableProjects.some(
    (project) => project.id === selectedProjectId
  );

  const fetchProjects = useCallback(async () => {
    try {
      const response = await apiFetch(`${API_URL}/api/v1/projects`);

      if (!response.ok) {
        throw new Error('Failed to fetch projects');
      }

      const data: Project[] = await response.json();
      setProjects(data.filter((project) => !deletedProjectIds.current.has(project.id)));
    } catch (error) {
      console.error('Error fetching projects:', error);
    }
  }, []);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  useEffect(() => {
    async function checkAPI() {
      try {
        const response = await fetch(`${API_URL}/health`);
        setApiStatus(response.ok);
      } catch {
        setApiStatus(false);
      }
    }

    checkAPI();
  }, []);

  useEffect(() => {
    const timers = toastTimers.current;

    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }

      timers.clear();
    };
  }, []);

  const handleTasksLoaded = useCallback((newTasks: Task[]) => {
    // A page requested before deletion may still contain the deleted task.
    const visibleTasks = newTasks.filter(
      (task) => !deletedTaskIds.current.has(task.id) &&
        !deletedProjectIds.current.has(task.project_id)
    );

    setTasks((previousTasks) => {
      const existingIds = new Set(previousTasks.map((task) => task.id));
      const uniqueTasks = visibleTasks.filter(
        (task) => !existingIds.has(task.id)
      );

      return [...previousTasks, ...uniqueTasks];
    });
  }, []);

  function dismissDeleteToast(taskId: string) {
    toastProjects.current.delete(taskId);
    const timer = toastTimers.current.get(taskId);

    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimers.current.delete(taskId);
    }

    setDeleteToasts((previous) =>
      previous.filter((toast) => toast.taskId !== taskId)
    );
  }

  async function deleteProject(project: Project) {
    if (project.role !== 'ADMIN') {
      setProjectError('Only administrators can delete projects from the dashboard.');
      return;
    }
    if (pendingProjectIds.current.has(project.id) || deletedProjectIds.current.has(project.id)) return;
    if (!window.confirm(`Delete "${project.name}"?\n\nAll associated tasks and subtasks will be permanently deleted. This cannot be undone.`)) return;

    pendingProjectIds.current.add(project.id);
    setDeletingProjectIds((previous) => new Set([...previous, project.id]));
    setProjectError(null);
    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/projects/${encodeURIComponent(project.id)}`,
        { method: 'DELETE' }
      );
      if (response.status === 403) {
        setProjectError('You do not have permission to delete this project.');
        await fetchProjects();
        return;
      }
      if (!response.ok) throw new Error(`Project deletion failed: ${response.status}`);
      deletedProjectIds.current.add(project.id);
      setActivityProjectId((current) => current === project.id ? null : current);
      setProjects((previous) => previous.filter((item) => item.id !== project.id));
      setTasks((previous) => previous.filter((task) => task.project_id !== project.id));
      for (const [taskId, projectId] of toastProjects.current) {
        if (projectId === project.id) dismissDeleteToast(taskId);
      }
      setDeleteToasts((previous) => previous.filter((toast) => toast.projectId !== project.id));
    } catch (error) {
      console.error('Error deleting project:', error);
      setProjectError('Could not delete the project. Please try again.');
    } finally {
      pendingProjectIds.current.delete(project.id);
      setDeletingProjectIds((previous) => {
        const next = new Set(previous);
        next.delete(project.id);
        return next;
      });
    }
  }

  async function deleteTask(task: Task) {
    if (
      deletedProjectIds.current.has(task.project_id) ||
      pendingTaskIds.current.has(task.id) ||
      deletedTaskIds.current.has(task.id)
    ) {
      return;
    }

    pendingTaskIds.current.add(task.id);
    setDeleteError(null);

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/tasks/${encodeURIComponent(task.id)}`,
        { method: 'DELETE' }
      );

      if (!response.ok) {
        throw new Error(`Delete failed with status ${response.status}`);
      }

      deletedTaskIds.current.add(task.id);
      setTasks((previous) => previous.filter((item) => item.id !== task.id));

      if (deletedProjectIds.current.has(task.project_id)) return;

      const toast: DeleteToast = {
        taskId: task.id,
        projectId: task.project_id,
        title: task.title,
        expiresAt: Date.now() + UNDO_DURATION_MS,
        isRestoring: false,
      };

      const timer = window.setTimeout(
        () => dismissDeleteToast(task.id),
        UNDO_DURATION_MS
      );

      toastTimers.current.set(task.id, timer);
      toastProjects.current.set(task.id, task.project_id);
      setDeleteToasts((previous) => [...previous, toast]);
    } catch (error) {
      console.error('Error deleting task:', error);
      setDeleteError('Could not delete the task. Please try again.');
    } finally {
      pendingTaskIds.current.delete(task.id);
    }
  }

  async function undoDelete(toast: DeleteToast) {
    const { taskId, expiresAt } = toast;
    if (deletedProjectIds.current.has(toast.projectId)) {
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
        item.taskId === taskId ? { ...item, isRestoring: true } : item
      )
    );

    try {
      const response = await apiFetch(
        `${API_URL}/api/v1/tasks/${encodeURIComponent(taskId)}/restore`,
        { method: 'POST' }
      );

      if (!response.ok) {
        throw new Error(`Restore failed with status ${response.status}`);
      }

      const restoredTask: Task = await response.json();
      if (deletedProjectIds.current.has(restoredTask.project_id)) {
        dismissDeleteToast(taskId);
        return;
      }

      deletedTaskIds.current.delete(taskId);
      setTasks((previous) => [
        ...previous.filter((task) => task.id !== taskId),
        restoredTask,
      ]);

      dismissDeleteToast(taskId);
    } catch (error) {
      console.error('Error restoring task:', error);
      setDeleteError('Could not restore the task.');
      setDeleteToasts((previous) =>
        previous.map((item) =>
          item.taskId === taskId ? { ...item, isRestoring: false } : item
        )
      );
    } finally {
      pendingTaskIds.current.delete(taskId);
    }
  }

  async function addTask(event: React.FormEvent<HTMLFormElement>) {
  event.preventDefault();

  const title = newTaskTitle.trim();

  if (!title || isAddingTask) return;

  setTaskError(null);

  if (!hasSelectedProject) {
    setTaskError('Please select a project you can edit.');
    return;
  }

  setIsAddingTask(true);

  try {
    const response = await apiFetch(`${API_URL}/api/v1/tasks`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        title,
        status: 'TODO',
        project_id: selectedProjectId,
        priority: newTaskPriority,
      }),
    });

    if (response.status === 403) {
      setTaskError('You do not have permission to create tasks in this project.');
      await fetchProjects();
      return;
    }

    if (!response.ok) {
      throw new Error('Failed to create task');
    }

    const newTask: Task = await response.json();

    handleTasksLoaded([newTask]);
    refreshActivity();

    setNewTaskTitle('');
    setNewTaskPriority('MEDIUM');

  } catch (error) {
    console.error('Error creating task:', error);
    setTaskError('Could not create task. Please try again.');
  } finally {
    setIsAddingTask(false);
  }
}

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col">
      <header className="h-16 border-b border-slate-800 bg-slate-900 px-6 flex items-center justify-between">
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
      </header>

      <main className="flex-1 p-6 max-w-7xl w-full mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-2xl font-bold text-slate-100">
              Project Tasks &amp; Kanban Board
            </h2>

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

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <h3 className="mb-4 text-lg font-semibold text-white">
            Your Projects ({projects.length})
          </h3>

          {projectError && (
            <div role="alert" className="mb-4 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-400">
              {projectError}
            </div>
          )}

          {projects.length === 0 ? (
            <p className="text-sm text-slate-400">
              No projects found. Create your first project!
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {projects.map((project) => (
                <div
                  key={project.id}
                  className="rounded-lg border border-slate-800 bg-slate-950 p-4"
                >
                  <div className="flex items-start justify-between gap-2">
                    <h4 className="font-semibold text-white">{project.name}</h4>
                    {project.role && (
                      <span className="rounded-full border border-slate-700 bg-slate-800 px-2 py-1 text-[10px] font-semibold text-slate-300">
                        {project.role.replace(/_/g, ' ')}
                      </span>
                    )}
                  </div>
                  <p className="mt-2 text-sm text-slate-400">
                    Client: {project.client_name}
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setActivityProjectId(project.id)}
                      disabled={deletingProjectIds.has(project.id)}
                      className="flex items-center gap-2 rounded-lg border border-purple-500/20 bg-purple-500/10 px-3 py-2 text-xs font-medium text-purple-300 hover:bg-purple-500/20 disabled:opacity-50"
                    >
                      <Activity className="h-4 w-4" />
                      Activity
                    </button>
                  {project.role === 'ADMIN' && (
                    <button
                      type="button"
                      onClick={() => deleteProject(project)}
                      disabled={deletingProjectIds.has(project.id)}
                      aria-label={`Delete project ${project.name}`}
                      className="flex items-center gap-2 rounded-lg border border-red-900 bg-red-950/40 px-3 py-2 text-xs font-semibold text-red-400 hover:bg-red-950 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Trash2 className="h-4 w-4" />
                      {deletingProjectIds.has(project.id) ? 'Deleting...' : 'Delete Project'}
                    </button>
                  )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-2">
          <form
  onSubmit={addTask}
  className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900 p-4 lg:flex-row"
>
  {/* Task title */}
  <input
    type="text"
    aria-label="Task title"
    placeholder="Add new task title..."
    value={newTaskTitle}
    disabled={isAddingTask}
    onChange={(event) => setNewTaskTitle(event.target.value)}
    className="min-w-0 flex-1 rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50"
  />

  {/* Project selection */}
  <select
    aria-label="Select project"
    value={hasSelectedProject ? selectedProjectId : ''}
    disabled={isAddingTask || writableProjects.length === 0}
    onChange={(event) => setSelectedProjectId(event.target.value)}
    className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50 lg:max-w-56"
  >
    <option value="" disabled>
      Select Project
    </option>

    {writableProjects.map((project) => (
      <option key={project.id} value={project.id}>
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
      setNewTaskPriority(event.target.value as TaskPriority)
    }
    className="rounded-lg border border-slate-800 bg-slate-950 px-4 py-2 text-sm text-slate-100 focus:border-purple-500 focus:outline-none disabled:opacity-50"
  >
    <option value="LOW">Low Priority</option>
    <option value="MEDIUM">Medium Priority</option>
    <option value="HIGH">High Priority</option>
  </select>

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

    {isAddingTask ? 'Adding...' : 'Add Task'}
  </button>
</form>
          {taskError && (
            <p className="text-sm text-red-400" role="alert">
              {taskError}
            </p>
          )}
        </div>

        <KanbanBoard
          tasks={tasks}
          projects={projects}
          setTasks={setTasks}
          onDeleteTask={deleteTask}
          onActivityChange={refreshActivity}
        />

        <div className="space-y-2">
          {projects.map((project) => (
            <TaskList
              key={project.id}
              projectId={project.id}
              projectName={project.name}
              onTasksLoaded={handleTasksLoaded}
            />
          ))}
        </div>
      </main>

      {activityProject && (
        <ActivityFeedDrawer
          key={activityProject.id}
          projectId={activityProject.id}
          projectName={activityProject.name}
          refreshKey={activityRefreshKey}
          onClose={closeActivity}
        />
      )}

      {isModalOpen && (
        <CreateProjectModal
          onClose={() => setIsModalOpen(false)}
          onProjectCreated={fetchProjects}
        />
      )}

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
            <div role="status" className="min-w-0">
              <p className="text-sm font-semibold text-white">Task Deleted</p>
              <p className="truncate text-xs text-slate-400">{toast.title}</p>
            </div>

            <button
              type="button"
              disabled={toast.isRestoring}
              onClick={() => undoDelete(toast)}
              aria-label={`Undo deletion of ${toast.title}`}
              className="shrink-0 rounded-md px-3 py-2 text-sm font-semibold text-purple-300 hover:bg-purple-950 focus-visible:outline focus-visible:outline-purple-400 disabled:opacity-50"
            >
              {toast.isRestoring ? 'Restoring...' : 'Undo'}
            </button>
          </div>
        ))}
      </div>

      <footer className="border-t border-slate-800 bg-slate-900 px-6 py-3 flex justify-end">
        <span
          className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold ${
            apiStatus === true
              ? 'border-green-800 bg-green-950 text-green-400'
              : apiStatus === false
                ? 'border-red-800 bg-red-950 text-red-400'
                : 'border-slate-700 bg-slate-800 text-slate-300'
          }`}
        >
          <span aria-hidden="true">●</span>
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