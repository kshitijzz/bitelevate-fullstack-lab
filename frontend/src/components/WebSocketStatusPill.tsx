
'use client';

import type {
  WebSocketStatus,
} from '@/hooks/useProjectWebSocket';

interface WebSocketStatusPillProps {
  status: WebSocketStatus;
}

const statusConfig = {
  connected: {
    label: 'Connected',
    container:
      'border-emerald-500/20 bg-emerald-500/10 text-emerald-400',
    dot: 'bg-emerald-400',
  },

  connecting: {
    label: 'Connecting...',
    container:
      'border-amber-500/20 bg-amber-500/10 text-amber-400',
    dot: 'bg-amber-400 animate-pulse',
  },

  reconnecting: {
    label: 'Reconnecting...',
    container:
      'border-amber-500/20 bg-amber-500/10 text-amber-400',
    dot: 'bg-amber-400 animate-pulse',
  },

  disconnected: {
    label: 'Disconnected',
    container:
      'border-slate-700 bg-slate-800 text-slate-400',
    dot: 'bg-slate-500',
  },
} satisfies Record<
  WebSocketStatus,
  {
    label: string;
    container: string;
    dot: string;
  }
>;

export default function WebSocketStatusPill({
  status,
}: WebSocketStatusPillProps) {
  const config = statusConfig[status];

  return (
    <span
      role="status"
      aria-live="polite"
      title="Real-time WebSocket connection status"
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${config.container}`}
    >
      <span
        aria-hidden="true"
        className={`h-2 w-2 rounded-full ${config.dot}`}
      />

      {config.label}
    </span>
  );
}
