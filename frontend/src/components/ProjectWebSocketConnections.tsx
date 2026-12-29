"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  useProjectWebSocket,
  type WebSocketStatus,
  type ProjectWebSocketMessageHandler,
} from "@/hooks/useProjectWebSocket";

import BoardHeader from "@/components/BoardHeader";
import WebSocketStatusPill from "@/components/WebSocketStatusPill";

import {
  isPresenceSyncEvent,
  type PresenceUser,
} from "@/types/presence";

import {
  isTaskEditLocksSyncEvent,
  isTaskEditLockedEvent,
  isTaskEditUnlockedEvent,
  isTaskEditErrorEvent,
  type TaskEditingLock,
} from "@/types/task";

interface Project {
  id: string;
  name: string;
}

interface ProjectConnectionProps {
  projectId: string;

  editingTaskId: string | null;

  onMessage?: ProjectWebSocketMessageHandler;

  onStatusChange: (
    projectId: string,
    status: WebSocketStatus
  ) => void;

  onPresenceChange: (
    projectId: string,
    users: PresenceUser[]
  ) => void;

  onEditingLocksChange?: (
    projectId: string,
    locks: TaskEditingLock[]
  ) => void;

  onRemove: (projectId: string) => void;
}

function ProjectConnection({
  projectId,
  editingTaskId,
  onMessage,
  onStatusChange,
  onPresenceChange,
  onEditingLocksChange,
  onRemove,
}: ProjectConnectionProps) {

  const handleMessage =
    useCallback<ProjectWebSocketMessageHandler>(
      (message) => {

        // Handle authoritative presence updates.
        if (isPresenceSyncEvent(message)) {
          if (message.project_id === projectId) {
            onPresenceChange(
              projectId,
              message.users
            );
          }

          return;
        }

        // Handle authoritative editing lock snapshots.
        if (isTaskEditLocksSyncEvent(message)) {
          if (message.project_id === projectId) {
            onEditingLocksChange?.(
              projectId,
              message.locks
            );
          }

          return;
        }

        // Individual lock events are followed by
        // an authoritative TASK_EDIT_LOCKS_SYNC.
        if (
          isTaskEditLockedEvent(message) ||
          isTaskEditUnlockedEvent(message)
        ) {
          if (message.project_id === projectId) {
            onMessage?.(message);
          }

          return;
        }

        // Forward editing errors to the dashboard.
        if (isTaskEditErrorEvent(message)) {
          if (message.project_id === projectId) {
            onMessage?.(message);
          }

          return;
        }

        // Preserve existing TASK_MOVED handling.
        onMessage?.(message);
      },
      [
        projectId,
        onMessage,
        onPresenceChange,
        onEditingLocksChange,
      ]
    );

  const { status } = useProjectWebSocket(
    projectId,
    handleMessage,
    editingTaskId
  );

  useEffect(() => {
    onStatusChange(projectId, status);

    // Remove stale users and editing locks
    // when the connection is lost.
    if (status !== "connected") {
      onPresenceChange(projectId, []);

      onEditingLocksChange?.(
        projectId,
        []
      );
    }
  }, [
    projectId,
    status,
    onStatusChange,
    onPresenceChange,
    onEditingLocksChange,
  ]);

  useEffect(() => {
    return () => {
      onRemove(projectId);
    };
  }, [projectId, onRemove]);

  return null;
}

interface ProjectWebSocketConnectionsProps {
  projects: Project[];

  onMessage?: ProjectWebSocketMessageHandler;

  editingTask?: {
    project_id: string;
    task_id: string;
  } | null;

  onEditingLocksChange?: (
    projectId: string,
    locks: TaskEditingLock[]
  ) => void;
}

export default function ProjectWebSocketConnections({
  projects,
  onMessage,
  editingTask = null,
  onEditingLocksChange,
}: ProjectWebSocketConnectionsProps) {

  const [statuses, setStatuses] = useState<
    Record<string, WebSocketStatus>
  >({});

  const [presenceByProject, setPresenceByProject] =
    useState<Record<string, PresenceUser[]>>({});

  const handleStatusChange = useCallback(
    (
      projectId: string,
      status: WebSocketStatus
    ) => {
      setStatuses((previous) => {
        if (previous[projectId] === status) {
          return previous;
        }

        return {
          ...previous,
          [projectId]: status,
        };
      });
    },
    []
  );

  const handlePresenceChange = useCallback(
    (
      projectId: string,
      users: PresenceUser[]
    ) => {
      setPresenceByProject((previous) => ({
        ...previous,
        [projectId]: users,
      }));
    },
    []
  );

  const handleRemove = useCallback(
    (projectId: string) => {

      setStatuses((previous) => {
        const next = { ...previous };

        delete next[projectId];

        return next;
      });

      setPresenceByProject((previous) => {
        const next = { ...previous };

        delete next[projectId];

        return next;
      });

      // Clear editing locks for the removed project.
      onEditingLocksChange?.(
        projectId,
        []
      );
    },
    [onEditingLocksChange]
  );

  // Combine users across connected project rooms.
  const activeUsers = useMemo(() => {
    const uniqueUsers = new Map<
      string,
      PresenceUser
    >();

    for (const project of projects) {

      if (statuses[project.id] !== "connected") {
        continue;
      }

      const users =
        presenceByProject[project.id] ?? [];

      for (const user of users) {
        uniqueUsers.set(user.id, user);
      }
    }

    return Array.from(
      uniqueUsers.values()
    ).sort((a, b) => a.id.localeCompare(b.id));

  }, [
    projects,
    statuses,
    presenceByProject,
  ]);

  const connectedCount = projects.filter(
    (project) =>
      statuses[project.id] === "connected"
  ).length;

  const overallStatus: WebSocketStatus =
    projects.length === 0
      ? "disconnected"
      : connectedCount === projects.length
        ? "connected"
        : projects.some(
            (project) =>
              statuses[project.id] === "reconnecting"
          )
          ? "reconnecting"
          : projects.some(
              (project) =>
                !statuses[project.id] ||
                statuses[project.id] === "connecting"
            )
            ? "connecting"
            : "disconnected";

  return (
    <>
      {projects.map((project) => (
        <ProjectConnection
          key={project.id}
          projectId={project.id}
          editingTaskId={
            editingTask?.project_id === project.id
              ? editingTask.task_id
              : null
          }
          onMessage={onMessage}
          onStatusChange={handleStatusChange}
          onPresenceChange={handlePresenceChange}
          onEditingLocksChange={onEditingLocksChange}
          onRemove={handleRemove}
        />
      ))}

      <div className="flex flex-wrap items-center gap-3">

        {/* Existing WebSocket connection status */}
        <WebSocketStatusPill
          status={overallStatus}
        />

        {projects.length > 0 && (
          <span className="text-xs text-slate-400">
            {connectedCount}/{projects.length} projects
          </span>
        )}

        {/* Active user presence indicators */}
        <div className="border-l border-slate-700 pl-3">
          <BoardHeader activeUsers={activeUsers} />
        </div>

      </div>
    </>
  );
}