# Optional accounts: design

Status: draft for review (2026-12-22). Branch: `feat/conversion-engine`.

## 1. Goal

Add **optional** accounts. Anyone can still convert with no account, exactly as today. People who log in get:

- a **history** of their conversions,
- **higher limits** (bigger uploads, more jobs per minute),
- **longer file retention** (24 hours instead of 1 hour).

Login is email + password. There is no email verification and no password reset (no email server exists). The product is free, Dockerised and runs from the owner's PC; nothing here adds a paid or third-party service.

## 2. Decisions already made by the owner

| Topic | Decision |
|---|---|
| Login method | Email + password only |
| Perks | History, higher limits, files kept 24 h |
| Anonymous use | Unchanged: no account, 1 h retention, current limits |
| Branch rules | Commit locally; no push, merge or PR without an explicit yes |

## 3. Non-goals

- Email verification, password reset, magic links, Google or other social login.
- Roles, admin screens, teams, billing.
- Sharing links between users, or listing other people's jobs.
- Changing how anonymous jobs, the tunnel or the Android app work, apart from the shared footer text.
- Multi-instance scaling. One `api` process and one SQLite file are assumed.

## 4. Architecture

```
browser/WebView ──cookie──▶ nginx(web) ──▶ api ──▶ redis (jobs, rate limits, lockouts)
                                            │
                                            └──▶ SQLite on its own volume `accounts`
                                                 (users, sessions, job_history)
worker ──▶ data volume (job files)        cleanup ──▶ data volume (reads per-job expiry marker)
```

- **Storage.** One SQLite file (`/accounts/accounts.db`, WAL mode) on a new named volume `accounts`, mounted **only into `api`**. `api` is `read_only: true`, so the volume is its only writable place for this data. The worker and cleanup do not get it.
- **Why not Redis.** Redis runs with persistence off (`--save "" --appendonly no`), so accounts and history would vanish on restart.
- **Passwords.** `hashlib.scrypt` from the standard library (no new dependency), per-user random 16-byte salt, parameters `n=2**15, r=8, p=1`, stored as `scrypt$n$r$p$salt$hash` (base64). Comparison with `hmac.compare_digest`. Unknown email runs a dummy scrypt so timing does not reveal whether an account exists.
- **Email.** Trimmed and lowercased, max 254 chars, must contain one `@` with text on both sides. Unique index. Password 8 to 128 characters.
- **Sessions.** On login the server creates 32 random bytes, sends them as the cookie `cv_session`, and stores only `sha256(token)` plus user id, created and expiry (30 days). Logout and account deletion remove the row. Expired rows are purged opportunistically on login.
- **Cookie.** `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age=2592000`. `Secure` is set by `CONVERTER_COOKIE_SECURE` (`auto` default: Secure when the request arrived over https, judged from the scheme or from a trusted `X-Forwarded-Proto`; `true`; `false`). The tunnel serves https, `http://127.0.0.1:8090` serves http, so `auto` is required. The plan must verify the header actually reaches the api through cloudflared and nginx.
- **CSRF.** `SameSite=Lax` stops cross-site POSTs from carrying the cookie. As a second layer, every state-changing request that carries the session cookie must have an `Origin` (or, failing that, `Referer`) header whose host equals the request `Host`; otherwise 403. Auth bodies are JSON only.
- **CSP and web rules.** No change to the strict CSP. The login pages use the existing `h()` DOM helper, `textContent`, no innerHTML, no inline styles or handlers, and no new hex colour tokens.

## 5. API

All under `/api`. Errors use the existing `{"detail": "..."}` shape. Messages are generic where enumeration matters.

