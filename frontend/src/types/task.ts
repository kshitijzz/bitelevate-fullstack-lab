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