import { NextResponse, type NextRequest } from "next/server";

const PUBLIC = ["/welcome", "/unsubscribe"];

/**
 * Optimistic gate: no session cookie, no app. Only checks that the cookie exists (fast, runs on every request);
 * the backend validates the token on every data call and an invalid one lands back on /welcome.
 */
export function proxy(req: NextRequest) {
  const path = req.nextUrl.pathname;
  if (PUBLIC.some((p) => path === p || path.startsWith(`${p}/`))) return NextResponse.next();
  if (!req.cookies.get("mm_session")?.value) return NextResponse.redirect(new URL("/welcome", req.nextUrl));
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|icon.svg|favicon.ico|robots.txt).*)"],
};
