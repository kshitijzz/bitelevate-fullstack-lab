import { dashboardLoginPath } from '@/lib/dashboardRedirect';


let refreshPromise: Promise<boolean> | null = null;

export function refreshSession(): Promise<boolean> {
  if (!refreshPromise) {
    refreshPromise = fetch('/api/backend/auth/refresh', {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
    })
      .then((response) => {
        if (response.status === 401) {
          return false;
        }

        if (!response.ok) {
          throw new Error('Session refresh failed');
        }

        return true;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }

  return refreshPromise;
}

export async function apiFetch(
  url: string,
  options: RequestInit = {}
): Promise<Response> {
  const parsedUrl = new URL(
    url,
    'http://localhost:8000'
  );

  if (!parsedUrl.pathname.startsWith('/api/v1/')) {
    throw new Error('Invalid API endpoint');
  }

  const endpoint = parsedUrl.pathname.replace(
    '/api/v1/',
    '/api/backend/'
  );

  const proxyUrl = endpoint + parsedUrl.search;

  const requestOptions: RequestInit = {
    ...options,
    credentials: 'same-origin',
    cache: 'no-store',
  };

  let response = await fetch(
    proxyUrl,
    requestOptions
  );

  if (response.status !== 401) {
    return response;
  }

  const refreshed = await refreshSession();

  if (!refreshed) {
    window.location.replace(
      dashboardLoginPath(
        window.location.pathname +
        window.location.search +
        window.location.hash
      )
    );
    throw new Error('Session expired');
  }

  if (options.signal?.aborted) {
    throw new DOMException(
      'Request aborted',
      'AbortError'
    );
  }

  response = await fetch(
    proxyUrl,
    requestOptions
  );

  if (response.status === 401) {
    window.location.replace(
      dashboardLoginPath(
        window.location.pathname +
        window.location.search +
        window.location.hash
      )
    );
    throw new Error('Authentication failed');
  }

  return response;
}
