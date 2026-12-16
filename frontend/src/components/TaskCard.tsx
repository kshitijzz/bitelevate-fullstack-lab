'use client';


import { ListChecks } from 'lucide-react';

import type { Subtask } from '@/types/task';

interface TaskCardProps {
  title: string;
  project: string;
  priority: string;
  status: string;
  subtasks: Subtask[];
  onClick: () => void;
  canEdit?: boolean;
  isUpdatingPriority?: boolean;
  onPriorityChange?: (
  priority: 'LOW' | 'MEDIUM' | 'HIGH') => void;
}

export default function TaskCard({
  title,
  project,
  priority,
  status,
  subtasks,
  onClick,
  canEdit = false,
  isUpdatingPriority = false,
  onPriorityChange,
}: TaskCardProps) {
  const priorityStyles: Record<string, string> = {
    HIGH: 'bg-red-500/20 text-red-400 border-red-500/30',
    MEDIUM: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
    LOW: 'bg-slate-500/20 text-slate-400 border-slate-500/30',
  };

  const statusStyles: Record<string, string> = {
    TODO: '',
    IN_PROGRESS: 'border-l-4 border-l-emerald-500',
    DONE: 'opacity-80',
  };

  const total = subtasks.length;
  const completed = subtasks.filter((subtask) => subtask.is_completed).length;
  const progress = total > 0 ? Math.round((completed / total) * 100) : 0;

  return (
    <div
      className={`bg-slate-950 border border-slate-800 p-3 rounded-lg text-sm text-slate-200 hover:border-purple-500/50 transition-colors ${
        statusStyles[status] ?? ''
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <p
          className={`font-medium ${
            status === 'DONE' ? 'line-through text-slate-400' : ''
          }`}
        >
          {title}
        </p>

        {canEdit && onPriorityChange ? (
  <select
    aria-label={`Change priority for ${title}`}
    value={priority}
    disabled={isUpdatingPriority}
    onMouseDown={(event) => event.stopPropagation()}
    onDragStart={(event) => {
      event.preventDefault();
      event.stopPropagation();
    }}
    onChange={(event) =>
      onPriorityChange(
        event.target.value as 'LOW' | 'MEDIUM' | 'HIGH'
      )
    }
    className={`shrink-0 cursor-pointer rounded-md border px-2 py-1 text-xs focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${
      priorityStyles[priority] ?? priorityStyles.MEDIUM
    }`}
  >
    <option className="bg-slate-900 text-slate-300" value="LOW">
      LOW
    </option>

    <option className="bg-slate-900 text-amber-400" value="MEDIUM">
      MEDIUM
    </option>

    <option className="bg-slate-900 text-red-400" value="HIGH">
      HIGH
    </option>
  </select>
) : (
  <span
    className={`shrink-0 rounded-md border px-2 py-1 text-xs ${
      priorityStyles[priority] ?? priorityStyles.MEDIUM
    }`}
  >
    {priority}
  </span>
)}
      </div>

      <span className="text-xs text-slate-500 mt-2 block">{project}</span>

      {total > 0 && (
        <div className="mt-4 space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span className="flex items-center gap-1">
              <ListChecks className="w-4 h-4" />
              {completed}/{total} completed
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
                progress === 100 ? 'bg-emerald-500' : 'bg-purple-500'
              }`}
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      )}

      <button
        type="button"
        onClick={onClick}
        className="mt-3 flex items-center gap-2 text-xs font-medium text-purple-400 hover:text-purple-300"
      >
        <ListChecks className="w-4 h-4" />
        {total === 0 ? 'Add checklist' : 'View checklist'}
      </button>
    </div>
  );
}