'use client';
// Who is logged in. /api/auth/state answers { multi_user, needs_setup, user }.
// One fetch per page load, shared by every component that asks.
import { useEffect, useState } from 'react';
import { api } from './api';

let cached = null;
let pending = null;

export function loadSession(force = false) {
  if (force) { cached = null; pending = null; }
  if (cached) return Promise.resolve(cached);
  if (!pending) {
    pending = api('/api/auth/state')
      .then((d) => { cached = d; return d; })
      .catch((e) => ({ multi_user: false, needs_setup: false, user: null, error: e.message }))
      .finally(() => { pending = null; });
  }
  return pending;
}

export function useSession() {
  const [s, setS] = useState(cached);
  useEffect(() => { let live = true; loadSession().then((d) => live && setS(d)); return () => { live = false; }; }, []);
  return s;
}

// Role helpers. Single-user mode (no accounts) behaves like an admin.
export const roleOf = (s) => (s?.multi_user ? s.user?.role : 'admin');
export const canEdit = (s) => roleOf(s) !== 'client';
export const isAdmin = (s) => roleOf(s) === 'admin';
