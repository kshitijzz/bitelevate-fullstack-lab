'use client';
import { apiFetch } from '@/lib/api';
import { useState, useEffect, useRef } from 'react';
import type { FormEvent } from 'react';

import { X, Plus, ListChecks } from 'lucide-react';

import type { Task, Subtask } from '@/types/task';

interface TaskModalProps {
  task: Task;
  onClose: () => void;
  onSubtaskUpdated: (subtask: Subtask) => void;
}

export default function TaskModal({
  task,
  onClose,
  onSubtaskUpdated,
}: TaskModalProps) {
  const [newTitle, setNewTitle] = useState('');

  const [isSaving, setIsSaving] = useState(false);

  const [error, setError] = useState<string | null>(null);

  const savingRef = useRef(false);

  const total = task.subtasks.length;

  const completed = task.subtasks.filter(
    (subtask) => subtask.is_completed
  ).length;

  const progress =
    total > 0
      ? Math.round((completed / total) * 100)
      : 0;

  // Close modal using the Escape key.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (
        event.key === 'Escape' &&
        !savingRef.current
      ) {
        onClose();
      }
    }

    window.addEventListener('keydown', handleKeyDown);

    return () => {
      window.removeEventListener(
        'keydown',
        handleKeyDown
      );
    };
  }, [onClose]);

  // Create a new subtask.
  async function addSubtask(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();

    const title = newTitle.trim();

    if (!title || savingRef.current) return;

    savingRef.current = true;
    setIsSaving(true);
    setError(null);

    try {
      const response = await apiFetch(
        `http://localhost:8000/api/v1/tasks/${task.id}/subtasks`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            title,
          }),
        }
      );

      if (!response.ok) {
        throw new Error('Failed to create subtask');
      }

      const newSubtask: Subtask =
        await response.json();

      onSubtaskUpdated(newSubtask);

      setNewTitle('');

    } catch (err) {
      console.error('Subtask creation error:', err);

      setError(
        'Could not create subtask. Please try again.'
      );
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  }

  // Complete or uncomplete a subtask.
  async function toggleSubtask(subtask: Subtask) {
    if (savingRef.current) return;

    savingRef.current = true;
    setIsSaving(true);
    setError(null);

    try {
      const response = await apiFetch(
        `http://localhost:8000/api/v1/subtasks/${subtask.id}`,
        {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            is_completed: !subtask.is_completed,
          }),
        }
      );

      if (!response.ok) {
        throw new Error('Failed to update subtask');
      }

      const updatedSubtask: Subtask =
        await response.json();

      onSubtaskUpdated(updatedSubtask);

    } catch (err) {
      console.error('Subtask update error:', err);

      setError(
        'Could not update subtask. Please try again.'
      );
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      onClick={() => {
        if (!savingRef.current) {
          onClose();
        }
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="task-modal-title"
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-lg max-h-[85vh] overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl"
      >

        {/* Modal header */}
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2
              id="task-modal-title"
              className="text-xl font-semibold text-white"
            >
              {task.title}
            </h2>

            <div className="mt-2 flex items-center gap-3 text-xs text-slate-400">
              <span>
                {task.status.replace(/_/g, ' ')}
              </span>

              <span>•</span>

              <span>
                {task.priority} PRIORITY
              </span>
            </div>
          </div>

          <button
            type="button"
            aria-label="Close task modal"
            onClick={onClose}
            disabled={isSaving}
            className="text-slate-400 hover:text-white disabled:opacity-50"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Task description */}
        {task.description && (
          <p className="mt-4 text-sm text-slate-400">
            {task.description}
          </p>
        )}

        <div className="my-5 border-t border-slate-800" />

        {/* Checklist heading */}
        <div className="flex items-center gap-2 text-white">
          <ListChecks className="w-5 h-5 text-purple-400" />

          <h3 className="font-semibold">
            Checklist
          </h3>
        </div>

        {/* Checklist progress */}
        <div className="mt-4 space-y-2">
          <div className="flex justify-between text-xs text-slate-400">
            <span>
              {completed} of {total} completed
            </span>

            <span>{progress}%</span>
          </div>

          <div
            role="progressbar"
            aria-label="Checklist completion"
            aria-valuenow={progress}
            aria-valuemin={0}
            aria-valuemax={100}
            className="h-2 w-full rounded-full bg-slate-800 overflow-hidden"
          >
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                progress === 100
                  ? 'bg-emerald-500'
                  : 'bg-purple-500'
              }`}
              style={{
                width: `${progress}%`,
              }}
            />
          </div>
        </div>

        {/* Subtask list */}
        <div className="mt-5 space-y-2">

          {task.subtasks.length === 0 && (
            <p className="py-4 text-center text-sm text-slate-500">
              No subtasks yet. Add your first checklist item.
            </p>
          )}

          {task.subtasks.map((subtask) => (
            <label
              key={subtask.id}
              className="flex items-center gap-3 rounded-lg border border-slate-800 bg-slate-950 p-3 cursor-pointer hover:border-slate-700"
            >
              <input
                type="checkbox"
                checked={subtask.is_completed}
                disabled={isSaving}
                onChange={() =>
                  toggleSubtask(subtask)
                }
                className="h-4 w-4 shrink-0 accent-purple-600 disabled:opacity-50"
              />

              <span
                className={`text-sm break-all ${
                  subtask.is_completed
                    ? 'line-through text-slate-500'
                    : 'text-slate-200'
                }`}
              >
                {subtask.title}
              </span>
            </label>
          ))}

        </div>

        {/* Add subtask form */}
        <form
          onSubmit={addSubtask}
          className="mt-5 flex gap-2"
        >
          <input
            type="text"
            value={newTitle}
            onChange={(event) =>
              setNewTitle(event.target.value)
            }
            placeholder="Add a subtask..."
            maxLength={255}
            disabled={isSaving}
            aria-label="New subtask title"
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:outline-none focus:border-purple-500 disabled:opacity-50"
          />

          <button
            type="submit"
            disabled={
              isSaving || !newTitle.trim()
            }
            className="flex items-center gap-1 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-500 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Plus className="w-4 h-4" />

            Add
          </button>
        </form>

        {isSaving && (
          <p className="mt-3 text-xs text-slate-400">
            Saving checklist...
          </p>
        )}

        {error && (
          <p
            role="alert"
            className="mt-3 text-sm text-red-400"
          >
            {error}
          </p>
        )}

        {/* Modal footer */}
        <div className="mt-6 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            disabled={isSaving}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Close
          </button>
        </div>

      </div>
    </div>
  );
}