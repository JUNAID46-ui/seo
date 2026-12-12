// Server-side proxy to the WAT API (Next.js App Router route handler).
//
// The browser must never see WAT_API_TOKEN, so dashboard/lib/api.js calls
// this same-origin route (/api/wat/...) instead of the API directly, and
// this handler adds the token server-side from process.env.WAT_API_TOKEN
// (set on the dashboard service in docker-compose.yml, or in the shell
// for `next dev`). The upstream base is WAT_API_URL (http://api:8000 in
// Docker, http://localhost:8000 for local runs).
//
// Same paths, same JSON passthrough: /api/wat/api/sites becomes
// <WAT_API_URL>/api/sites, status code and body forwarded unchanged, so
// downloads (report.pdf, tasks.csv) work through the proxy too. A
// request with no token configured gets a 503 naming the fix, never a
// silent pass-through without auth.

const UPSTREAM = process.env.WAT_API_URL || 'http://localhost:8000';

// Hop-by-hop headers must not be forwarded to the browser.
const HOP_HEADERS = new Set([
  'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade', 'content-length',
  'content-encoding',
]);

function upstreamUrl(path, search) {
  const clean = (Array.isArray(path) ? path.join('/') : String(path || '')).replace(/^\/+/, '');
  return `${UPSTREAM.replace(/\/+$/, '')}/${clean}${search || ''}`;
}

// Login sessions (multi-user mode). The API hands out a signed session
// token on /api/auth/login and /api/auth/setup; the proxy keeps it in an
// httpOnly cookie, so page scripts can never read it, and sends it on as
// X-WAT-Session. Logout clears the cookie.
const SESSION_COOKIE = 'wat_session';
const SESSION_MAX_AGE = 12 * 3600;

function readCookie(request, name) {
  const raw = request.headers.get('cookie') || '';
  for (const part of raw.split(';')) {
    const [k, ...v] = part.trim().split('=');
    if (k === name) return decodeURIComponent(v.join('='));
  }
  return '';
}

function sessionCookie(value, maxAge) {
  const secure = process.env.WAT_COOKIE_SECURE === '1' ? '; Secure' : '';
  return `${SESSION_COOKIE}=${encodeURIComponent(value)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAge}${secure}`;
}

async function proxy(request, path) {
  const token = process.env.WAT_API_TOKEN;
  if (!token) {
    return Response.json(
      { detail: 'WAT_API_TOKEN is not set on the dashboard server. Set it in .env (generate one with: openssl rand -hex 32) and restart the dashboard.' },
      { status: 503 },
    );
  }
  const url = new URL(request.url);
  const headers = new Headers();
  const contentType = request.headers.get('content-type');
  if (contentType) headers.set('content-type', contentType);
  const accept = request.headers.get('accept');
  if (accept) headers.set('accept', accept);
  headers.set('authorization', `Bearer ${token}`);
  const session = readCookie(request, SESSION_COOKIE);
  if (session) headers.set('x-wat-session', session);
  const cleanPath = (Array.isArray(path) ? path.join('/') : String(path || '')).replace(/^\/+/, '');
  const method = request.method.toUpperCase();
  const hasBody = method !== 'GET' && method !== 'HEAD';
  let res;
  try {
    res = await fetch(upstreamUrl(path, url.search), {
      method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      signal: request.signal,
    });
  } catch (e) {
    const message = e?.name === 'AbortError' ? 'Request cancelled' : `WAT API is not reachable at ${UPSTREAM}: ${e?.message || e}`;
    return Response.json({ detail: message }, { status: 502 });
  }
  const outHeaders = new Headers();
  for (const [k, v] of res.headers.entries()) {
    if (!HOP_HEADERS.has(k.toLowerCase())) outHeaders.set(k, v);
  }
  let body = await res.arrayBuffer();
  if (cleanPath === 'api/auth/logout') {
    outHeaders.append('set-cookie', sessionCookie('', 0));
  } else if (res.ok && (cleanPath === 'api/auth/login' || cleanPath === 'api/auth/setup')) {
    // Move the token into the cookie and keep it out of the page.
    try {
      const data = JSON.parse(new TextDecoder().decode(body));
      if (data.token) {
        outHeaders.append('set-cookie', sessionCookie(data.token, SESSION_MAX_AGE));
        delete data.token;
        body = new TextEncoder().encode(JSON.stringify(data));
      }
    } catch { /* not JSON: pass through */ }
  } else if (res.status === 401 && session) {
    outHeaders.append('set-cookie', sessionCookie('', 0));
  }
  return new Response(body, { status: res.status, headers: outHeaders });
}

export async function GET(request, { params }) { return proxy(request, (await params).path); }
export async function POST(request, { params }) { return proxy(request, (await params).path); }
export async function PUT(request, { params }) { return proxy(request, (await params).path); }
export async function PATCH(request, { params }) { return proxy(request, (await params).path); }
export async function DELETE(request, { params }) { return proxy(request, (await params).path); }
