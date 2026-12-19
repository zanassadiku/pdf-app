import { h } from './dom';
import type { ToolOpt } from './tools-types';

let seq = 0;

/** "bottom-center" -> "Bottom Center". */
export const choiceLabel = (c: string) => c.replace(/-/g, ' ').replace(/(^|\s)(\S)/g, (_m, sp: string, ch: string) => sp + ch.toUpperCase());

const str = (v: unknown) => (v === undefined || v === null ? '' : String(v));

/**
 * One labelled control per tool option. The form owns its inputs after the first render (typing never rebuilds it),
 * and applies the visibility rule itself: an option named like another select option's choice is shown only while
 * that choice is selected (split: `ranges` for mode=ranges, `every` for mode=every).
 */
export function renderOptions(
  options: ToolOpt[],
  values: Record<string, unknown>,
  onChange: (name: string, value: unknown) => void,
): HTMLElement {
  const form = seq++;
  const id = (name: string) => `opt${form}-${name}`;
  const fields = new Map<string, HTMLElement>();
  const names = new Set(options.map(o => o.name));
  // dependent option name -> [select option name, choice that shows it]
  const shownBy = new Map<string, string>();
  for (const o of options) {
    if (o.kind !== 'select') continue;
    for (const c of o.choices) if (c !== o.name && names.has(c)) shownBy.set(c, o.name);
  }
  const current: Record<string, unknown> = { ...values };
  const applyVisibility = () => {
    for (const [dep, sel] of shownBy) {
      const f = fields.get(dep);
      if (f) f.hidden = str(current[sel]) !== dep;
    }
  };
  const change = (name: string, value: unknown) => {
    current[name] = value;
    onChange(name, value);
    applyVisibility();
  };

  const field = (o: ToolOpt): HTMLElement => {
    const cid = id(o.name);
    const helpId = o.help ? `${cid}-help` : undefined;
    const common = { id: cid, name: o.name, 'aria-describedby': helpId, required: o.required, 'aria-required': o.required ? 'true' : undefined };
    const label = h('label', { for: cid }, h('span', {}, o.label), o.required ? h('span', { class: 'req' }, h('span', { 'aria-hidden': 'true' }, '*'), h('span', { class: 'sr' }, ' (required)')) : null);
    const help = o.help ? h('p', { class: 'help', id: helpId }, o.help) : null;
    let control: HTMLElement;
    switch (o.kind) {
      case 'bool': {
        const box = h('input', { ...common, type: 'checkbox', onchange: (e: Event) => change(o.name, (e.target as HTMLInputElement).checked) });
        box.checked = values[o.name] === true;
        return h('div', { class: 'opt check' }, box, label, help);
      }
      case 'select': {
        const sel = h('select', { ...common, onchange: (e: Event) => change(o.name, (e.target as HTMLSelectElement).value) },
          ...o.choices.map(c => h('option', { value: c }, choiceLabel(c))));
        if (o.choices.includes(str(values[o.name]))) sel.value = str(values[o.name]);
        control = sel;
        break;
      }
      case 'int':
      case 'float': {
        const num = h('input', {
          ...common, type: 'number', inputmode: o.kind === 'int' ? 'numeric' : 'decimal', step: o.kind === 'int' ? '1' : 'any',
          min: o.min ?? undefined, max: o.max ?? undefined,
          oninput: (e: Event) => {
            const raw = (e.target as HTMLInputElement).value.trim();
            change(o.name, raw === '' || Number.isNaN(Number(raw)) ? undefined : Number(raw));
          },
        });
        num.value = str(values[o.name]);
        control = num;
        break;
      }
      case 'password': {
        const pw = h('input', {
          ...common, type: 'password', autocomplete: 'new-password', spellcheck: 'false', maxlength: o.max_len,
          oninput: (e: Event) => change(o.name, (e.target as HTMLInputElement).value),
        });
        pw.value = str(values[o.name]);
        const toggle = h('button', { type: 'button', class: 'reveal', 'aria-pressed': 'false', 'aria-controls': cid }, 'Show');
        toggle.addEventListener('click', () => {
          const show = pw.type === 'password';
          pw.type = show ? 'text' : 'password';
          toggle.setAttribute('aria-pressed', String(show));
          toggle.textContent = show ? 'Hide' : 'Show';
        });
        control = h('span', { class: 'pw' }, pw, toggle);
        break;
      }
      default: { // text, pages
        const txt = h('input', {
          ...common, type: 'text', maxlength: o.max_len, spellcheck: 'false',
          placeholder: o.kind === 'pages' ? '1-3,5,8-' : undefined, autocomplete: 'off',
          oninput: (e: Event) => change(o.name, (e.target as HTMLInputElement).value),
        });
        txt.value = str(values[o.name]);
        control = txt;
      }
    }
    return h('div', { class: `opt k-${o.kind}` }, label, control, help);
  };

  for (const o of options) fields.set(o.name, field(o));
  applyVisibility();
  return h('div', { class: 'opts topts' }, ...fields.values());
}
