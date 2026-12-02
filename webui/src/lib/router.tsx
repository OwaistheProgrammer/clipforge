// Tiny path router (the server answers every app path with index.html,
// so deep links like /job/<job>/<clip> work after a reload).
import {forwardRef, useEffect, useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent} from 'react';

export const BASE = '';

export type Route =
  | {page: 'videos'}
  | {page: 'job'; jobId: string; clipId: string | null}
  | {page: 'editor'; jobId: string; clipId: string}
  | {page: 'queue'}
  | {page: 'radar'}
  | {page: 'learn'}
  | {page: 'settings'}
  | {page: 'storage'};

const listeners = new Set<() => void>();
function emit() {
  for (const l of listeners) l();
}

// A page can hold back leaving (unsaved changes): the guard returns false to stay.
let guard: (() => boolean) | null = null;
export function setNavGuard(g: () => boolean): () => void {
  guard = g;
  return () => {
    if (guard === g) guard = null;
  };
}
let current = location.pathname + location.search;
window.addEventListener('popstate', () => {
  if (guard && !guard()) {
    history.pushState(null, '', current); // back button: stay
    return;
  }
  current = location.pathname + location.search;
  emit();
});

function subscribe(cb: () => void) {
  listeners.add(cb);
  return () => listeners.delete(cb);
}
const snapshot = () => location.pathname;

export function usePath(): string {
  return useSyncExternalStore(subscribe, snapshot);
}

export function parseRoute(path: string): Route {
  const rest = path.startsWith(BASE) ? path.slice(BASE.length) : path;
  const p = rest.replace(/^\/+/, '').split('/').filter(Boolean).map(decodeURIComponent);
  if (p[0] === 'job' && p[1] && p[2] && p[3] === 'edit') return {page: 'editor', jobId: p[1], clipId: p[2]};
  if (p[0] === 'job' && p[1]) return {page: 'job', jobId: p[1], clipId: p[2] || null};
  if (p[0] === 'queue') return {page: 'queue'};
  if (p[0] === 'radar') return {page: 'radar'};
  if (p[0] === 'learn') return {page: 'learn'};
  if (p[0] === 'settings') return {page: 'settings'};
  if (p[0] === 'storage') return {page: 'storage'};
  return {page: 'videos'};
}

export function useRoute(): Route {
  return parseRoute(usePath());
}

export const hrefVideos = () => `${BASE}/`;
export const hrefQueue = () => `${BASE}/queue`;
export const hrefRadar = () => `${BASE}/radar`;
export const hrefLearn = () => `${BASE}/learn`;
export const hrefSettings = () => `${BASE}/settings`;
export const hrefStorage = () => `${BASE}/storage`;
export const hrefJob = (jobId: string, clipId?: string | null) =>
  `${BASE}/job/${encodeURIComponent(jobId)}${clipId ? `/${encodeURIComponent(clipId)}` : ''}`;
export const hrefEditor = (jobId: string, clipId: string) => `${hrefJob(jobId, clipId)}/edit`;

export function navigate(href: string, {replace = false} = {}) {
  if (href === location.pathname + location.search) return;
  if (guard && !guard()) return;
  current = href;
  if (replace) history.replaceState(null, '', href);
  else history.pushState(null, '', href);
  emit();
}

// API calls, media files and downloads are real requests, everything else under / is a page of the app
const isInApp = (href: string | undefined) =>
  !!href && href.startsWith('/') && !href.startsWith('//') && !/^\/(api|media|vendor|assets)(\/|$)/.test(href);

/** Link used by every Astryx component (LinkProvider): in-app links change the page without a reload. */
export const RouterLink = forwardRef<HTMLAnchorElement, AnchorHTMLAttributes<HTMLAnchorElement>>(
  function RouterLink({href, onClick, target, ...rest}, ref) {
    const handle = (e: MouseEvent<HTMLAnchorElement>) => {
      onClick?.(e);
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      if (target && target !== '_self') return;
      if (!isInApp(href)) return;
      e.preventDefault();
      navigate(href!);
    };
    return <a ref={ref} href={href} target={target} onClick={handle} {...rest} />;
  },
);

export function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title;
  }, [title]);
}