| Method and path | Body | Result |
|---|---|---|
| `POST /auth/signup` | `{email, password}` | 201 `{user: {id, email}}` and sets the cookie. 409 if the email exists. 422 on a bad email or password. |
| `POST /auth/login` | `{email, password}` | 200 `{user}` and sets the cookie. 401 `Wrong email or password.` for a bad pair or unknown email. 429 when locked out or rate limited. |
| `POST /auth/logout` | none | 204, deletes the session row, clears the cookie. Always 204. |
| `GET /auth/me` | none | 200 `{user, limits}` or 200 `{user: null, limits}` when logged out. `limits` holds the effective `max_upload_mb` and `retention_hours` so the UI can show them. |
| `DELETE /auth/account` | `{password}` | 204. Deletes the user, sessions and history rows. Their job files are left to the normal expiry. 401 on a wrong password. |
| `GET /me/jobs` | none | 200 `{jobs: [{id, name, kind, status, created_at, expires_at}]}`, newest first, max 100. 401 when logged out. |
| `DELETE /me/jobs/{id}` | none | 204. Deletes the caller's own job: its Redis hash, its files and its history row. 404 if it is not theirs (same answer as not existing). |

**Rate limits and lockout** (Redis counters, same style as `deps.rate_limit`):

- Signup and login together: at most 20 attempts per IP per hour, keyed with the existing IPv4/IPv6-/64 helper. 429 beyond that.
- Failed logins per email: 5 failures within 15 minutes lock that email for 15 minutes (429 `Too many attempts. Try again later.`). A success clears the counter. The lock applies even to the correct password while active, and it applies to unknown emails the same way so it reveals nothing.

## 6. Linking jobs to accounts

`POST /api/jobs` and the PDF tool upload endpoint both create jobs. A new optional dependency `current_user` reads the cookie and returns the user or `None`. It never raises for a missing or invalid cookie.

- **Anonymous (`None`):** behaviour is byte-for-byte what it is now.
- **Logged in:**
  - the job is created with `job_ttl_seconds = user_job_ttl_seconds` (86 400),
  - the job directory gets a `.keep_until` marker (see section 7),
  - a `job_history` row is inserted (`job_id`, `user_id`, `name`, `kind`, `created_at`, `expires_at`, with the source file name sanitised by the existing `safe_stem`),
  - the status shown in history is read live from Redis when the job still exists, and `expired` otherwise.
- **Access to a job stays by its unguessable 32-hex id**, as today (status, events and download are not owner-checked). Only history listing and deletion are owner-scoped. This is a deliberate choice: the link can be shared and the anonymous flow keeps working.

## 7. Retention

Today the cleanup service sweeps job folders older than a single global `job_ttl_seconds`, using only the data volume. It has no Redis access, so it cannot look up a job's expiry.

- At creation, a job for a logged-in user gets a file `.keep_until` in its folder holding the unix expiry time. Anonymous jobs get none.
- `purge_expired` reads `.keep_until` when present (a regular file, not a symlink, parsed as a float, clamped to at most `now + user_job_ttl_seconds` so a bad value cannot keep files forever). With the marker, the folder is removed once `now > keep_until`. Without it, the existing age rule applies. A missing, unreadable or invalid marker falls back to the existing rule.
- The Redis job hash uses the longer TTL for users, so status and download keep working for 24 hours. The `get_job` `expires_at` check already follows the stored value.
- Deleting a job early (`DELETE /me/jobs/{id}`) removes the folder directly with the existing safe job-dir helper.
- History rows whose `expires_at` is more than 1 day old are deleted whenever `GET /me/jobs` runs, so the table stays small.

## 8. Limits

New settings (all with defaults, all overridable by `CONVERTER_*` environment variables):

| Setting | Anonymous (current) | Logged in |
|---|---|---|
| Max upload | `max_upload_mb` = 200 | `user_max_upload_mb` = 400 |
| Jobs per minute | `rate_limit_per_minute` = 30 | `user_rate_limit_per_minute` = 60 |
| Retention | `job_ttl_seconds` = 3600 | `user_job_ttl_seconds` = 86400 |

- A logged-in user's rate-limit key is `user:<id>` instead of the IP.
- The nginx upload limit (`client_max_body_size`) must rise to cover the larger cap (about 420 MB). The implementation plan must check that the `webupload` volume and the `spool` and `data` volumes have the room, and that `check_capacity` (minimum free disk) still protects the host. Larger files and 24-hour retention raise disk use. This is the main operational cost of the feature and is called out in the docs.

