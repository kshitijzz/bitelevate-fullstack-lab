import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL =
  process.env.BACKEND_URL || 'http://localhost:8000';

const ACCESS_COOKIE = 'access_token';
const REFRESH_COOKIE = 'refresh_token';

const secure = process.env.NODE_ENV === 'production';

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

async function handler(
  request: NextRequest,
  context: RouteContext
) {
  const { path } = await context.params;
  const endpoint = path.join('/');

  const isLogin = endpoint === 'auth/login';
  const isRegister = endpoint === 'auth/register';
  const isRefresh = endpoint === 'auth/refresh';

  const isPublic = isLogin || isRegister || isRefresh;

  const allowedRoots = [
    'workspaces',
    'projects',
    'tasks',
    'subtasks',
  ];

  if (!isPublic && !allowedRoots.includes(path[0])) {
    return NextResponse.json(
      { detail: 'Not found' },
      { status: 404 }
    );
  }

  // Reject cross-origin state-changing browser requests.
  if (!['GET', 'HEAD'].includes(request.method)) {
    const origin = request.headers.get('origin');

    if (origin !== request.nextUrl.origin) {
      return NextResponse.json(
        { detail: 'Invalid request origin' },
        { status: 403 }
      );
    }
  }

  const accessToken =
    request.cookies.get(ACCESS_COOKIE)?.value;

  const refreshToken =
    request.cookies.get(REFRESH_COOKIE)?.value;

  if (!isPublic && !accessToken) {
    return NextResponse.json(
      { detail: 'Authentication required' },
      { status: 401 }
    );
  }

  if (isRefresh && !refreshToken) {
    return NextResponse.json(
      { detail: 'Session expired' },
      { status: 401 }
    );
  }

  const headers = new Headers();

  const contentType = request.headers.get('content-type');

  if (contentType) {
    headers.set('Content-Type', contentType);
  }

  if (!isPublic && accessToken) {
    headers.set(
      'Authorization',
      `Bearer ${accessToken}`
    );
  }

  if (isRefresh && refreshToken) {
    headers.set(
      'Cookie',
      `refresh_token=${encodeURIComponent(refreshToken)}`
    );
  }

  const safePath = path.map(encodeURIComponent).join('/');

  const url =
    `${BACKEND_URL}/api/v1/${safePath}` +
    request.nextUrl.search;

  try {
    const backendResponse = await fetch(url, {
      method: request.method,
      headers,
      body: ['GET', 'HEAD'].includes(request.method)
        ? undefined
        : await request.text(),
      cache: 'no-store',
      redirect: 'error',
    });

    // Handle login and refresh without exposing tokens to JS.
    if (
      (isLogin || isRefresh) &&
      backendResponse.ok
    ) {
      const data = await backendResponse.json();

      const cookieHeader =
        backendResponse.headers.get('set-cookie') || '';

      const refreshMatch = cookieHeader.match(
        /(?:^|,\s*)refresh_token=([^;]+)/
      );

      if (
        typeof data.access_token !== 'string' ||
        !refreshMatch
      ) {
        return NextResponse.json(
          { detail: 'Invalid authentication response' },
          { status: 502 }
        );
      }

      const response = NextResponse.json({
        authenticated: true,
      });

      response.cookies.set(
        ACCESS_COOKIE,
        data.access_token,
        {
          httpOnly: true,
          secure,
          sameSite: 'lax',
          path: '/',
          maxAge: 15 * 60,
        }
      );

      response.cookies.set(
        REFRESH_COOKIE,
        refreshMatch[1],
        {
          httpOnly: true,
          secure,
          sameSite: 'lax',
          path: '/',
          maxAge: 7 * 24 * 60 * 60,
        }
      );

      response.headers.set('Cache-Control', 'no-store');

      return response;
    }

    const response = new NextResponse(
      backendResponse.status === 204
        ? null
        : await backendResponse.text(),
      {
        status: backendResponse.status,
        headers: {
          'Content-Type':
            backendResponse.headers.get('content-type') ||
            'application/json',
          'Cache-Control': 'no-store',
        },
      }
    );

    if (isRefresh && backendResponse.status === 401) {
      response.cookies.delete(ACCESS_COOKIE);
      response.cookies.delete(REFRESH_COOKIE);
    }

    return response;

  } catch (error) {
    console.error('Backend proxy error:', error);

    return NextResponse.json(
      { detail: 'Backend service unavailable' },
      { status: 502 }
    );
  }
}

export {
  handler as GET,
  handler as POST,
  handler as PATCH,
  handler as PUT,
  handler as DELETE,
};