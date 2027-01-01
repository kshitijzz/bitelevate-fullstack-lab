'use client';

import { apiFetch } from '@/lib/api';
import TaskAttachments from '@/components/TaskAttachments';
import { useState, useEffect, useRef } from 'react';
import type { FormEvent } from 'react';

import {
  X,
  Plus,
  ListChecks,
  AlertTriangle,
  Save,
} from 'lucide-react';

import type {
  Task,
  Subtask,
  TaskEditingLock,
  TaskEditConflict,
  FilterAssignee,
} from '@/types/task';

import {
  isTask,
  isTaskVersionConflictResponse,
  isTaskFilterOptions,
} from '@/types/task';

interface TaskModalProps {
  task: Task;
  canEdit: boolean;
  editingLocks: TaskEditingLock[];
  onClose: () => void;
  onSubtaskUpdated: (subtask: Subtask) => void;
  onTaskUpdated: (task: Task) => void;
}

export default function TaskModal({
  task,
  canEdit,
  editingLocks,
  onClose,
  onSubtaskUpdated,
  onTaskUpdated,
}: TaskModalProps) {
  const [newTitle, setNewTitle] = useState('');

  const [isSaving, setIsSaving] = useState(false);

  const [error, setError] =
    useState<string | null>(null);

  const savingRef = useRef(false);

  // Keep the original description and version together.
  const [baseSnapshot, setBaseSnapshot] = useState(() => ({
    description: task.description ?? '',
    version: task.version,
    assigneeId: task.assignee_id,
  }));

  const [description, setDescription] = useState(
    task.description ?? ''
  );

  const [isSavingDescription, setIsSavingDescription] =
    useState(false);

  const [descriptionError, setDescriptionError] =
    useState<string | null>(null);

  const [descriptionSuccess, setDescriptionSuccess] =
    useState<string | null>(null);

  const [conflict, setConflict] =
    useState<TaskEditConflict | null>(null);

  const [mergeDescription, setMergeDescription] =
    useState('');

  const [isMerging, setIsMerging] = useState(false);

  const [currentUserId, setCurrentUserId] =
    useState<string | null>(null);

  const [isLoadingSnapshot, setIsLoadingSnapshot] =
    useState(true);

  const [snapshotError, setSnapshotError] =
    useState<string | null>(null);

  const [snapshotRetry, setSnapshotRetry] =
    useState(0);

  const [members, setMembers] = useState<FilterAssignee[]>([]);
  const [membersLoading, setMembersLoading] = useState(true);
  const [membersError, setMembersError] = useState<string | null>(null);
  const [membersRetry, setMembersRetry] = useState(0);
  const [assigneeDraft, setAssigneeDraft] = useState<string | null>(null);
  const [isSavingAssignment, setIsSavingAssignment] = useState(false);
  const [assignmentError, setAssignmentError] = useState<string | null>(null);
  const [assignmentSuccess, setAssignmentSuccess] = useState<string | null>(null);

  const selectedAssignee = assigneeDraft ?? baseSnapshot.assigneeId ?? '';
  const isAssignmentDirty = selectedAssignee !== (baseSnapshot.assigneeId ?? '');

  const busy =
    isSaving || isSavingDescription || isSavingAssignment || isLoadingSnapshot;

  const isDirty =
    description !== baseSnapshot.description;

  const otherEditors = editingLocks.filter(
    (lock) =>
      currentUserId !== null &&
      lock.user.id !== currentUserId
  );

  const total = task.subtasks.length;

  const completed = task.subtasks.filter(
    (subtask) => subtask.is_completed
  ).length;

  const progress =
    total > 0
      ? Math.round((completed / total) * 100)
      : 0;

  // Fetch a fresh, consistent description/version snapshot
  // when the modal opens.
  useEffect(() => {
    const controller = new AbortController();
    let disposed = false;

    async function loadSnapshot() {
      setIsLoadingSnapshot(true);
      setSnapshotError(null);

      try {
        const response = await apiFetch(
          `/api/v1/tasks/${encodeURIComponent(
            task.id
          )}/editing-context`,
          {
            signal: controller.signal,
          }
        );

        if (!response.ok) {
          throw new Error('Could not load task');
        }

        const data = await response.json();

        if (
          !isTask(data.task) ||
          data.task.id !== task.id ||
          typeof data.current_user_id !== 'string'
        ) {
          throw new Error('Invalid task snapshot');
        }

        if (disposed) return;

        const freshDescription =
          data.task.description ?? '';

        setBaseSnapshot({
          description: freshDescription,
          version: data.task.version,
          assigneeId: data.task.assignee_id,
        });

        setDescription(freshDescription);
        setAssigneeDraft(null);
        setCurrentUserId(data.current_user_id);

      } catch (err) {
        if (disposed) return;

        console.error('Task snapshot error:', err);

        setSnapshotError(
          'Could not load the latest task version. Please retry.'
        );
      } finally {
        if (!disposed) {
          setIsLoadingSnapshot(false);
        }
      }
    }

    void loadSnapshot();

    return () => {
      disposed = true;
      controller.abort();
    };
  }, [task.id, snapshotRetry]);

  // Fetch only members of this task's project, not the global filter list.
  useEffect(() => {
    const controller = new AbortController();
    let disposed = false;
    setMembersLoading(true);
    setMembersError(null);

    async function loadMembers() {
      try {
        const query = new URLSearchParams({ project_id: task.project_id });
        const response = await apiFetch(
          `/api/v1/tasks/filter-options?${query}`,
          { signal: controller.signal }
        );
        if (!response.ok) throw new Error('Failed to load project members');
        const data: unknown = await response.json();
        if (!isTaskFilterOptions(data)) throw new Error('Invalid project members');
        if (!disposed) setMembers(data.assignees);
      } catch (error) {
        if (!disposed && !controller.signal.aborted) {
          setMembersError('Could not load project members.');
        }
      } finally {
        if (!disposed) setMembersLoading(false);
      }
    }

    void loadMembers();
    return () => {
      disposed = true;
      controller.abort();
    };
  }, [task.project_id, membersRetry]);

  function requestClose() {
    if (savingRef.current) return;

    if (
      (isDirty || isAssignmentDirty || conflict) &&
      !window.confirm(
        'Discard your unsaved task changes?'
      )
    ) {
      return;
    }

    onClose();
  }

  // Close modal using the Escape key.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      // Escape belongs to the topmost modal while an attachment is open.
      if (
        event.key !== 'Escape' ||
        event.defaultPrevented ||
        document.querySelector('dialog[data-attachment-lightbox][open]')
      ) {
        return;
      }

      if (savingRef.current) return;

      if (
        (isDirty || isAssignmentDirty || conflict) &&
        !window.confirm(
          'Discard your unsaved task changes?'
        )
      ) {
        return;
      }

      onClose();
    }

    window.addEventListener(
      'keydown',
      handleKeyDown
    );

    return () => {
      window.removeEventListener(
        'keydown',
        handleKeyDown
      );
    };
  }, [onClose, isDirty, isAssignmentDirty, conflict]);

  // Apply a successfully saved or accepted server version.
  function applyServerTask(serverTask: Task) {
    const serverDescription =
      serverTask.description ?? '';

    setBaseSnapshot({
      description: serverDescription,
      version: serverTask.version,
      assigneeId: serverTask.assignee_id,
    });

    setDescription(serverDescription);
    setConflict(null);
    setIsMerging(false);
    setMergeDescription('');
    setDescriptionError(null);

    onTaskUpdated(serverTask);
  }

  async function saveAssignment() {
    if (
      !canEdit || savingRef.current || busy || membersLoading ||
      membersError || snapshotError || conflict || isDirty || !isAssignmentDirty
    ) return;

    if (selectedAssignee && !members.some((member) => member.id === selectedAssignee)) {
      setAssignmentError('Choose a member of this project.');
      return;
    }

    savingRef.current = true;
    setIsSavingAssignment(true);
    setAssignmentError(null);
    setAssignmentSuccess(null);

    try {
      const response = await apiFetch(
        `/api/v1/tasks/${encodeURIComponent(task.id)}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            assignee_id: selectedAssignee || null,
            version: baseSnapshot.version,
          }),
        }
      );

      if (response.status === 409) {
        const data: unknown = await response.json();
        if (!isTaskVersionConflictResponse(data) ||
            data.detail.current_task.id !== task.id ||
            data.detail.current_task.project_id !== task.project_id) {
          throw new Error('Invalid conflict response');
        }
        // No unsaved description is allowed during assignment.
        // Rebase on the latest task and let the user choose again.
        applyServerTask(data.detail.current_task);
        setAssigneeDraft(null);
        setAssignmentError('This task changed. Review the latest assignment and try again.');
        return;
      }

      if (response.status === 403 || response.status === 404) {
        setAssignmentError('This task is unavailable or you no longer have permission to edit it.');
        return;
      }
      if (response.status === 400) {
        setAssignmentError('The selected user may no longer be a project member. Please choose again.');
        setMembersRetry((value) => value + 1);
        return;
      }
      if (!response.ok) throw new Error(`Assignment update failed: ${response.status}`);

      const data: unknown = await response.json();
      if (!isTask(data) || data.id !== task.id || data.project_id !== task.project_id) {
        throw new Error('Invalid updated task');
      }

      applyServerTask(data);
      setAssigneeDraft(null);
      setAssignmentSuccess(data.assignee_id ? 'Assignment saved.' : 'Task unassigned.');
    } catch (error) {
      console.error('Could not update task assignment:', error);
      setAssignmentError('Could not save assignment. Please try again.');
    } finally {
      savingRef.current = false;
      setIsSavingAssignment(false);
    }
  }

  // Save using the version associated with the draft.
  async function saveDescription(
    value: string,
    expectedVersion: number
  ) {
    if (
      !canEdit ||
      savingRef.current ||
      isLoadingSnapshot ||
      snapshotError
    ) {
      return;
    }

    savingRef.current = true;

    setIsSavingDescription(true);
    setDescriptionError(null);
    setDescriptionSuccess(null);

    try {
      const response = await apiFetch(
        `/api/v1/tasks/${encodeURIComponent(task.id)}`,
        {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            description: value,
            version: expectedVersion,
          }),
        }
      );

      // The server has a newer task version.
      if (response.status === 409) {
        const data = await response.json();

        if (
          !isTaskVersionConflictResponse(data) ||
          data.detail.current_task.id !== task.id
        ) {
          throw new Error(
            'Invalid conflict response'
          );
        }

        setDescription(value);

        setConflict({
          baseVersion: expectedVersion,
          originalDescription:
            conflict?.serverTask.description ??
            baseSnapshot.description,
          localDescription: value,
          serverTask: data.detail.current_task,
        });

        setMergeDescription(value);
        setIsMerging(false);

        return;
      }

      if (response.status === 403) {
        setDescriptionError(
          'You no longer have permission to edit this task.'
        );
        return;
      }

      if (response.status === 404) {
        setDescriptionError(
          'This task is no longer available.'
        );
        return;
      }

      if (!response.ok) {
        throw new Error(
          `Description update failed: ${response.status}`
        );
      }

      const updatedTask: unknown =
        await response.json();

      if (
        !isTask(updatedTask) ||
        updatedTask.id !== task.id
      ) {
        throw new Error(
          'Invalid updated task response'
        );
      }

      applyServerTask(updatedTask);

      setDescriptionSuccess(
        'Description saved successfully.'
      );

    } catch (err) {
      console.error(
        'Description update error:',
        err
      );

      setDescriptionError(
        'Could not save description. Your changes have been preserved.'
      );
    } finally {
      savingRef.current = false;
      setIsSavingDescription(false);
    }
  }

  function useServerVersion() {
    if (!conflict || savingRef.current) return;

    applyServerTask(conflict.serverTask);

    setDescriptionSuccess(
      'Latest server version loaded.'
    );
  }

  // Create a new subtask.
  async function addSubtask(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();

    const title = newTitle.trim();

    if (
      !canEdit ||
      !title ||
      savingRef.current
    ) {
      return;
    }

    savingRef.current = true;
    setIsSaving(true);
    setError(null);

    try {
      const response = await apiFetch(
        `/api/v1/tasks/${encodeURIComponent(task.id)}/subtasks`,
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
        throw new Error(
          'Failed to create subtask'
        );
      }

      const newSubtask: Subtask =
        await response.json();

      onSubtaskUpdated(newSubtask);
      setNewTitle('');

    } catch (err) {
      console.error(
        'Subtask creation error:',
        err
      );

      setError(
        'Could not create subtask. Please try again.'
      );
    } finally {
      savingRef.current = false;
      setIsSaving(false);
    }
  }

  // Complete or uncomplete a subtask.
  async function toggleSubtask(
    subtask: Subtask
  ) {
    if (!canEdit || savingRef.current) return;

    savingRef.current = true;
    setIsSaving(true);
    setError(null);

    try {
      const response = await apiFetch(
        `/api/v1/subtasks/${encodeURIComponent(subtask.id)}`,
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
        throw new Error(
          'Failed to update subtask'
        );
      }

      const updatedSubtask: Subtask =
        await response.json();

      onSubtaskUpdated(updatedSubtask);

    } catch (err) {
      console.error(
        'Subtask update error:',
        err
      );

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
      onClick={requestClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="task-modal-title"
        onClick={(event) => event.stopPropagation()}
        className={`w-full max-h-[85vh] overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-6 shadow-2xl ${
          conflict ? 'max-w-4xl' : 'max-w-lg'
        }`}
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

            <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-400">
              <span>
                {task.status.replace(/_/g, ' ')}
              </span>

              <span>•</span>

              <span>
                {task.priority} PRIORITY
              </span>

              <span>•</span>

              <span>
                Version {baseSnapshot.version}
              </span>
            </div>
          </div>

          <button
            type="button"
            aria-label="Close task modal"
            onClick={requestClose}
            disabled={isSaving || isSavingDescription || isSavingAssignment}
            className="text-slate-400 hover:text-white disabled:opacity-50"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Concurrent editing warning */}
        {otherEditors.length > 0 && (
          <div
            role="status"
            className="mt-4 flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3"
          >
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />

            <div>
              <p className="text-sm font-semibold text-amber-300">
                Concurrent editing detected
              </p>

              <p className="mt-1 text-xs text-amber-200">
                {otherEditors
                  .map((lock) => lock.user.name)
                  .join(', ')}
                {otherEditors.length === 1
                  ? ' is'
                  : ' are'}{' '}
                currently modifying this task.
              </p>

              <p className="mt-1 text-xs text-amber-300/80">
                Your changes will be checked for conflicts
                before saving.
              </p>
            </div>
          </div>
        )}

        {/* Assignment editor */}
        <section className="mt-5 space-y-2">
          <label htmlFor="task-assignee" className="text-sm font-semibold text-white">
            Assignee
          </label>

          {membersLoading && (
            <p role="status" className="text-xs text-slate-400">Loading project members...</p>
          )}
          {membersError && (
            <p role="alert" className="text-xs text-red-400">
              {membersError}{' '}
              <button type="button" className="underline" onClick={() => setMembersRetry((value) => value + 1)}>
                Retry
              </button>
            </p>
          )}

          <div className="flex gap-2">
            <select
              id="task-assignee"
              value={selectedAssignee}
              disabled={!canEdit || busy || membersLoading || Boolean(membersError || snapshotError || conflict) || isDirty}
              onChange={(event) => {
                setAssigneeDraft(event.target.value);
                setAssignmentSuccess(null);
                setAssignmentError(null);
              }}
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white disabled:opacity-60"
            >
              <option value="">Unassigned</option>
              {selectedAssignee && !members.some((member) => member.id === selectedAssignee) && (
                <option value={selectedAssignee} disabled>Assigned user (not in member list)</option>
              )}
              {members.map((member) => (
                <option key={member.id} value={member.id}>{member.name}</option>
              ))}
            </select>
            {canEdit && (
              <button
                type="button"
                onClick={() => void saveAssignment()}
                disabled={busy || membersLoading || Boolean(membersError || snapshotError || conflict) || isDirty || !isAssignmentDirty ||
                  Boolean(selectedAssignee && !members.some((member) => member.id === selectedAssignee))}
                className="rounded-lg bg-purple-600 px-3 py-2 text-sm font-semibold text-white hover:bg-purple-500 disabled:opacity-50"
              >
                {isSavingAssignment ? 'Saving...' : 'Save'}
              </button>
            )}
          </div>
          {canEdit && isDirty && (
            <p className="text-xs text-amber-400">Save or reset the description before changing the assignee.</p>
          )}
          {assignmentError && <p role="alert" className="text-xs text-red-400">{assignmentError}</p>}
          {assignmentSuccess && <p role="status" className="text-xs text-emerald-400">{assignmentSuccess}</p>}
        </section>

        {/* Description editor */}
        <section className="mt-5 space-y-3">
          <div className="flex items-center justify-between">
            <label
              htmlFor="task-description"
              className="text-sm font-semibold text-white"
            >
              Description
            </label>

            {isDirty && canEdit && (
              <span className="text-xs text-amber-400">
                Unsaved changes
              </span>
            )}
          </div>

          {isLoadingSnapshot && (
            <p className="text-xs text-slate-400">
              Loading latest task version...
            </p>
          )}

          {snapshotError && (
            <div
              role="alert"
              className="rounded-lg border border-red-900 bg-red-950/40 p-3 text-sm text-red-300"
            >
              {snapshotError}

              <button
                type="button"
                onClick={() =>
                  setSnapshotRetry((value) => value + 1)
                }
                className="ml-2 underline"
              >
                Retry
              </button>
            </div>
          )}

          <textarea
            id="task-description"
            value={description}
            rows={5}
            readOnly={!canEdit}
            disabled={
              busy ||
              Boolean(conflict) ||
              Boolean(snapshotError)
            }
            onChange={(event) => {
              setDescription(event.target.value);
              setDescriptionSuccess(null);
            }}
            placeholder="Add a task description..."
            className="w-full resize-y rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-slate-200 focus:border-purple-500 focus:outline-none disabled:opacity-60"
          />

          {!canEdit && (
            <p className="text-xs text-slate-400">
              You have read-only access to this task.
            </p>
          )}

          {canEdit && !conflict && (
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={busy || !isDirty}
                onClick={() => {
                  setDescription(
                    baseSnapshot.description
                  );
                  setDescriptionError(null);
                  setDescriptionSuccess(null);
                }}
                className="rounded-lg bg-slate-800 px-3 py-2 text-xs text-slate-300 hover:bg-slate-700 disabled:opacity-50"
              >
                Reset
              </button>

              <button
                type="button"
                disabled={
                  busy ||
                  !isDirty ||
                  Boolean(snapshotError)
                }
                onClick={() =>
                  void saveDescription(
                    description,
                    baseSnapshot.version
                  )
                }
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-3 py-2 text-xs font-semibold text-white hover:bg-purple-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Save className="h-4 w-4" />

                {isSavingDescription
                  ? 'Saving...'
                  : 'Save Description'}
              </button>
            </div>
          )}

          {descriptionSuccess && (
            <p
              role="status"
              className="text-xs text-emerald-400"
            >
              {descriptionSuccess}
            </p>
          )}
        </section>

        {/* Side-by-side conflict resolution */}
        {conflict && (
          <section
            aria-labelledby="conflict-title"
            className="mt-5 rounded-xl border border-amber-500/30 bg-slate-950 p-4"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-5 w-5 text-amber-400" />

              <h3
                id="conflict-title"
                className="font-semibold text-amber-300"
              >
                Editing Conflict Detected
              </h3>
            </div>

            <p className="mt-2 text-sm text-slate-400">
              This task changed after you started editing.
              Compare both versions before choosing how
              to continue.
            </p>

            <div className="mt-4 grid gap-3 md:grid-cols-2">
              {/* Server version */}
              <div className="overflow-hidden rounded-lg border border-emerald-500/30">
                <div className="bg-emerald-500/10 px-3 py-2">
                  <p className="text-sm font-semibold text-emerald-400">
                    Server Version
                  </p>

                  <p className="text-xs text-slate-400">
                    Version {conflict.serverTask.version}
                  </p>
                </div>

                <div className="min-h-32 whitespace-pre-wrap break-words p-3 text-sm text-slate-200">
                  {conflict.serverTask.description ||
                    '(Empty description)'}
                </div>
              </div>

              {/* Local version */}
              <div className="overflow-hidden rounded-lg border border-purple-500/30">
                <div className="bg-purple-500/10 px-3 py-2">
                  <p className="text-sm font-semibold text-purple-400">
                    Your Changes
                  </p>

                  <p className="text-xs text-slate-400">
                    Based on version {conflict.baseVersion}
                  </p>
                </div>

                <div className="min-h-32 whitespace-pre-wrap break-words p-3 text-sm text-slate-200">
                  {conflict.localDescription ||
                    '(Empty description)'}
                </div>
              </div>
            </div>

            <details className="mt-3 text-xs text-slate-400">
              <summary className="cursor-pointer">
                View original description
              </summary>

              <p className="mt-2 whitespace-pre-wrap break-words rounded-lg bg-slate-900 p-3">
                {conflict.originalDescription ||
                  '(Empty description)'}
              </p>
            </details>

            {/* Manual merge editor */}
            {isMerging && (
              <div className="mt-4 space-y-2">
                <label
                  htmlFor="merged-description"
                  className="text-sm font-semibold text-white"
                >
                  Merged Description
                </label>

                <p className="text-xs text-slate-400">
                  Combine the changes you want to preserve.
                </p>

                <textarea
                  id="merged-description"
                  rows={6}
                  value={mergeDescription}
                  disabled={busy || !canEdit}
                  onChange={(event) =>
                    setMergeDescription(event.target.value)
                  }
                  className="w-full rounded-lg border border-purple-500/40 bg-slate-900 p-3 text-sm text-white focus:outline-none focus:border-purple-500"
                />

                <button
                  type="button"
                  disabled={busy || !canEdit}
                  onClick={() =>
                    void saveDescription(
                      mergeDescription,
                      conflict.serverTask.version
                    )
                  }
                  className="rounded-lg bg-purple-600 px-4 py-2 text-xs font-semibold text-white hover:bg-purple-500 disabled:opacity-50"
                >
                  Save Merged Description
                </button>
              </div>
            )}

            {/* Resolution actions */}
            <div className="mt-4 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={useServerVersion}
                className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
              >
                Use Server Version
              </button>

              <button
                type="button"
                disabled={busy || !canEdit}
                onClick={() => {
                  if (
                    window.confirm(
                      'Replace the current server description with your changes?'
                    )
                  ) {
                    void saveDescription(
                      conflict.localDescription,
                      conflict.serverTask.version
                    );
                  }
                }}
                className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs font-medium text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
              >
                Keep My Changes
              </button>

              <button
                type="button"
                disabled={busy || !canEdit}
                onClick={() =>
                  setIsMerging((previous) => !previous)
                }
                className="rounded-lg bg-purple-600 px-3 py-2 text-xs font-medium text-white hover:bg-purple-500 disabled:opacity-50"
              >
                {isMerging
                  ? 'Cancel Merge'
                  : 'Merge Changes'}
              </button>
            </div>

            {isSavingDescription && (
              <p className="mt-3 text-xs text-slate-400">
                Resolving conflict...
              </p>
            )}
          </section>
        )}

        {descriptionError && (
          <p
            role="alert"
            className="mt-3 text-sm text-red-400"
          >
            {descriptionError}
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
              {canEdit
                ? 'No subtasks yet. Add your first checklist item.'
                : 'No subtasks yet.'}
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
                disabled={busy || !canEdit}
                onChange={() =>
                  void toggleSubtask(subtask)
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
        {canEdit && (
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
              disabled={busy}
              aria-label="New subtask title"
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:outline-none focus:border-purple-500 disabled:opacity-50"
            />

            <button
              type="submit"
              disabled={
                busy || !newTitle.trim()
              }
              className="flex items-center gap-1 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-500 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Plus className="w-4 h-4" />
              Add
            </button>
          </form>
        )}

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

        <TaskAttachments
          key={task.id}
          taskId={task.id}
          canEdit={canEdit}
        />

        {/* Modal footer */}
        <div className="mt-6 flex justify-end">
          <button
            type="button"
            onClick={requestClose}
            disabled={isSaving || isSavingDescription || isSavingAssignment}
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm text-white hover:bg-slate-700 disabled:opacity-50"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
