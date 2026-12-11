// Same-origin proxy to the WAT API (dashboard/app/api/wat/[...path]/route.js).
// The browser never talks to the API directly and never sees the API token:
// the proxy adds the Authorization header server-side. So API is a relative
// path, not an absolute URL, and every api() call and download link below
// goes through it (e.g. /api/wat/api/crawls/7/report.pdf).
export const API = '/api/wat';
// PDF Studio (document builder + document AI chat). Empty when the tool runs on its own.
export const STUDIO = process.env.NEXT_PUBLIC_STUDIO_URL || '';

// P3-06: client timeouts sit just above the server's own model budgets
// (chat 60 s total, review 90 s a call), so they only fire when the server
// itself is stuck past its budget. The stored-review read is a plain DB
// lookup and gets 30 s.
export const CHAT_TIMEOUT_MS = 70000;
export const REVIEW_TIMEOUT_MS = 100000;
export const REVIEW_LOAD_TIMEOUT_MS = 30000;

// FastAPI sends `detail` as a string for HTTPException but as a list of
// {loc, msg} objects for request validation (422). Showing the list raw
// gave "[object Object]"; this turns either form into one readable line.
export function errorText(detail) {
  if (!detail) return '';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((e) => {
      if (typeof e === 'string') return e;
      const field = Array.isArray(e?.loc) ? e.loc.filter((x) => x !== 'body' && x !== 'query').join('.') : '';
      return field ? `${field}: ${e?.msg || 'invalid'}` : (e?.msg || JSON.stringify(e));
    }).join('; ');
  }
  return detail.msg || JSON.stringify(detail);
}

// opts.timeout (ms) aborts the fetch when it fires; opts.signal lets the
// caller cancel it (unmount, or a new question). An abort throws an Error
// named AbortError: timedOut is set when the timeout fired, so callers can
// tell "the AI service is taking too long, try again" apart from a user
// cancel, which stays quiet.
export async function api(path, opts = {}) {
  const { timeout = 0, signal: outer, ...rest } = opts;
  const ctrl = new AbortController();
  let timedOut = false;
  const timer = timeout > 0 ? setTimeout(() => { timedOut = true; ctrl.abort(); }, timeout) : null;
  const onOuterAbort = () => ctrl.abort();
  if (outer) {
    if (outer.aborted) ctrl.abort();
    else outer.addEventListener('abort', onOuterAbort, { once: true });
  }
  try {
    const r = await fetch(API + path, { ...rest, signal: ctrl.signal, headers: { 'content-type': 'application/json', ...(rest.headers || {}) }, cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (r.status === 401 && d.code === 'login_required' && typeof window !== 'undefined' && !window.location.pathname.startsWith('/login')) {
      // Multi-user mode and no (or an expired) session: go to the login page.
      window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
    }
    if (!r.ok) throw new Error(errorText(d.detail) || `API error ${r.status}`);
    return d;
  } catch (e) {
    if (e?.name === 'AbortError') {
      const err = new Error(timedOut
        ? `Request timed out after ${Math.round(timeout / 1000)}s. The AI service is taking too long, try again.`
        : 'Request cancelled');
      err.name = 'AbortError';
      err.timedOut = timedOut;
      throw err;
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
    if (outer) outer.removeEventListener('abort', onOuterAbort);
  }
}

export const tone = (s) => (s >= 90 ? 'good' : s >= 50 ? 'avg' : 'bad');
export const CATS = ['Critical', 'Quick win', 'Strategic', 'Nice to have'];
