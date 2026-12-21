import {
  isTaskPriority,
  isDueDateFilter,
  type Task,
  type TaskFilters,
} from '@/types/task';

const FILTER_KEYS = [
  'priority',
  'assignee',
  'labels',
  'due_date',
] as const;

// Read filter state from URL query parameters.
export function readTaskFilters(
  params: Pick<URLSearchParams, 'get' | 'getAll'>
): TaskFilters {
  const priority = params.get('priority');
  const dueDate = params.get('due_date');

  return {
    priority: isTaskPriority(priority)
      ? priority
      : '',

    assignee: params.get('assignee')?.trim() || '',

    labels: Array.from(
      new Set(
        params
          .getAll('labels')
          .map((label) => label.trim().toLowerCase())
          .filter(Boolean)
      )
    ).sort(),

    due_date: isDueDateFilter(dueDate)
      ? dueDate
      : '',
  };
}

// Convert filter state into URL query parameters.
export function writeTaskFilters(
  filters: TaskFilters,
  existingParams?: URLSearchParams
): URLSearchParams {
  const params = new URLSearchParams(existingParams);

  // Preserve unrelated URL parameters.
  FILTER_KEYS.forEach((key) => params.delete(key));

  if (filters.priority) {
    params.set('priority', filters.priority);
  }

  if (filters.assignee) {
    params.set('assignee', filters.assignee);
  }

  const labels = Array.from(
    new Set(
      filters.labels
        .map((label) => label.trim().toLowerCase())
        .filter(Boolean)
    )
  ).sort();

  labels.forEach((label) => {
    params.append('labels', label);
  });

  if (filters.due_date) {
    params.set('due_date', filters.due_date);
  }

  return params;
}

// Determine whether any filters are active.
export function hasTaskFilters(
  filters: TaskFilters
): boolean {
  return Boolean(
    filters.priority ||
    filters.assignee ||
    filters.labels.length ||
    filters.due_date
  );
}

// Keep locally updated tasks consistent with active filters.
export function matchesTaskFilters(
  task: Task,
  filters: TaskFilters,
  currentUserId: string,
  today = new Date().toISOString().slice(0, 10)
): boolean {
  // Priority filter.
  if (
    filters.priority &&
    task.priority !== filters.priority
  ) {
    return false;
  }

  // Assignee filter.
  if (filters.assignee === 'me') {
    if (
      !currentUserId ||
      task.assignee_id !== currentUserId
    ) {
      return false;
    }
  } else if (filters.assignee === 'unassigned') {
    if (task.assignee_id !== null) {
      return false;
    }
  } else if (
    filters.assignee &&
    task.assignee_id !== filters.assignee
  ) {
    return false;
  }

  // Multiple labels use OR matching.
  if (
    filters.labels.length > 0 &&
    !filters.labels.some((label) =>
      task.labels.includes(label)
    )
  ) {
    return false;
  }

  // Due date filter.
  if (filters.due_date) {
    if (!task.due_date) {
      return false;
    }

    if (
      filters.due_date === 'overdue' &&
      (
        task.due_date >= today ||
        task.status === 'DONE'
      )
    ) {
      return false;
    }

    if (
      filters.due_date === 'today' &&
      task.due_date !== today
    ) {
      return false;
    }

    if (
      filters.due_date === 'upcoming' &&
      task.due_date <= today
    ) {
      return false;
    }
  }

  return true;
}