export type Route = { name: 'home' } | { name: 'convert' } | { name: 'tool'; id: string } | { name: 'notfound' };

const TOOL = /^#\/t\/([a-z0-9-]{1,40})$/;

export function parseHash(hash: string): Route {
  if (hash === '' || hash === '#' || hash === '#/') return { name: 'home' };
  if (hash === '#/convert') return { name: 'convert' };
  const m = TOOL.exec(hash);
  return m ? { name: 'tool', id: m[1]! } : { name: 'notfound' };
}

export function hashFor(route: Route): string {
  switch (route.name) {
    case 'convert': return '#/convert';
    case 'tool': return `#/t/${route.id}`;
    default: return '#/';
  }
}

export function createRouter(win: Window, onRoute: (r: Route) => void) {
  const current = () => parseHash(win.location.hash);
  const listener = () => onRoute(current());
  win.addEventListener('hashchange', listener);
  onRoute(current());
  return {
    go(route: Route) { win.location.hash = hashFor(route); },
    current,
    stop() { win.removeEventListener('hashchange', listener); },
  };
}
