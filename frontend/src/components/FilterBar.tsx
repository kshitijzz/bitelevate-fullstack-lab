
"use client";

import { useState, type ReactNode } from "react";

import {
  SlidersHorizontal,
  UserRound,
  Flag,
  Tags,
  CalendarDays,
  ChevronDown,
  Check,
  X,
} from "lucide-react";

import {
  EMPTY_TASK_FILTERS,
  type TaskFilters,
  type TaskFilterOptions,
  type TaskPriority,
  type DueDateFilter,
} from "@/types/task";

interface FilterBarProps {
  filters: TaskFilters;
  options: TaskFilterOptions;
  onChange: (filters: TaskFilters) => void;
}

type FilterMenu =
  | "assignee"
  | "priority"
  | "labels"
  | "due_date";

const priorities: {
  value: TaskPriority;
  label: string;
}[] = [
  { value: "HIGH", label: "High" },
  { value: "MEDIUM", label: "Medium" },
  { value: "LOW", label: "Low" },
];

const dueDates: {
  value: DueDateFilter;
  label: string;
}[] = [
  { value: "overdue", label: "Overdue" },
  { value: "today", label: "Today" },
  { value: "upcoming", label: "Upcoming" },
];

export default function FilterBar({
  filters,
  options,
  onChange,
}: FilterBarProps) {
  const [openMenu, setOpenMenu] =
    useState<FilterMenu | null>(null);

  const activeCount =
    Number(Boolean(filters.priority)) +
    Number(Boolean(filters.assignee)) +
    filters.labels.length +
    Number(Boolean(filters.due_date));

  const assigneeName =
    filters.assignee === "me"
      ? "Assigned to me"
      : filters.assignee === "unassigned"
        ? "Unassigned"
        : options.assignees.find(
            (user) => user.id === filters.assignee
          )?.name || filters.assignee;

  function updateFilter<K extends keyof TaskFilters>(
    key: K,
    value: TaskFilters[K]
  ) {
    onChange({
      ...filters,
      [key]: value,
    });
  }

  function toggleLabel(label: string) {
    const nextLabels = filters.labels.includes(label)
      ? filters.labels.filter((item) => item !== label)
      : [...filters.labels, label];

    updateFilter("labels", nextLabels);
  }

  function clearAll() {
    onChange({
      ...EMPTY_TASK_FILTERS,
      labels: [],
    });

    setOpenMenu(null);
  }

  function renderOption(
    label: string,
    selected: boolean,
    onClick: () => void
  ) {
    return (
      <button
        key={label}
        type="button"
        onClick={onClick}
        aria-pressed={selected}
        className="flex w-full items-center justify-between
          gap-3 rounded-md px-3 py-2 text-left text-sm
          text-slate-700 hover:bg-slate-100"
      >
        <span>{label}</span>

        {selected && (
          <Check className="h-4 w-4 text-indigo-600" />
        )}
      </button>
    );
  }

  function renderMenu(
    menu: FilterMenu,
    label: string,
    icon: ReactNode,
    active: boolean,
    children: ReactNode
  ) {
    return (
      <div className="relative">
        <button
          type="button"
          aria-expanded={openMenu === menu}
          onClick={() =>
            setOpenMenu(
              openMenu === menu ? null : menu
            )
          }
          className={`flex items-center gap-2 rounded-full
            border px-3 py-2 text-sm font-medium
            transition-colors ${
              active
                ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
        >
          {icon}
          {label}
          <ChevronDown className="h-3.5 w-3.5" />
        </button>

        {openMenu === menu && (
          <div
            className="absolute left-0 top-full z-40 mt-2
              max-h-64 min-w-[200px] overflow-y-auto
              rounded-xl border border-slate-200
              bg-white p-1.5 shadow-lg"
          >
            {children}
          </div>
        )}
      </div>
    );
  }

  function renderBadge(
    label: string,
    onRemove: () => void
  ) {
    return (
      <button
        key={label}
        type="button"
        onClick={onRemove}
        aria-label={`Remove filter ${label}`}
        className="inline-flex items-center gap-1.5
          rounded-full bg-indigo-50 px-3 py-1
          text-xs font-medium text-indigo-700
          hover:bg-indigo-100"
      >
        {label}
        <X className="h-3 w-3" />
      </button>
    );
  }

  return (
    <section
      className="relative rounded-xl border
        border-slate-200 bg-white p-4 shadow-sm"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          setOpenMenu(null);
        }
      }}
    >
      {/* Close dropdown when clicking outside */}
      {openMenu && (
        <div
          className="fixed inset-0 z-30"
          onClick={() => setOpenMenu(null)}
          aria-hidden="true"
        />
      )}

      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <SlidersHorizontal
            className="h-4 w-4 text-slate-500"
          />

          <h2 className="text-sm font-semibold text-slate-700">
            Filters
          </h2>

          {activeCount > 0 && (
            <span
              className="rounded-full bg-indigo-600
                px-2 py-0.5 text-xs text-white"
            >
              {activeCount}
            </span>
          )}
        </div>

        {activeCount > 0 && (
          <button
            type="button"
            onClick={clearAll}
            className="text-sm font-medium text-slate-500
              hover:text-indigo-600"
          >
            Clear All
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {/* Assignee */}
        {renderMenu(
          "assignee",
          filters.assignee ? assigneeName : "Assignee",
          <UserRound className="h-4 w-4" />,
          Boolean(filters.assignee),
          <>
            {renderOption(
              "Everyone",
              !filters.assignee,
              () => {
                updateFilter("assignee", "");
                setOpenMenu(null);
              }
            )}

            {renderOption(
              "Assigned to me",
              filters.assignee === "me",
              () => {
                updateFilter("assignee", "me");
                setOpenMenu(null);
              }
            )}

            {renderOption(
              "Unassigned",
              filters.assignee === "unassigned",
              () => {
                updateFilter("assignee", "unassigned");
                setOpenMenu(null);
              }
            )}

            <div className="my-1 border-t border-slate-100" />

            {options.assignees.map((user) =>
              renderOption(
                user.name,
                filters.assignee === user.id,
                () => {
                  updateFilter("assignee", user.id);
                  setOpenMenu(null);
                }
              )
            )}
          </>
        )}

        {/* Priority */}
        {renderMenu(
          "priority",
          priorities.find(
            (item) => item.value === filters.priority
          )?.label || "Priority",
          <Flag className="h-4 w-4" />,
          Boolean(filters.priority),
          <>
            {renderOption(
              "All priorities",
              !filters.priority,
              () => {
                updateFilter("priority", "");
                setOpenMenu(null);
              }
            )}

            {priorities.map((priority) =>
              renderOption(
                priority.label,
                filters.priority === priority.value,
                () => {
                  updateFilter("priority", priority.value);
                  setOpenMenu(null);
                }
              )
            )}
          </>
        )}

        {/* Labels */}
        {renderMenu(
          "labels",
          filters.labels.length
            ? `Labels (${filters.labels.length})`
            : "Labels",
          <Tags className="h-4 w-4" />,
          filters.labels.length > 0,
          <>
            {Array.from(
              new Set([...options.labels, ...filters.labels])
            ).map((label) =>
              renderOption(
                label,
                filters.labels.includes(label),
                () => toggleLabel(label)
              )
            )}

            {!options.labels.length &&
              !filters.labels.length && (
                <p className="px-3 py-2 text-sm text-slate-400">
                  No labels available
                </p>
              )}
          </>
        )}

        {/* Due date */}
        {renderMenu(
          "due_date",
          dueDates.find(
            (item) => item.value === filters.due_date
          )?.label || "Due Date",
          <CalendarDays className="h-4 w-4" />,
          Boolean(filters.due_date),
          <>
            {renderOption(
              "Any date",
              !filters.due_date,
              () => {
                updateFilter("due_date", "");
                setOpenMenu(null);
              }
            )}

            {dueDates.map((dueDate) =>
              renderOption(
                dueDate.label,
                filters.due_date === dueDate.value,
                () => {
                  updateFilter("due_date", dueDate.value);
                  setOpenMenu(null);
                }
              )
            )}
          </>
        )}
      </div>

      {/* Active filter badges */}
      {activeCount > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {filters.assignee &&
            renderBadge(
              assigneeName,
              () => updateFilter("assignee", "")
            )}

          {filters.priority &&
            renderBadge(
              `Priority: ${filters.priority}`,
              () => updateFilter("priority", "")
            )}

          {filters.labels.map((label) =>
            renderBadge(
              label,
              () => toggleLabel(label)
            )
          )}

          {filters.due_date &&
            renderBadge(
              dueDates.find(
                (item) => item.value === filters.due_date
              )?.label || filters.due_date,
              () => updateFilter("due_date", "")
            )}
        </div>
      )}
    </section>
  );
}
