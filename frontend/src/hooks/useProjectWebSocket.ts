'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import type { TaskEditingClientEvent } from '@/types/task';
import { apiFetch } from '@/lib/api';

export type WebSocketStatus =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting';

export interface ProjectWebSocketMessage {
  type: string;
  project_id?: string;
  [key: string]: unknown;
}

export type ProjectWebSocketMessageHandler = (
  message: ProjectWebSocketMessage
) => void;

const INITIAL_RECONNECT_DELAY = 1_000;
const MAX_RECONNECT_DELAY = 30_000;

const HEARTBEAT_INTERVAL = 30_000;
const PONG_TIMEOUT = 10_000;
const CONNECTION_TIMEOUT = 10_000;

const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL ||
  'ws://localhost:8000';

export function useProjectWebSocket(
  projectId: string | null,
  onMessage?: ProjectWebSocketMessageHandler,
  editingTaskId: string | null = null
) {
  const [status, setStatus] =
    useState<WebSocketStatus>('disconnected');

  const [lastMessage, setLastMessage] =
    useState<ProjectWebSocketMessage | null>(null);

  const desiredEditingRef = useRef({ projectId, taskId: editingTaskId });
  const transportRef = useRef<{
    projectId: string;
    send: (message: TaskEditingClientEvent) => boolean;
    syncEditing: () => void;
  } | null>(null);

  const sendMessage = useCallback((message: TaskEditingClientEvent) => {
    const transport = transportRef.current;
    return transport && transport.projectId === projectId
      ? transport.send(message)
      : false;
  }, [projectId]);

  useEffect(() => {
    desiredEditingRef.current = { projectId, taskId: editingTaskId };
    const transport = transportRef.current;
    if (transport?.projectId === projectId) {
      transport.syncEditing();
    }
  }, [projectId, editingTaskId]);

  // Keep the latest callback without reconnecting
  // whenever the parent component re-renders.
  const onMessageRef = useRef(onMessage);

  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    setLastMessage(null);

    if (!projectId) {
      setStatus('disconnected');
      return;
    }

    const activeProjectId = projectId;

    let socket: WebSocket | null = null;
    let confirmed = false;
    let announcedTaskId: string | null = null;
    let disposed = false;
    let connecting = false;
    let blocked = false;
    let reconnectAttempts = 0;

    let authController: AbortController | null = null;

    let reconnectTimer: number | undefined;
    let heartbeatTimer: number | undefined;
    let pongTimer: number | undefined;
    let connectionTimer: number | undefined;

    function send(message: TaskEditingClientEvent): boolean {
      if (disposed || !confirmed || !socket || socket.readyState !== WebSocket.OPEN) {
        return false;
      }
      try {
        socket.send(JSON.stringify(message));
        return true;
      } catch {
        restartConnection();
        return false;
      }
    }

    function syncEditing() {
      if (!confirmed || disposed) return;
      const desired = desiredEditingRef.current;
      const nextTaskId = desired.projectId === activeProjectId
        ? desired.taskId : null;
      if (announcedTaskId === nextTaskId) return;

      if (announcedTaskId) {
        if (!send({ type: 'USER_STOPPED_EDITING_TASK', task_id: announcedTaskId })) return;
        announcedTaskId = null;
      }
      if (nextTaskId && send({ type: 'USER_EDITING_TASK', task_id: nextTaskId })) {
        announcedTaskId = nextTaskId;
      }
    }

    const transport = { projectId: activeProjectId, send, syncEditing };
    transportRef.current = transport;

    function clearConnectionTimers() {
      window.clearInterval(heartbeatTimer);
      window.clearTimeout(pongTimer);
      window.clearTimeout(connectionTimer);

      heartbeatTimer = undefined;
      pongTimer = undefined;
      connectionTimer = undefined;
    }

    function clearReconnectTimer() {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = undefined;
    }

    function disconnectSocket() {
      clearConnectionTimers();

      const currentSocket = socket;
      socket = null;
      confirmed = false;
      announcedTaskId = null;

      if (!currentSocket) return;

      currentSocket.onopen = null;
      currentSocket.onmessage = null;
      currentSocket.onerror = null;
      currentSocket.onclose = null;

      if (
        currentSocket.readyState === WebSocket.OPEN ||
        currentSocket.readyState === WebSocket.CONNECTING
      ) {
        currentSocket.close();
      }
    }

    function scheduleReconnect() {
      if (
        disposed ||
        blocked ||
        reconnectTimer !== undefined
      ) {
        return;
      }

      setStatus('reconnecting');

      // Wait for the online event if offline.
      if (!navigator.onLine) return;

      const delay = Math.min(
        INITIAL_RECONNECT_DELAY *
          2 ** Math.min(reconnectAttempts, 5),
        MAX_RECONNECT_DELAY
      );

      reconnectAttempts += 1;

      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = undefined;
        void connect();
      }, delay);
    }

    function restartConnection() {
      if (disposed || blocked) return;

      disconnectSocket();
      scheduleReconnect();
    }

    function startHeartbeat(
      currentSocket: WebSocket
    ) {
      if (heartbeatTimer !== undefined) return;

      heartbeatTimer = window.setInterval(() => {
        if (
          disposed ||
          socket !== currentSocket
        ) {
          return;
        }

        if (
          currentSocket.readyState !== WebSocket.OPEN
        ) {
          restartConnection();
          return;
        }

        // A previous ping is still awaiting a pong.
        if (pongTimer !== undefined) return;

        try {
          currentSocket.send('ping');

          pongTimer = window.setTimeout(() => {
            if (
              !disposed &&
              socket === currentSocket
            ) {
              restartConnection();
            }
          }, PONG_TIMEOUT);

        } catch {
          restartConnection();
        }
      }, HEARTBEAT_INTERVAL);
    }

    async function connect() {
      if (
        disposed ||
        blocked ||
        connecting ||
        socket
      ) {
        return;
      }

      if (!navigator.onLine) {
        setStatus('reconnecting');
        return;
      }

      connecting = true;

      setStatus(
        reconnectAttempts === 0
          ? 'connecting'
          : 'reconnecting'
      );

      const controller = new AbortController();
      authController = controller;

      const authTimeout = window.setTimeout(() => {
        controller.abort();
      }, CONNECTION_TIMEOUT);

      try {
        // Verify session and project access.
        // apiFetch automatically refreshes expired tokens.
        const response = await apiFetch(
          `/api/v1/projects/${encodeURIComponent(
            activeProjectId
          )}/tasks?limit=1`,
          {
            signal: controller.signal,
          }
        );

        if (disposed) return;

        if (controller.signal.aborted) {
          scheduleReconnect();
          return;
        }

        // Do not endlessly retry unauthorized projects.
        if (
          response.status === 403 ||
          response.status === 404 ||
          response.status === 401
        ) {
          blocked = true;
          setStatus('disconnected');
          return;
        }

        if (!response.ok) {
          throw new Error(
            'WebSocket authorization check failed'
          );
        }

        if (!navigator.onLine) {
          scheduleReconnect();
          return;
        }

        const currentSocket = new WebSocket(
          `${WS_URL.replace(/\/$/, '')}/ws/projects/${encodeURIComponent(
            activeProjectId
          )}`
        );

        socket = currentSocket;

        // Require the server's connection confirmation.
        connectionTimer = window.setTimeout(() => {
          if (socket === currentSocket) {
            restartConnection();
          }
        }, CONNECTION_TIMEOUT);

        currentSocket.onmessage = (event) => {
          if (
            disposed ||
            socket !== currentSocket ||
            typeof event.data !== 'string'
          ) {
            return;
          }

          let message: unknown;

          try {
            message = JSON.parse(event.data);
          } catch {
            // Ignore malformed JSON messages.
            return;
          }

          if (
            typeof message !== 'object' ||
            message === null ||
            !('type' in message) ||
            typeof message.type !== 'string'
          ) {
            return;
          }

          const data =
            message as ProjectWebSocketMessage;

          // Handle connection confirmation.
          if (data.type === 'connection_established') {
            if (data.project_id !== activeProjectId) {
              return;
            }

            window.clearTimeout(connectionTimer);
            connectionTimer = undefined;

            reconnectAttempts = 0;

            confirmed = true;
            setStatus('connected');
            startHeartbeat(currentSocket);
            syncEditing();

            return;
          }

          // Handle heartbeat responses.
          if (data.type === 'pong') {
            window.clearTimeout(pongTimer);
            pongTimer = undefined;

            return;
          }

          // Ignore events belonging to another project.
          if (
            data.project_id !== undefined &&
            data.project_id !== activeProjectId
          ) {
            return;
          }

          // Preserve the existing lastMessage functionality.
          setLastMessage(data);

          // Deliver every application event directly.
          // React state batching must not discard events.
          try {
            onMessageRef.current?.(data);
          } catch (error) {
            console.error(
              'WebSocket event handler failed:',
              error
            );
          }
        };

        currentSocket.onerror = () => {
          // Browsers normally emit a close event after
          // a WebSocket error. Reconnect through onclose
          // to avoid scheduling duplicate retries.
        };

        currentSocket.onclose = (event) => {
          if (
            disposed ||
            socket !== currentSocket
          ) {
            return;
          }

          disconnectSocket();

          if (event.code === 1008) {
            blocked = true;
            setStatus('disconnected');
            return;
          }

          scheduleReconnect();
        };

      } catch (error) {
        if (disposed) return;

        if (
          error instanceof Error &&
          (
            error.message === 'Session expired' ||
            error.message === 'Authentication failed'
          )
        ) {
          blocked = true;
          setStatus('disconnected');
          return;
        }

        scheduleReconnect();

      } finally {
        window.clearTimeout(authTimeout);

        if (authController === controller) {
          authController = null;
        }

        connecting = false;
      }
    }

    function handleOffline() {
      if (disposed || blocked) return;

      clearReconnectTimer();
      authController?.abort();

      disconnectSocket();
      setStatus('reconnecting');
    }

    function handleOnline() {
      if (disposed || blocked || socket) return;

      clearReconnectTimer();

      if (connecting) {
        scheduleReconnect();
        return;
      }

      void connect();
    }

    window.addEventListener(
      'online',
      handleOnline
    );

    window.addEventListener(
      'offline',
      handleOffline
    );

    void connect();

    return () => {
      disposed = true;
      if (transportRef.current === transport) {
        transportRef.current = null;
      }

      authController?.abort();

      clearReconnectTimer();
      disconnectSocket();

      window.removeEventListener(
        'online',
        handleOnline
      );

      window.removeEventListener(
        'offline',
        handleOffline
      );
    };

  }, [projectId]);

  return {
    status,
    isConnected: status === 'connected',
    lastMessage,
    sendMessage,
  };
}
