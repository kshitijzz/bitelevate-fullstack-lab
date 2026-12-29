'use client';

import { useState, useRef } from 'react';
import type { FormEvent } from 'react';
import { dashboardReturnPath } from '@/lib/dashboardRedirect';

import {
  Kanban,
  Mail,
  Lock,
  Eye,
  EyeOff,
  Loader2,
} from 'lucide-react';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  const [showPassword, setShowPassword] =
    useState(false);

  const [isLoading, setIsLoading] =
    useState(false);

  const [error, setError] =
    useState<string | null>(null);

  const submittingRef = useRef(false);

  async function handleLogin(
    event: FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();

    if (submittingRef.current) return;

    submittingRef.current = true;

    setIsLoading(true);
    setError(null);

    try {
      const response = await fetch(
        '/api/backend/auth/login',
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({
            email: email.trim().toLowerCase(),
            password,
          }),
        }
      );

      if (response.status === 401) {
        setError('Invalid email or password.');
        return;
      }

      if (response.status === 422) {
        setError('Please enter valid credentials.');
        return;
      }

      if (!response.ok) {
        setError(
          'Unable to sign in. Please try again.'
        );
        return;
      }

      const next = new URLSearchParams(window.location.search).get('next');
      window.location.replace(dashboardReturnPath(next));

    } catch (error) {
      console.error('Login failed:', error);

      setError(
        'Unable to connect to the server.'
      );

    } finally {
      submittingRef.current = false;
      setIsLoading(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 flex items-center justify-center p-4">

      <div className="w-full max-w-md">

        <div className="mb-8 text-center">

          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-xl bg-purple-600">
            <Kanban className="h-8 w-8 text-white" />
          </div>

          <h1 className="text-3xl font-bold text-white">
            SprintPulse
          </h1>

          <p className="mt-2 text-sm text-slate-400">
            Sign in to manage your workspace
          </p>

        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900 p-8 shadow-xl">

          <h2 className="mb-6 text-xl font-semibold text-white">
            Welcome back
          </h2>

          <form
            onSubmit={handleLogin}
            className="space-y-5"
          >

            <div>
              <label
                htmlFor="email"
                className="mb-2 block text-sm font-medium text-slate-300"
              >
                Email address
              </label>

              <div className="relative">

                <Mail className="absolute left-3 top-3 h-5 w-5 text-slate-500" />

                <input
                  id="email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(event) =>
                    setEmail(event.target.value)
                  }
                  placeholder="you@example.com"
                  required
                  disabled={isLoading}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-3 pl-11 pr-4 text-sm text-white outline-none focus:border-purple-500"
                />

              </div>
            </div>

            <div>

              <label
                htmlFor="password"
                className="mb-2 block text-sm font-medium text-slate-300"
              >
                Password
              </label>

              <div className="relative">

                <Lock className="absolute left-3 top-3 h-5 w-5 text-slate-500" />

                <input
                  id="password"
                  type={
                    showPassword ? 'text' : 'password'
                  }
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) =>
                    setPassword(event.target.value)
                  }
                  placeholder="Enter your password"
                  required
                  disabled={isLoading}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-3 pl-11 pr-11 text-sm text-white outline-none focus:border-purple-500"
                />

                <button
                  type="button"
                  aria-label={
                    showPassword
                      ? 'Hide password'
                      : 'Show password'
                  }
                  onClick={() =>
                    setShowPassword((previous) => !previous)
                  }
                  className="absolute right-3 top-3 text-slate-400 hover:text-white"
                >
                  {showPassword ? (
                    <EyeOff className="h-5 w-5" />
                  ) : (
                    <Eye className="h-5 w-5" />
                  )}
                </button>

              </div>

            </div>

            {error && (
              <p
                role="alert"
                className="rounded-lg border border-red-800 bg-red-950/50 p-3 text-sm text-red-400"
              >
                {error}
              </p>
            )}

            <button
              type="submit"
              disabled={isLoading}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-purple-600 py-3 font-semibold text-white hover:bg-purple-500 disabled:cursor-not-allowed disabled:opacity-50"
            >

              {isLoading && (
                <Loader2 className="h-5 w-5 animate-spin" />
              )}

              {isLoading ? 'Signing in...' : 'Sign In'}

            </button>

          </form>

        </div>

        <p className="mt-6 text-center text-xs text-slate-500">
          SprintPulse SaaS — Secure Workspace
        </p>

      </div>

    </main>
  );
}