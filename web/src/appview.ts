import { backLink } from './backLink';
import { renderAccountPage, renderAuthPage, type AuthPageDeps } from './authPages';
import { h } from './dom';
import { focusHeading, focusNeedsRestore } from './focus';
import { renderHome, renderHowPage, type HomeDeps } from './home';
import { renderLegalPage } from './legal';
import { rememberReturn } from './returnTo';
import { hashFor, type Route } from './router';
import type { ToolsCatalog } from './tools-types';
import { createToolController } from './toolController';
import type { ToolApi } from './toolController';
import { createToolStore } from './toolState';
import { createToolView } from './toolView';
import { renderStatsBand, type SiteStats } from './stats';

export interface AppViewDeps {
  doc: Document;
  appView: HTMLElement;
  convertView: HTMLElement;
  mainEl: HTMLElement;
  fetchTools: () => Promise<ToolsCatalog>;
  toolApi: ToolApi;
  scrollTop: () => void;
  auth: AuthPageDeps;
  /** Site-wide totals for the band under the home tools; leave out to show no band. */
  fetchStats?: () => Promise<SiteStats>;
  /** The home page's upload card and format catalog. */
  home?: HomeDeps;
}

// notfound shares '#/' with home in hashFor; give it its own key so home <-> notfound counts as a navigation.
const key = (r: Route) => (r.name === 'notfound' ? '#/notfound' : hashFor(r));

export function createAppView(d: AppViewDeps) {
  const { doc, appView, convertView, mainEl } = d;
  let catalog: ToolsCatalog | null = null;
  let state: 'loading' | 'ready' | 'failed' = 'loading';
  let requested = false;
  let route: Route = { name: 'home' };
  let parked = false; // focus was parked on <main> because the page heading is not there yet
  let routed = false;
  let toolPage: { destroy(): void } | null = null; // the mounted tool page, torn down on every re-render

  const homeLink = () => backLink();
  // One request per 5 s at most: the home page re-renders when the tool list arrives.
  let statsAt = 0;
  let statsP: Promise<SiteStats> | null = null;
  let statsSeen = false; // count up only the first time the numbers arrive, not on every re-render
  const loadStats = () => {
    if (!statsP || Date.now() - statsAt > 5_000) {
      statsAt = Date.now();
      statsP = d.fetchStats!();
      statsP.then(() => { statsSeen = true; }, () => { statsP = null; });
    }
    return statsP;
  };

  function build(): void {
    if (route.name === 'home') {
      appView.append(renderHome(d.home));
      if (d.fetchStats) appView.append(renderStatsBand(loadStats, { animate: !statsSeen, poll: d.fetchStats }));
    } else if (route.name === 'tool') {
      const id = route.id;
      const tool = catalog?.tools.find(t => t.id === id);
      if (tool) {
        const store = createToolStore(tool);
        toolPage = createToolView(appView, createToolController(store, d.toolApi), store);
        doc.title = `${tool.title} · Convertly`;
        return;
      }
      const page = h('section', { class: 'tpage' }, homeLink());
      if (state === 'loading') page.append(h('p', { role: 'status' }, 'This tool is loading…'));
      else if (state === 'failed') page.append(h('p', { role: 'status' }, "Couldn't load the PDF tools."), h('button', { class: 'btn ghost', type: 'button', onclick: retry }, 'Try again'));
      else page.append(h('h1', { class: 'headline' }, 'Tool not found'), h('p', { class: 'sub' }, "We don't have a tool by that name."));
      appView.append(page);
    } else if (route.name === 'login' || route.name === 'signup') {
      appView.append(renderAuthPage(route.name, d.auth));
      doc.title = `${route.name === 'login' ? 'Log in' : 'Create account'} · Convertly`;
    } else if (route.name === 'account') {
      if (!d.auth.me.user) { rememberReturn('#/account'); doc.defaultView!.location.hash = '#/login'; return; }
      appView.append(renderAccountPage(d.auth));
      doc.title = 'My account · Convertly';
    } else if (route.name === 'how') {
      appView.append(renderHowPage(!!d.auth.me.user));
      doc.title = 'How it works · Convertly';
    } else if (route.name === 'terms' || route.name === 'privacy') {
      appView.append(renderLegalPage(route.name));
      doc.title = `${route.name === 'terms' ? 'Terms & Conditions' : 'Privacy Policy'} · Convertly`;
    } else if (route.name === 'notfound') {
      appView.append(h('section', { class: 'tpage' }, homeLink(), h('h1', { class: 'headline' }, 'Page not found'), h('p', { class: 'sub' }, "That page doesn't exist.")));
    }
  }

  function render(force: boolean): void {
    if (doc.activeElement !== mainEl) parked = false;
    const restore = force || focusNeedsRestore(doc, appView, parked ? mainEl : null);
    toolPage?.destroy(); // stops uploads/watchers and forgets files and passwords
    toolPage = null;
    appView.replaceChildren();
    build();
    if (restore && route.name !== 'convert') parked = !focusHeading(appView, mainEl);
  }

  function start(): void {
    if (requested) return;
    requested = true;
    state = 'loading';
    d.fetchTools().then(c => { catalog = c; state = 'ready'; }, () => { state = 'failed'; }).then(() => {
      if (route.name !== 'convert') render(false);
    });
  }
  function retry(): void {
    requested = false;
    start();
    render(false);
  }

  return {
    onRoute(r: Route): void {
      const changed = routed && key(r) !== key(route);
      routed = true;
      route = r;
      convertView.hidden = r.name !== 'convert';
      appView.hidden = r.name === 'convert';
      doc.title = r.name === 'convert' ? 'Convert a file · Convertly' : 'Convertly: free PDF tools and file converter';
      if (r.name !== 'convert') {
        if (state !== 'ready') start();
        render(changed);
      } else if (changed) {
        toolPage?.destroy();
        toolPage = null;
        appView.replaceChildren();
        parked = !focusHeading(convertView, mainEl);
      }
      if (changed) d.scrollTop();
    },
  };
}
