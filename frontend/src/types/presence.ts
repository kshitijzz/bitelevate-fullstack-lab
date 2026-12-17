export interface PresenceUser {
  id: string;
  name: string;
}

export interface PresenceSyncEvent {
  type: "PRESENCE_SYNC";
  project_id: string;
  users: PresenceUser[];
}

export interface UserJoinedEvent {
  type: "USER_JOINED";
  project_id: string;
  user: PresenceUser;
}

export interface UserLeftEvent {
  type: "USER_LEFT";
  project_id: string;
  user: PresenceUser;
}

export type PresenceEvent =
  | PresenceSyncEvent
  | UserJoinedEvent
  | UserLeftEvent;

export function isPresenceUser(
  value: unknown
): value is PresenceUser {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const user = value as Record<string, unknown>;

  return (
    typeof user.id === "string" &&
    typeof user.name === "string"
  );
}

export function isPresenceSyncEvent(
  value: unknown
): value is PresenceSyncEvent {
  if (typeof value !== "object" || value === null) {
    return false;
  }

  const event = value as Record<string, unknown>;

  return (
    event.type === "PRESENCE_SYNC" &&
    typeof event.project_id === "string" &&
    Array.isArray(event.users) &&
    event.users.every(isPresenceUser)
  );
}