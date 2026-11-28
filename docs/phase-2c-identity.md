# Phase 2C: staged identity consolidation (development only)

## What this branch does
- Reuses the existing Supabase JS PKCE session on /paper. The bridge exchanges only an access token with the same-origin Flask endpoint; no provider token is added to Flask cookies, tables, URLs or logs. Existing browser Supabase session storage remains unchanged.
- Flask verifies the exact bearer token with the configured project's Auth /user endpoint, with HTTPS, bounded timeout and no redirects. It checks the returned authenticated non-anonymous user, confirmed email, subject, issuer, audience, role and expiry. User-editable metadata is never an entitlement source.
- Linking requires an already authenticated and email-verified North Signal account, a fresh correct North Signal password and a verified Supabase account with the same email. There is no automatic account creation or email-only linking. Apple relay emails that do not match the existing address are deliberately blocked from initial linking pending a separately reviewed ownership workflow (reviewed in `docs/phase-3d-apple.md`: still blocked, and the owner chooses whether to change it).
- One provider issuer/subject maps to one existing account; a local account can have only one mapping. The additive Alembic revision 0003_identity_links preserves existing account IDs, passwords, billing records, entitlements and browser/cloud portfolios. It has NOT been applied to a hosted database.
- Linked login uses the immutable subject mapping, rotates the Flask session contents, and expires at the earlier of token expiry or five minutes. The account's existing server-side entitlement record remains authoritative. Mapping and local session version are checked on each protected request. Linked sessions cannot perform POST account/billing/research changes; use the existing password sign-in for these operations. Local and provider session revocation are not yet fully unified; an already-issued bridge cookie can remain usable for reads until its short expiry, even if the provider session is revoked. No production cutover until strict server-side revocation and refresh behavior are designed and tested.
- Both feature switches default OFF. Existing password, mail, Stripe test and paper portfolio flows are retained. The paper-page sign-out action clears the local Flask session when the bridge is enabled, then signs out of the browser Supabase session; Flask sign-out alone does not clear the browser provider session. Complete unified logout and session refresh are future work.

## Configuration (names only)
NORTH_IDENTITY_BRIDGE=0
NORTH_IDENTITY_APPLE=0
SUPABASE_URL (approved project's canonical HTTPS origin)
SUPABASE_PUBLISHABLE_KEY (publishable browser key, not a secret/service-role key)
NORTH_SESSION_SECRET (stable server-only signing value, already required by existing app)
DATABASE_URL (approved server-only connection, never expose in browser)

Do not configure live values, enable flags or apply migrations without explicit authorization. The current free Render service does not establish durable Flask storage or an email worker. Do not rely on local SQLite for hosted customer accounts.

## Proposed hosted database boundary (not applied)
Before deployment, choose an unexposed private application schema and a dedicated least-privilege application DB role. Alembic and SQLAlchemy must use that schema consistently via an approved search_path; inspect ownership and existing relations first. Keep all account, identity-link, mail-queue, billing-event, usage and migration-history tables out of the public Data API. Deny PUBLIC, anon and authenticated direct access; verify effective grants and RLS for every table. The new PostgreSQL identity-links migration enables RLS with no client policies and revokes PUBLIC grants; this is defense in depth, not a substitute for the private-schema and role setup. Do not blindly apply earlier Alembic revisions to the Supabase public schema. Design a migration rehearsal with disposable PostgreSQL and an explicit backup/rollback and legacy-data reconciliation plan.

The existing paper_portfolios table remains public with owner-scoped RLS and intentional column grants: authenticated SELECT, INSERT(user_id, portfolios), UPDATE(portfolios, revision). Do not broaden these to table-level write or ownership-column update. The Phase 2B follow-up verified these column grants in the active Supabase project. Test isolation with two synthetic identities before hosted acceptance. No portfolio data was accessed or changed.

## Apple preparation
The opt-in button uses Supabase signInWithOAuth({provider: "apple", options: {redirectTo: location.origin + "/paper"}}) with the existing PKCE client. Before enabling, review Apple developer eligibility/cost, configure the Apple service ID and Supabase provider, register the Supabase Auth callback with Apple, and allowlist the exact approved /paper URL in Supabase. The Apple web OAuth client secret needs rotation per Apple's requirements (typically every six months); plan owner-controlled rotation. No Apple credentials or provider configuration were accessed. Do not treat UI preparation as a successful Apple login. The exact owner setup steps, the hidden-email rules and the mail-sender registration Apple requires are in `docs/phase-3d-apple.md`.
Official references:
- https://supabase.com/docs/guides/auth/social-sign-in/auth-apple
- https://supabase.com/docs/guides/auth/sessions/pkce-flow
- https://supabase.com/docs/reference/javascript/auth-getuser
- https://supabase.com/docs/guides/auth/jwts

## Acceptance gates
1. Run Platform checks manually on north-signal-phase-2c only after confirming included usage. Verify new identity tests on SQLite and disposable PostgreSQL, legacy migrations, existing SMTP/API mocks and browser checks. No live calls.
2. Review the bridge, session lifecycle, rate limits, login CSRF, cross-account conflicts, RLS, private schema/role design and Apple relay-email handling. Add full provider-backed PKCE browser tests in a separately approved test environment.
3. Plan account recovery/unlink, new user provisioning, session refresh and strict provider revocation; preserve paid entitlements during migration and keep billing mutations guarded. This branch is a transition slice, not a complete single sign-on cutover.
4. Separately approve database/secret configuration, provider-backed test, email delivery, Apple setup and any merge or deployment. No automatic production activation. Keep current live service unchanged.
