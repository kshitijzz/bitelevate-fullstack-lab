'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { Kanban, Plus } from 'lucide-react';

import CreateProjectModal from '@/components/CreateProjectModal';
import KanbanBoard from '@/components/KanbanBoard';
import TaskList from '@/components/TaskList';

import type { Task } from '@/types/task';

interface Project {
  id: string;
  name: string;
  client_name: string;
  description: string | null;
  workspace_id: string;
  created_at: string;
}

export default function FullstackDashboard() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [apiStatus, setApiStatus] = useState<boolean | null>(null);

  const [projects, setProjects] = useState<Project[]>([]);
  const [isModalOpen, setIsModalOpen] = useState(false);

  // Task creation loading and error states.
  const [isAddingTask, setIsAddingTask] = useState(false);
  const [taskError, setTaskError] = useState<string | null>(null);

  // Fetch projects from the backend.
  const fetchProjects = useCallback(async () => {
    try {
      const response = await fetch(
        'http://localhost:8000/api/v1/projects'
      );

      if (!response.ok) {
        throw new Error('Failed to fetch projects');
      }

      const data: Project[] = await response.json();
      setProjects(data);
    } catch (error) {
      console.error('Error fetching projects:', error);
    }
  }, []);

  // Load projects when dashboard opens.
  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  // Add paginated tasks without duplicates.
  const handleTasksLoaded = useCallback((newTasks: Task[]) => {
    setTasks((previousTasks) => {
      const existingIds = new Set(
        previousTasks.map((task) => task.id)
      );

      const uniqueNewTasks = newTasks.filter(
        (task) => !existingIds.has(task.id)
      );

      return [...previousTasks, ...uniqueNewTasks];
    });
  }, []);

  // Check backend API status.
  useEffect(() => {
    const checkAPI = async () => {
      try {
        const response = await fetch(
          'http://localhost:8000/health'
        );

        setApiStatus(response.ok);
      } catch {
        setApiStatus(false);
      }
    };

    checkAPI();
  }, []);

  // Create and persist a task in the database.
  async function addTask(
    e: React.FormEvent<HTMLFormElement>
  ) {
    e.preventDefault();

    const title = newTaskTitle.trim();

    if (!title || isAddingTask) return;

    if (projects.length === 0) {
      alert('Create a project before adding a task.');
      return;
    }

    setIsAddingTask(true);
    setTaskError(null);

    try {
      const response = await fetch(
        'http://localhost:8000/api/v1/tasks',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            title: title,
            status: 'TODO',
            project_id: projects[0].id,
            priority: 'MEDIUM',
          }),
        }
      );

      if (!response.ok) {
        throw new Error('Failed to create task');
      }

      const newTask: Task = await response.json();

      // Prevent duplicate tasks.
      setTasks((previousTasks) => {
        if (
          previousTasks.some(
            (task) => task.id === newTask.id
          )
        ) {
          return previousTasks;
        }

        return [...previousTasks, newTask];
      });

      setNewTaskTitle('');

    } catch (error) {
      console.error('Error creating task:', error);

      setTaskError(
        'Could not create task. Please try again.'
      );
    } finally {
      setIsAddingTask(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col">

      {/* Header */}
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

        {/* Dashboard heading */}
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-2xl font-bold text-slate-100">
              Project Tasks & Kanban Board
            </h2>

            <p className="text-sm text-slate-400">
              Fullstack integration connecting Next.js frontend to FastAPI backend.
            </p>
          </div>

          <button
            onClick={() => setIsModalOpen(true)}
            className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-semibold text-white hover:bg-purple-500"
          >
            <Plus className="w-4 h-4" />
            Create Project
          </button>
        </div>

        {/* Projects section */}
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <h3 className="mb-4 text-lg font-semibold text-white">
            Your Projects ({projects.length})
          </h3>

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
                  <h4 className="font-semibold text-white">
                    {project.name}
                  </h4>

                  <p className="mt-2 text-sm text-slate-400">
                    Client: {project.client_name}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Add Task form */}
        <div className="space-y-2">
          <form
            onSubmit={addTask}
            className="flex gap-3 bg-slate-900 border border-slate-800 p-4 rounded-xl"
          >
            <input
              type="text"
              placeholder="Add new task title..."
              value={newTaskTitle}
              disabled={isAddingTask}
              onChange={(e) =>
                setNewTaskTitle(e.target.value)
              }
              className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-4 py-2 text-sm text-slate-100 focus:outline-none focus:border-purple-500 disabled:opacity-50"
            />

            <button
              type="submit"
              disabled={
                isAddingTask || !newTaskTitle.trim()
              }
              className="bg-purple-600 hover:bg-purple-500 text-white font-semibold px-4 py-2 rounded-lg text-sm flex items-center gap-2 transition disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Plus className="w-4 h-4" />

              {isAddingTask ? 'Adding...' : 'Add Task'}
            </button>
          </form>

          {taskError && (
            <p className="text-sm text-red-400" role="alert">
              {taskError}
            </p>
          )}
        </div>

        {/* Kanban Board */}
        <KanbanBoard
          tasks={tasks}
          projects={projects}
          setTasks={setTasks}
        />

        {/* Cursor pagination and infinite scrolling */}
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

      {/* Create Project Modal */}
      {isModalOpen && (
        <CreateProjectModal
          onClose={() => setIsModalOpen(false)}
          onProjectCreated={fetchProjects}
        />
      )}

      {/* API Status Footer */}
      <footer className="border-t border-slate-800 bg-slate-900 px-6 py-3 flex justify-end">
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '8px',
            padding: '6px 14px',
            borderRadius: '9999px',
            fontSize: '12px',
            fontWeight: 600,
            backgroundColor:
              apiStatus === true
                ? '#052e16'
                : apiStatus === false
                  ? '#450a0a'
                  : '#1e293b',
            color:
              apiStatus === true
                ? '#4ade80'
                : apiStatus === false
                  ? '#f87171'
                  : '#cbd5e1',
            border: `1px solid ${
              apiStatus === true
                ? '#166534'
                : apiStatus === false
                  ? '#991b1b'
                  : '#475569'
            }`,
          }}
        >
          <span>●</span>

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