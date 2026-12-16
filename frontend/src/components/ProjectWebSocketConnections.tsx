
'use client';

import {
  useCallback,
  useEffect,
  useState,
} from 'react';

import {
  useProjectWebSocket,
} from '@/hooks/useProjectWebSocket';

import type {
  WebSocketStatus,
  ProjectWebSocketMessageHandler,
} from '@/hooks/useProjectWebSocket';

import WebSocketStatusPill from './WebSocketStatusPill';

interface Project {
  id: string;
  name: string;
}

interface ProjectConnectionProps {
  projectId: string;

  onStatusChange: (
    projectId: string,
    status: WebSocketStatus
  ) => void;

  onRemove: (projectId: string) => void;

  onMessage?: ProjectWebSocketMessageHandler;
}

function ProjectConnection({
  projectId,
  onStatusChange,
  onRemove,
  onMessage,
}: ProjectConnectionProps) {
  // Receive both connection status and application events.
  const { status } = useProjectWebSocket(
    projectId,
    onMessage
  );

  useEffect(() => {
    onStatusChange(projectId, status);
  }, [
    projectId,
    status,
    onStatusChange,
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
}

export default function ProjectWebSocketConnections({
  projects,
  onMessage,
}: ProjectWebSocketConnectionsProps) {
  const [statuses, setStatuses] = useState<
    Record<string, WebSocketStatus>
  >({});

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

  const handleRemove = useCallback(
    (projectId: string) => {
      setStatuses((previous) => {
        if (!(projectId in previous)) {
          return previous;
        }

        const next = { ...previous };

        delete next[projectId];

        return next;
      });
    },
    []
  );

  const activeStatuses = projects.map(
    (project) =>
      statuses[project.id] ?? 'connecting'
  );

  let overallStatus: WebSocketStatus =
    'disconnected';

  if (activeStatuses.length > 0) {
    if (
      activeStatuses.every(
        (status) => status === 'connected'
      )
    ) {
      overallStatus = 'connected';

    } else if (
      activeStatuses.some(
        (status) => status === 'reconnecting'
      )
    ) {
      overallStatus = 'reconnecting';

    } else if (
      activeStatuses.some(
        (status) => status === 'connecting'
      )
    ) {
      overallStatus = 'connecting';
    }
  }

  const connectedCount = activeStatuses.filter(
    (status) => status === 'connected'
  ).length;

  return (
    <>
      {projects.map((project) => (
        <ProjectConnection
          key={project.id}
          projectId={project.id}
          onStatusChange={handleStatusChange}
          onRemove={handleRemove}
          onMessage={onMessage}
        />
      ))}

      {projects.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-2"
          title={`${connectedCount} of ${projects.length} project connections active`}
        >
          <WebSocketStatusPill
            status={overallStatus}
          />

          {projects.length > 1 && (
            <span className="text-xs text-slate-500">
              {connectedCount}/{projects.length} projects
            </span>
          )}
        </div>
      )}
    </>
  );
}
