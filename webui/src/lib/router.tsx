// Tiny path router for the app under /v2/ (the server answers every /v2/... path with index.html,
// so deep links like /v2/job/<job>/<clip> work after a reload).
import {forwardRef, useEffect, useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent} from 'react';

export const BASE = '/v2';

export type Route =
  | {page: 'videos'}
  | {page: 'job'; jobId: string; clipId: string | null}
  | {page: 'queue'}
  | {page: 'settings'};

const listeners = new Set<() => void>();
function emit() {
  for (const l of listeners) l();
}
window.addEventListener('popstate', emit);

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
  if (p[0] === 'job' && p[1]) return {page: 'job', jobId: p[1], clipId: p[2] || null};
  if (p[0] === 'queue') return {page: 'queue'};
  if (p[0] === 'settings') return {page: 'settings'};
  return {page: 'videos'};
}

export function useRoute(): Route {
  return parseRoute(usePath());
}

export const hrefVideos = () => `${BASE}/`;
export const hrefQueue = () => `${BASE}/queue`;
export const hrefSettings = () => `${BASE}/settings`;
export const hrefJob = (jobId: string, clipId?: string | null) =>
  `${BASE}/job/${encodeURIComponent(jobId)}${clipId ? `/${encodeURIComponent(clipId)}` : ''}`;
/** The editor of the old page (the new one comes in a later phase). */
export const hrefOldEditor = (jobId: string, clipId: string) =>
  `/#/job/${encodeURIComponent(jobId)}/${encodeURIComponent(clipId)}/edit`;

export function navigate(href: string, {replace = false} = {}) {
  if (href === location.pathname + location.search) return;
  if (replace) history.replaceState(null, '', href);
  else history.pushState(null, '', href);
  emit();
}

const isInApp = (href: string | undefined) => !!href && (href === BASE || href.startsWith(`${BASE}/`));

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
