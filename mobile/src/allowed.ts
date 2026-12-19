/**
 * The only servers the app will talk to or navigate to. `*.x` means at least one label before `.x`.
 * A custom domain needs a change here (and in the Android allow-lists), then a rebuild.
 */
export const ALLOWED_HOST_PATTERNS = ['*.trycloudflare.com', 'localhost', '10.0.2.2'] as const;

/** Hosts reachable over plain http (emulator / local testing only). Everything else needs https. */
const HTTP_HOSTS: readonly string[] = ['localhost', '10.0.2.2'];

export type ParsedServer = { ok: true; url: string; origin: string } | { ok: false; reason: string };

const fail = (reason: string): ParsedServer => ({ ok: false, reason });

function hostAllowed(host: string): boolean {
  return ALLOWED_HOST_PATTERNS.some(p => {
    if (!p.startsWith('*.')) return host === p;
    const suffix = p.slice(1); // ".trycloudflare.com"
    if (!host.endsWith(suffix)) return false;
    const prefix = host.slice(0, -suffix.length);
    return prefix.length > 0 && prefix.split('.').every(label => /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/.test(label));
  });
}

/**
 * Validate what the user typed (or what was saved earlier) and reduce it to an origin.
 * Never echoes the input back in `reason`, so typed credentials cannot end up on screen.
 */
export function parseServerUrl(input: string): ParsedServer {
  const text = input.trim();
  if (!text) return fail('Enter the address your computer shows.');
  if (/\s/.test(text)) return fail('The address can’t contain spaces.');

  let candidate = text;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) {
    // "javascript:…", "data:…" and friends: a scheme that is not followed by a port number.
    if (/^[a-z][a-z0-9+.-]*:(?!\d)/i.test(text)) return fail('Use an address that starts with https://.');
    candidate = `https://${text}`;
  }

  let url: URL;
  try {
    url = new URL(candidate);
  } catch {
    return fail('That doesn’t look like a web address.');
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return fail('Use an address that starts with https://.');
  if (url.username || url.password) return fail('Remove the user name and password from the address.');

  const host = url.hostname;
  if (!hostAllowed(host)) return fail('Use the trycloudflare.com address your computer shows.');
  if (url.protocol === 'http:' && !HTTP_HOSTS.includes(host)) return fail('Tunnel addresses must start with https://.');

  return { ok: true, url: url.origin, origin: url.origin };
}
