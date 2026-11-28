# Phase 3B: one session for both sign-in methods (development only)

Both feature switches stay OFF by default. Nothing here is applied to a hosted database; there is no new migration.

## What changed
- **Refresh.** A research session started from the paper page (a "bridge" session) lasts five minutes. While the paper page is open and visible, the browser asks `POST /account/identity/refresh` every two minutes, sending the current Supabase access token as a bearer token and the page's CSRF token. The server verifies that token with Supabase again, checks it belongs to the same linked subject and issuer as the session, and extends the session to the earliest of: the token's expiry, five minutes from now, or eight hours after the sign-in started.
- **Absolute age.** `bridge_started` records the sign-in time. At eight hours the session is cleared and the person must open the linked research account again, however often the page refreshes.
- **Strict revocation.** If Supabase answers 401 for the token (signed out, revoked, disabled), the Flask session is cleared on the spot. A Supabase outage, timeout or other error never extends a session; it just stops it from being extended, so it lapses within five minutes.
- **Hidden tabs lapse.** The page does not refresh while hidden, so a forgotten tab stops keeping access alive.
- **One sign-out.**
  - Flask sign-out of a bridge session redirects to the paper page and leaves a short-lived `north_signed_out=1` cookie (120 s, `SameSite=Lax`, readable by script). The page signs out of Supabase locally, then clears the cookie. Only the exact cookie name counts; a query string or a similar-looking cookie does nothing. The cookie is always cleared when read, so a stale one cannot sign out a later sign-in.
  - Signing out of Supabase from the paper page (or another tab, or a revoked session) posts `/logout` for a live bridge session, then reloads.
  - The paper page's own Sign out button ends the Flask session first, then the Supabase one.
  - Password-only sessions behave as before and set no marker.

## What this does not do
- The server cannot learn of a revocation instantly without asking Supabase on every request. The bound is the five-minute session: revocation is noticed at the next refresh and always by expiry.
- A closed browser stops refreshing; the session lapses within five minutes.
- Refresh needs a live, matching bridge session. It cannot start one, switch to another subject, or revive an expired session.
- Bridge sessions still cannot POST account, billing or research changes, other than the allow-listed `logout`, `login`, `identity/sign-in` and `identity/refresh`.

## Limits and abuse controls
Refresh is rate limited per account (30 per 15 minutes). It is closed by default through the access gate at the signed-in level, and returns 404 when the bridge is not configured.

## Tests
- `tests/test_platform.py` (`IdentityTests`): refresh extends only up to the token, the five-minute window and the eight-hour cap; a session without a start time cannot be refreshed; provider revocation ends the session and an outage never extends it; refresh needs a matching live session; refresh fails when off, expired or unlinked; bridge logout hands off to the browser and password logout sets no marker; the paper page marks only a live bridge session.
- `tests/bridge_session.mjs` (imported by `tests/paper_regression.mjs`): refresh request shape, failing closed, interval and hidden-tab behavior, one end per failure, no overlap, logout, marker handling, and a check that the default timers work in a browser. That check exists because browsers throw "Illegal invocation" when `setInterval` is called as a method of another object, which Node accepts and which broke the paper page during real-browser testing.
