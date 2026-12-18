/** Choose the first of several files and say so plainly. The name is untrusted: callers show it as text only. */
export function pickFiles(
  files: ArrayLike<File> | null | undefined,
  choose: (file: File) => void,
  note: (message: string) => void,
): void {
  const first = files?.[0];
  if (!first) return;
  note(files.length > 1 ? `One file at a time — using ${first.name}` : '');
  choose(first);
}

/** A tap on the drop area opens the picker, unless it landed on a control or the app is busy. */
export function dropClick(e: { target: EventTarget | null }, busy: boolean, open: () => void): void {
  if (busy) return;
  const t = e.target as Element | null;
  if (t?.closest?.('button, a, input, select, label')) return;
  open();
}
