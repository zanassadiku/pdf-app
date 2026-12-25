export type Route =
  | { name: 'home' } | { name: 'convert' }
  | { name: 'login' } | { name: 'signup' } | { name: 'account' } | { name: 'how' }
  | { name: 'terms' } | { name: 'privacy' } | { name: 'notfound' };

const PAGES: Record<string, Route> = { '#/convert': { name: 'convert' }, '#/how': { name: 'how' }, '#/terms': { name: 'terms' }, '#/privacy': { name: 'privacy' }, '#/login': { name: 'login' }, '#/signup': { name: 'signup' }, '#/account': { name: 'account' } };

export function parseHash(hash: string): Route {
  if (hash === '' || hash === '#' || hash === '#/') return { name: 'home' };
  const page = Object.prototype.hasOwnProperty.call(PAGES, hash) ? PAGES[hash] : undefined;
  return page ?? { name: 'notfound' };
}

export function hashFor(route: Route): string {
  switch (route.name) {
    case 'convert': return '#/convert';
    case 'login': return '#/login';
    case 'signup': return '#/signup';
    case 'account': return '#/account';
    case 'how': return '#/how';
    case 'terms': return '#/terms';
    case 'privacy': return '#/privacy';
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
