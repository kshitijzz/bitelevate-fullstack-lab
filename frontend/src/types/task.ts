
export type TaskStatus =
  | 'TODO'
  | 'IN_PROGRESS'
  | 'DONE';

export type TaskPriority =
  | 'HIGH'
  | 'MEDIUM'
  | 'LOW';

export interface Subtask {
  id: string;
  title: string;
  is_completed: boolean;
  task_id: string;
}

export interface Task {
  id: string;
  title: string;
  description?: string | null;
  status: TaskStatus;
  project_id: string;
  priority: TaskPriority;
  created_at?: string;
  updated_at?: string;
  subtasks: Subtask[];
}

export interface TaskPaginationResponse {
  items: Task[];
  next_cursor: string | null;
  has_more: boolean;
}

// Real-time task movement event.
export interface TaskMovedEvent {
  type: 'TASK_MOVED';
  project_id: string;
  task_id: string;
  old_status: TaskStatus;
  new_status: TaskStatus;
  updated_at: string;
  actor_id: string;
}

// Validate incoming task status values.
export function isTaskStatus(
  value: unknown
): value is TaskStatus {
  return (
    value === 'TODO' ||
    value === 'IN_PROGRESS' ||
    value === 'DONE'
  );
}

// Runtime validation for incoming WebSocket events.
export function isTaskMovedEvent(
  value: unknown
): value is TaskMovedEvent {
  if (
    typeof value !== 'object' ||
    value === null
  ) {
    return false;
  }

  const event = value as Record<string, unknown>;

  return (
    event.type === 'TASK_MOVED' &&
    typeof event.project_id === 'string' &&
    event.project_id.length > 0 &&
    typeof event.task_id === 'string' &&
    event.task_id.length > 0 &&
    isTaskStatus(event.old_status) &&
    isTaskStatus(event.new_status) &&
    event.old_status !== event.new_status &&
    typeof event.updated_at === 'string' &&
    Number.isFinite(Date.parse(event.updated_at)) &&
    typeof event.actor_id === 'string' &&
    event.actor_id.length > 0
  );
}
