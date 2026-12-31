// Only allow internal dashboard destinations, including the task query string.
export function dashboardReturnPath(value: string | null): string {
  if (!value || !value.startsWith('/')) return '/dashboard';

  try {
    const origin = 'https://sprintpulse.invalid';
    const target = new URL(value, origin);
    if (target.origin !== origin ||
        (target.pathname !== '/dashboard' && !target.pathname.startsWith('/dashboard/'))) {
      return '/dashboard';
    }
    return target.pathname + target.search + target.hash;
  } catch {
    return '/dashboard';
  }
}

export function dashboardLoginPath(next: string): string {
  return '/login?' + new URLSearchParams({ next: dashboardReturnPath(next) }).toString();
}
