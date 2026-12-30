import { NextRequest, NextResponse } from 'next/server';
import { dashboardLoginPath } from '@/lib/dashboardRedirect';

export function middleware(request: NextRequest) {
  const accessToken =
    request.cookies.get('access_token')?.value;

  const refreshToken =
    request.cookies.get('refresh_token')?.value;

  if (!accessToken && !refreshToken) {
    return NextResponse.redirect(
      new URL(dashboardLoginPath(request.nextUrl.pathname + request.nextUrl.search), request.url)
    );
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/dashboard/:path*'],
};