export type Theme = 'light' | 'dark';

export const nextTheme = (t: Theme): Theme => (t === 'dark' ? 'light' : 'dark');

export function currentTheme(doc: Document, win: Window): Theme {
  const set = doc.documentElement.dataset.theme;
  if (set === 'light' || set === 'dark') return set;
  void win; // the site starts dark whatever the device setting; only the toggle picks light
  return 'dark';
}

export function applyTheme(doc: Document, theme: Theme): void {
  doc.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem('theme', theme);
  } catch {
    /* storage unavailable: the choice lasts for this visit only */
  }
}

/** The switch shows where it will take you. */
export const toggleLabel = (t: Theme): string => (t === 'dark' ? 'Light ◑' : 'Dark ◐');
