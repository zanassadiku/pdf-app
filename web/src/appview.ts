import { backLink } from './backLink';
import { renderAccountPage, renderAuthPage, renderForgotPage, renderResetPage, type AuthPageDeps } from './authPages';
import { h } from './dom';
import { focusHeading, focusNeedsRestore } from './focus';
import { renderHome, renderHowPage, type HomeDeps } from './home';
import { renderLegalPage } from './legal';
import { rememberReturn } from './returnTo';
import { hashFor, type Route } from './router';
import { renderStatsBand, type SiteStats } from './stats';

export interface AppViewDeps {
  doc: Document;
  appView: HTMLElement;
  convertView: HTMLElement;
  mainEl: HTMLElement;
  scrollTop: () => void;
  auth: AuthPageDeps;
  /** Site-wide totals for the band under the home upload card; leave out to show no band. */
  fetchStats?: () => Promise<SiteStats>;
  /** The home page's upload card. */
  home?: HomeDeps;
}

// notfound shares '#/' with home in hashFor; give it its own key so home <-> notfound counts as a navigation.
const key = (r: Route) => (r.name === 'notfound' ? '#/notfound' : hashFor(r));

export function createAppView(d: AppViewDeps) {
  const { doc, appView, convertView, mainEl } = d;
  let route: Route = { name: 'home' };
  let parked = false; // focus was parked on <main> because the page heading is not there yet
  let routed = false;

  const homeLink = () => backLink();
  // One request per 5 s at most, whatever the number of re-renders.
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
    } else if (route.name === 'login' || route.name === 'signup') {
      appView.append(renderAuthPage(route.name, d.auth));
      doc.title = `${route.name === 'login' ? 'Log in' : 'Create account'} · Convertly`;
    } else if (route.name === 'forgot') {
      appView.append(renderForgotPage(d.auth));
      doc.title = 'Forgot password · Convertly';
    } else if (route.name === 'reset') {
      appView.append(renderResetPage(route.token, d.auth));
      doc.title = 'Set a new password · Convertly';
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
    appView.replaceChildren();
    build();
    if (restore && route.name !== 'convert') parked = !focusHeading(appView, mainEl);
  }

  return {
    onRoute(r: Route): void {
      const changed = routed && key(r) !== key(route);
      routed = true;
      route = r;
      convertView.hidden = r.name !== 'convert';
      appView.hidden = r.name === 'convert';
      doc.title = r.name === 'convert' ? 'Convert a file · Convertly' : 'Convertly: free file converter';
      if (r.name !== 'convert') {
        render(changed);
      } else if (changed) {
        appView.replaceChildren();
        parked = !focusHeading(convertView, mainEl);
      }
      if (changed) d.scrollTop();
    },
  };
}