## 9. Web UI

- **Header.** A **Log in** button on the right, before the theme toggle. When logged in it shows the email in a small account menu (My account, Log out). Hidden-nav rules on narrow screens do not apply; the button stays visible on phones.
- **Pages (hash routes, same router).** `#/login`, `#/signup`, `#/account`.
  - Login and signup: one centred glass card, email and password fields, a link to switch between them, inline error text with `role="alert"`, a busy state on the button. The signup page states plainly: "There is no password reset. If you forget it, the account cannot be recovered."
  - Account: the effective limits, the history list (name, kind, date, status, **Download** when done and not expired, **Delete**), a **Log out** button and a **Delete account** control that asks for the password.
- **State.** The session is read once at startup with `GET /auth/me`. Pages that need a login redirect to `#/login` when logged out. After login the user returns to the page they came from (default home).
- **Anonymous flow.** Untouched. No prompt to log in appears during conversion.
- **Footer.** The bottom line becomes: "Free. No account needed. Files are deleted after 1 hour, or after 24 hours for logged-in users." The existing wording about the 1-hour promise elsewhere in the UI is updated so it stays true.
- **Accessibility and motion.** Labels on all fields, correct `autocomplete` values (`email`, `current-password`, `new-password`), focus moves to the first error, and animations respect `prefers-reduced-motion`.

## 10. Android and iPhone

Both use the same web app. The Android WebView keeps cookies, so login works the same. Because the tunnel address changes each time it is restarted, a login belongs to one address; after the address changes people log in again. The phone test checklist in `docs/` gets login and logout steps. The Android code does not change.

## 11. Risks and honest limits

- **No password recovery or email check.** Anyone can sign up with someone else's address. Accepted for now; documented on the signup page and in the docs.
- **Data lives on the owner's PC.** The `accounts` volume is as private and as backed up as that PC. Documented; a backup note is added to the README.
- **Disk use goes up** (bigger files, 24 h retention). Mitigated by `check_capacity` and documented.
- **Signup reveals whether an email is registered** (409). The alternative needs email. Accepted. Login does not reveal it.
- **One SQLite writer.** Fine for one `api` process; the design must be revisited before running several.
- **Job ids still work as links** (section 6). Anyone with a 24-hour job link can fetch the result for 24 hours.

## 12. Testing

**Backend (pytest, in the existing style):**
- password hash and verify, including a wrong password and the dummy hash for an unknown email;
- signup (valid, duplicate, bad email, short and long password), login, logout, `me`, delete account;
- session expiry, a tampered cookie, and a cookie for a deleted user;
- lockout after 5 failures, clearing on success, the per-IP attempt cap, and that unknown emails are limited identically;
- Origin check on state-changing requests with a cookie (matching, mismatching and missing headers);
- cookie flags for `auto`, `true` and `false`;
- jobs: anonymous unchanged; logged-in jobs get the longer TTL, the `.keep_until` marker and a history row; the larger upload cap and the user rate-limit key;
- history isolation: user A never sees or deletes user B's jobs; delete removes files, Redis and the row;
- cleanup: marker honoured, clamped, symlink and garbage markers ignored, fallback to the age rule.

**Web (Vitest):** auth state module, login and signup forms (validation, error display, busy state), header button states, account page list and actions, redirect rules. **Playwright:** one logged-in flow, run once against the real stack.

**Manual, on the real stack:** sign up, convert a file, see it in history, download, delete, log out, wrong-password lockout, and the same over the tunnel in https.

## 13. Documentation changes

README and the Android guide: the login feature, the new volume and settings, the retention and limit table, the backup note, and the honest limits in section 11.

## 14. Out of scope for the first plan, possible later

Email verification and password reset (needs an email service), social login, per-user storage quotas, an admin view, and pinning the cookie to one origin for the tunnel.
