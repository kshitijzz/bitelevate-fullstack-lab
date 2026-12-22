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

export interface HighlightPart {
  text: string;
  matched: boolean;
}

export interface TaskSearchHighlight {
  title: HighlightPart[];
  description: HighlightPart[] | null;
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
  version: number;
  subtasks: Subtask[];
  search_highlight?: TaskSearchHighlight | null;

  // Task filtering metadata
  assignee_id: string | null;
  labels: string[];
  due_date: string | null;
}

export interface TaskPaginationResponse {
  items: Task[];
  next_cursor: string | null;
  has_more: boolean;
}

// ==========================================
// MULTI-CRITERIA TASK FILTERING
// ==========================================

export type DueDateFilter =
  | 'overdue'
  | 'today'
  | 'upcoming';

export interface TaskFilters {
  priority: TaskPriority | '';
  assignee: string;
  labels: string[];
  due_date: DueDateFilter | '';
}

export interface FilterAssignee {
  id: string;
  name: string;
}

export interface TaskFilterOptions {
  current_user_id: string;
  assignees: FilterAssignee[];
  labels: string[];
}

export const EMPTY_TASK_FILTERS: TaskFilters = {
  priority: '',
  assignee: '',
  labels: [],
  due_date: '',
};

// ==========================================
// REAL-TIME TASK MOVEMENT
// ==========================================

export interface TaskMovedEvent {
  type: 'TASK_MOVED';
  project_id: string;
  task_id: string;
  old_status: TaskStatus;
  new_status: TaskStatus;
  updated_at: string;
  actor_id: string;
}

// ==========================================
// CONCURRENT EDITING TYPES
// ==========================================

// Authenticated user associated with an editing lock.
export interface TaskEditingUser {
  id: string;
  name: string;
}

// Individual editing lock.
export interface TaskEditingLock {
  task_id: string;
  user: TaskEditingUser;
}

// Client-to-server: user starts editing.
export interface UserEditingTaskEvent {
  type: 'USER_EDITING_TASK';
  task_id: string;
}

// Client-to-server: user stops editing.
export interface UserStoppedEditingTaskEvent {
  type: 'USER_STOPPED_EDITING_TASK';
  task_id: string;
}

// Supported outgoing editing events.
export type TaskEditingClientEvent =
  | UserEditingTaskEvent
  | UserStoppedEditingTaskEvent;

// Server-to-client: editing lock acquired.
export interface TaskEditLockedEvent {
  type: 'TASK_EDIT_LOCKED';
  project_id: string;
  task_id: string;
  user: TaskEditingUser;
}

// Server-to-client: editing lock released.
export interface TaskEditUnlockedEvent {
  type: 'TASK_EDIT_UNLOCKED';
  project_id: string;
  task_id: string;
  user: TaskEditingUser;
}

// Server-to-client: authoritative editing lock snapshot.
export interface TaskEditLocksSyncEvent {
  type: 'TASK_EDIT_LOCKS_SYNC';
  project_id: string;
  locks: TaskEditingLock[];
}

// Server-to-client: editing request rejected.
export interface TaskEditErrorEvent {
  type: 'TASK_EDIT_ERROR';
  project_id: string;
  code: string;
  message: string;
}

// Supported incoming editing events.
export type TaskEditingServerEvent =
  | TaskEditLockedEvent
  | TaskEditUnlockedEvent
  | TaskEditLocksSyncEvent
  | TaskEditErrorEvent;

// Editing locks grouped by project.
export type TaskEditingLocksByProject = Record<
  string,
  TaskEditingLock[]
>;

// ==========================================
// OPTIMISTIC LOCKING TYPES
// ==========================================

// Request payload for saving a task description.
export interface TaskDescriptionUpdate {
  description: string;
  version: number;
}

// HTTP 409 conflict details returned by FastAPI.
export interface TaskVersionConflictDetail {
  code: 'TASK_VERSION_CONFLICT';
  message: string;
  current_task: Task;
}

export interface TaskVersionConflictResponse {
  detail: TaskVersionConflictDetail;
}

// Conflict state used by the resolution dialog.
export interface TaskEditConflict {
  baseVersion: number;
  originalDescription: string;
  localDescription: string;
  serverTask: Task;
}

// ==========================================
// RUNTIME VALIDATION HELPERS
// ==========================================

function isRecord(
  value: unknown
): value is Record<string, unknown> {
  return (
    typeof value === 'object' &&
    value !== null &&
    !Array.isArray(value)
  );
}

function isNonEmptyString(
  value: unknown
): value is string {
  return (
    typeof value === 'string' &&
    value.trim().length > 0
  );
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

// Validate task priority.
export function isTaskPriority(
  value: unknown
): value is TaskPriority {
  return (
    value === 'HIGH' ||
    value === 'MEDIUM' ||
    value === 'LOW'
  );
}

// Validate due date filter.
export function isDueDateFilter(
  value: unknown
): value is DueDateFilter {
  return (
    value === 'overdue' ||
    value === 'today' ||
    value === 'upcoming'
  );
}

// Validate optimistic locking version numbers.
export function isTaskVersion(
  value: unknown
): value is number {
  return (
    typeof value === 'number' &&
    Number.isSafeInteger(value) &&
    value >= 1
  );
}

// Validate optional timestamps.
function isOptionalTimestamp(
  value: unknown
): boolean {
  return (
    value === undefined ||
    (
      typeof value === 'string' &&
      Number.isFinite(Date.parse(value))
    )
  );
}

// Validate nullable calendar dates (YYYY-MM-DD).
function isNullableDate(
  value: unknown
): boolean {
  if (value === null) {
    return true;
  }

  if (
    typeof value !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}$/.test(value)
  ) {
    return false;
  }

  const timestamp = Date.parse(
    `${value}T00:00:00Z`
  );

  return (
    Number.isFinite(timestamp) &&
    new Date(timestamp)
      .toISOString()
      .slice(0, 10) === value
  );
}

