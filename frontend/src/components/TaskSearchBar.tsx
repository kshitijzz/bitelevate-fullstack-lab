'use client';

import { useEffect, useState } from 'react';
import { Search, X } from 'lucide-react';

interface TaskSearchBarProps {
  value: string;
  onChange: (query: string) => void;
}

export default function TaskSearchBar({ value, onChange }: TaskSearchBarProps) {
  const [draft, setDraft] = useState(value);
  const [lastUrlValue, setLastUrlValue] = useState(value);

  // Synchronize browser navigation and bookmarks without overwriting
  // the draft on unrelated dashboard renders.
  if (lastUrlValue !== value) {
    setLastUrlValue(value);
    setDraft(value);
  }

  useEffect(() => {
    const query = draft.trim();
    if (query === value) return;

    const timer = window.setTimeout(() => onChange(query), 300);
    return () => window.clearTimeout(timer);
  }, [draft, value, onChange]);

  return (
    <div className="relative w-full max-w-xl">
      <label htmlFor="task-search" className="sr-only">Search tasks by title or description</label>
      <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-slate-400" />
      <input
        id="task-search"
        type="search"
        value={draft}
        maxLength={200}
        placeholder="Search task titles and descriptions..."
        onChange={(event) => setDraft(event.target.value)}
        className="w-full rounded-lg border border-slate-700 bg-slate-900 py-3 pl-10 pr-10 text-sm text-white placeholder:text-slate-500 focus:border-purple-500 focus:outline-none"
      />
      {draft && (
        <button
          type="button"
          aria-label="Clear task search"
          onClick={() => {
            setDraft('');
            onChange('');
          }}
          className="absolute right-3 top-3.5 text-slate-400 hover:text-white"
        >
          <X className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}
