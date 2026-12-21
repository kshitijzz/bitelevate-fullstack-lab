"use client";

import type { PresenceUser } from "@/types/presence";

interface BoardHeaderProps {
  activeUsers: PresenceUser[];
}

const AVATAR_COLORS = [
  "bg-violet-600",
  "bg-blue-600",
  "bg-emerald-600",
  "bg-orange-600",
  "bg-pink-600",
  "bg-indigo-600",
  "bg-teal-600",
];

const MAX_VISIBLE_USERS = 5;

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);

  if (parts.length === 0) {
    return "?";
  }

  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }

  return (
    parts[0][0] + parts[parts.length - 1][0]
  ).toUpperCase();
}

function getAvatarColor(userId: string): string {
  let hash = 0;

  for (let i = 0; i < userId.length; i++) {
    hash = (hash * 31 + userId.charCodeAt(i)) >>> 0;
  }

  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

export default function BoardHeader({
  activeUsers,
}: BoardHeaderProps) {
  const uniqueUsers = Array.from(
    new Map(
      activeUsers.map((user) => [user.id, user])
    ).values()
  );

  const visibleUsers = uniqueUsers.slice(
    0,
    MAX_VISIBLE_USERS
  );

  const remainingUsers = uniqueUsers.slice(
    MAX_VISIBLE_USERS
  );

  const remainingCount = remainingUsers.length;

  return (
    <div className="flex items-center gap-3">
      {uniqueUsers.length > 0 && (
        <div className="flex items-center -space-x-2">
          {visibleUsers.map((user) => (
            <div
              key={user.id}
              tabIndex={0}
              role="img"
              aria-label={`${user.name} - Active`}
              className="group relative cursor-default rounded-full outline-none hover:z-20 focus:z-20"
            >
              {/* Circular initials avatar */}
              <div
                className={`
                  flex h-9 w-9 items-center justify-center
                  rounded-full border-2 border-white
                  text-xs font-semibold text-white
                  shadow-sm transition-transform
                  group-hover:-translate-y-1
                  group-focus:-translate-y-1
                  dark:border-gray-900
                  ${getAvatarColor(user.id)}
                `}
              >
                {getInitials(user.name)}
              </div>

              {/* Active status indicator */}
              <span
                className="
                  absolute bottom-0 right-0
                  h-3 w-3 rounded-full
                  border-2 border-white bg-green-500
                  dark:border-gray-900
                "
              />

              {/* User tooltip */}
              <div
                className="
                  pointer-events-none absolute
                  bottom-full left-1/2 z-30 mb-2
                  -translate-x-1/2 whitespace-nowrap
                  rounded-lg bg-gray-900 px-3 py-2
                  text-xs text-white opacity-0
                  shadow-lg transition-opacity
                  group-hover:opacity-100
                  group-focus:opacity-100
                "
              >
                <p className="font-semibold">
                  {user.name}
                </p>

                <div className="mt-1 flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-full bg-green-500" />
                  <span className="text-green-400">
                    Active
                  </span>
                </div>
              </div>
            </div>
          ))}

          {/* Overflow avatar */}
          {remainingCount > 0 && (
            <div
              tabIndex={0}
              title={remainingUsers
                .map((user) => user.name)
                .join(", ")}
              aria-label={`${remainingCount} more active users`}
              className="
                relative flex h-9 w-9
                cursor-default items-center
                justify-center rounded-full
                border-2 border-white bg-gray-200
                text-xs font-semibold text-gray-700
                hover:z-20
                dark:border-gray-900
                dark:bg-gray-700 dark:text-white
              "
            >
              +{remainingCount}
            </div>
          )}
        </div>
      )}

      {/* Active user count */}
      <div
        aria-live="polite"
        className="
          flex items-center gap-1.5
          whitespace-nowrap text-xs
          font-medium text-gray-500
          dark:text-gray-400
        "
      >
        <span
          className={`h-2 w-2 rounded-full ${
            uniqueUsers.length > 0
              ? "bg-green-500"
              : "bg-gray-400"
          }`}
        />

        {uniqueUsers.length} active
      </div>
    </div>
  );
}