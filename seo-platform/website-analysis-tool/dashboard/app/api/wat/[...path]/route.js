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
  return new Response(await res.arrayBuffer(), { status: res.status, headers: outHeaders });
}

export async function GET(request, { params }) { return proxy(request, (await params).path); }
export async function POST(request, { params }) { return proxy(request, (await params).path); }
export async function PUT(request, { params }) { return proxy(request, (await params).path); }
export async function PATCH(request, { params }) { return proxy(request, (await params).path); }
export async function DELETE(request, { params }) { return proxy(request, (await params).path); }