// Validate subtask responses.
export function isSubtask(
  value: unknown
): value is Subtask {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.id) &&
    typeof value.title === 'string' &&
    typeof value.is_completed === 'boolean' &&
    isNonEmptyString(value.task_id)
  );
}

// Validate complete task responses.
export function isTask(
  value: unknown
): value is Task {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.id) &&
    typeof value.title === 'string' &&
    (
      value.description === undefined ||
      value.description === null ||
      typeof value.description === 'string'
    ) &&
    isTaskStatus(value.status) &&
    isNonEmptyString(value.project_id) &&
    isTaskPriority(value.priority) &&
    isTaskVersion(value.version) &&
    isOptionalTimestamp(value.created_at) &&
    isOptionalTimestamp(value.updated_at) &&
    Array.isArray(value.subtasks) &&
    value.subtasks.every(isSubtask) &&

    // Validate task filtering metadata.
    (
      value.assignee_id === null ||
      isNonEmptyString(value.assignee_id)
    ) &&
    Array.isArray(value.labels) &&
    value.labels.every(
      (label: unknown) =>
        isNonEmptyString(label)
    ) &&
    isNullableDate(value.due_date)
  );
}

// ==========================================
// FILTER OPTIONS RESPONSE VALIDATION
// ==========================================

export function isFilterAssignee(
  value: unknown
): value is FilterAssignee {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.id) &&
    isNonEmptyString(value.name)
  );
}

export function isTaskFilterOptions(
  value: unknown
): value is TaskFilterOptions {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.current_user_id) &&
    Array.isArray(value.assignees) &&
    value.assignees.every(isFilterAssignee) &&
    Array.isArray(value.labels) &&
    value.labels.every(isNonEmptyString)
  );
}

// ==========================================
// TASK MOVEMENT EVENT VALIDATION
// ==========================================

export function isTaskMovedEvent(
  value: unknown
): value is TaskMovedEvent {
  if (!isRecord(value)) {
    return false;
  }

  return (
    value.type === 'TASK_MOVED' &&
    typeof value.project_id === 'string' &&
    value.project_id.length > 0 &&
    typeof value.task_id === 'string' &&
    value.task_id.length > 0 &&
    isTaskStatus(value.old_status) &&
    isTaskStatus(value.new_status) &&
    value.old_status !== value.new_status &&
    typeof value.updated_at === 'string' &&
    Number.isFinite(Date.parse(value.updated_at)) &&
    typeof value.actor_id === 'string' &&
    value.actor_id.length > 0
  );
}

// ==========================================
// EDITING EVENT VALIDATION
// ==========================================

export function isTaskEditingUser(
  value: unknown
): value is TaskEditingUser {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.id) &&
    isNonEmptyString(value.name)
  );
}

export function isTaskEditingLock(
  value: unknown
): value is TaskEditingLock {
  if (!isRecord(value)) {
    return false;
  }

  return (
    isNonEmptyString(value.task_id) &&
    isTaskEditingUser(value.user)
  );
}

export function isTaskEditLockedEvent(
  value: unknown
): value is TaskEditLockedEvent {
  if (!isRecord(value)) {
    return false;
  }

  return (
    value.type === 'TASK_EDIT_LOCKED' &&
    isNonEmptyString(value.project_id) &&
    isNonEmptyString(value.task_id) &&
    isTaskEditingUser(value.user)
  );
}

export function isTaskEditUnlockedEvent(
  value: unknown
): value is TaskEditUnlockedEvent {
  if (!isRecord(value)) {
    return false;
  }

  return (
    value.type === 'TASK_EDIT_UNLOCKED' &&
    isNonEmptyString(value.project_id) &&
    isNonEmptyString(value.task_id) &&
    isTaskEditingUser(value.user)
  );
}

export function isTaskEditLocksSyncEvent(
  value: unknown
): value is TaskEditLocksSyncEvent {
  if (!isRecord(value)) {
    return false;
  }

  return (
    value.type === 'TASK_EDIT_LOCKS_SYNC' &&
    isNonEmptyString(value.project_id) &&
    Array.isArray(value.locks) &&
    value.locks.every(isTaskEditingLock)
  );
}

export function isTaskEditErrorEvent(
  value: unknown
): value is TaskEditErrorEvent {
  if (!isRecord(value)) {
    return false;
  }

  return (
    value.type === 'TASK_EDIT_ERROR' &&
    isNonEmptyString(value.project_id) &&
    isNonEmptyString(value.code) &&
    typeof value.message === 'string'
  );
}

// Validate any supported incoming editing event.
export function isTaskEditingServerEvent(
  value: unknown
): value is TaskEditingServerEvent {
  return (
    isTaskEditLockedEvent(value) ||
    isTaskEditUnlockedEvent(value) ||
    isTaskEditLocksSyncEvent(value) ||
    isTaskEditErrorEvent(value)
  );
}

// ==========================================
// CONFLICT RESPONSE VALIDATION
// ==========================================

export function isTaskVersionConflictResponse(
  value: unknown
): value is TaskVersionConflictResponse {
  if (
    !isRecord(value) ||
    !isRecord(value.detail)
  ) {
    return false;
  }

  return (
    value.detail.code === 'TASK_VERSION_CONFLICT' &&
    typeof value.detail.message === 'string' &&
    isTask(value.detail.current_task)
  );
}