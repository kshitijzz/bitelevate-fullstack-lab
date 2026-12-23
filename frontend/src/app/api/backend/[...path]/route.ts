import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL =
  process.env.BACKEND_URL || 'http://localhost:8000';

const ACCESS_COOKIE = 'access_token';
const REFRESH_COOKIE = 'refresh_token';

const secure = process.env.NODE_ENV === 'production';

// Allow 10 MiB file content plus multipart headers and boundaries.
const MAX_MULTIPART_BYTES = 11 * 1024 * 1024;

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

class PayloadTooLarge extends Error {}

async function readBoundedMultipart(request: NextRequest): Promise<Uint8Array> {
  const declared = request.headers.get('content-length');
  if (declared && Number(declared) > MAX_MULTIPART_BYTES) {
    throw new PayloadTooLarge();
  }
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array(0);
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_MULTIPART_BYTES) {
        await reader.cancel().catch(() => {});
        throw new PayloadTooLarge();
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const result = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return result;
}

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

  const isAttachmentUpload =
    request.method === 'POST' &&
    path.length === 3 &&
    path[0] === 'tasks' && path[2] === 'attachments';

  const isAttachmentDownload =
    request.method === 'GET' &&
    path.length === 5 &&
    path[0] === 'tasks' && path[2] === 'attachments' &&
    path[4] === 'download';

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
    let body: BodyInit | undefined;
    if (!['GET', 'HEAD'].includes(request.method)) {
      if (isAttachmentUpload || contentType?.toLowerCase().startsWith('multipart/form-data')) {
        // Preserve exact bytes and the original multipart boundary.
        const bytes = await readBoundedMultipart(request);
        body = new Uint8Array(bytes).buffer;
      } else {
        body = await request.text();
      }
    }

    const backendResponse = await fetch(url, {
      method: request.method,
      headers,
      body,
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

    if (isAttachmentDownload && backendResponse.ok) {
      const responseHeaders = new Headers({
        'Content-Type': backendResponse.headers.get('content-type') || 'application/octet-stream',
        'Cache-Control': 'private, no-store',
        'X-Content-Type-Options': 'nosniff',
        'Content-Disposition': backendResponse.headers.get('content-disposition') || 'attachment',
      });

      // Stream binary downloads instead of decoding them as text.
      return new NextResponse(backendResponse.body, {
        status: backendResponse.status,
        headers: responseHeaders,
      });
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
    if (error instanceof PayloadTooLarge) {
      return NextResponse.json(
        { detail: 'Upload request exceeds the size limit' },
        { status: 413 }
      );
    }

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
