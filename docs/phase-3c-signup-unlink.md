# Phase 3C: Supabase sign-up, unlinking and recovery (development only)

Design agreed with the owner on 2026-11-28 (sign-up: create, and reclaim unverified unpaid accounts). Both identity switches stay OFF by default. No migration: nothing here touches a hosted database.

## Intent
A person who signed in through Supabase can get a research account without first registering by password, and can later remove or replace the Supabase link without locking themselves out.

## Decisions
- **Sign-up** (`POST /account/identity/sign-up`, bridge on, verified non-anonymous Supabase token, CSRF, rate limited): creates a North Signal account for the verified email and links it.
  - No account has that email: create one, verified now (Supabase already confirmed the mailbox), with a random password nobody knows, then open a bridge session.
  - An account has that email and is unverified, unlinked and has never been paid for (no Stripe customer, no checkout, no premium): reclaim it. Its password is replaced with a random one, its session version is bumped so its sessions and any pending emailed codes stop working, and it is verified and linked. Reason: a verified Supabase email proves who owns the mailbox, and a stranger who registered it first must not keep a password into it.
  - Any other existing account on that email (verified, paid, or already linked): refuse with 409 and say to sign in with the password and link. Nothing is changed.
  - The Supabase identity is already linked: behave as sign-in.
- **Unlink** (`POST /account/identity/unlink`, signed in, not a bridge session): needs the account password again and is rate limited. It deletes the link, which ends every linked session on the next request because each request checks the link. Linking a new identity works afterwards.
- **Recovery:** lost Supabase access means unlink, then link a new identity. A lost password uses the existing emailed-code reset (it also ends every session). A sign-up-created account has no known password, so it can only unlink after it sets one through that reset.

## Not in this slice
Apple Sign In (slice 4), hosted migrations, Supabase-side account deletion, and the existing weakness that whoever registers an email by password first keeps that password even after the real owner verifies the mailbox.

## Where it shows up
- Paper page, with a Supabase sign-in open: a "Create my research account" button next to Link and Open. It says why a step failed (an account already exists for this email, too many attempts, not linked yet).
- Account page, password sign-in only, when the account is linked: a "Remove linked sign-in" form that asks for the password. A refused attempt re-renders the page with the reason. Success returns to the account page with a notice.

## Limits and abuse controls
Sign-up: 5 attempts per email per 15 minutes on top of the existing 20 per address. Unlink: 5 attempts per account per 15 minutes, counted whether or not the password was right. The 409 for an existing email is not an account-existence leak, because the caller has already proved they own that mailbox through Supabase. Linked sessions still cannot POST account changes, so they cannot unlink or sign up again; `unlink_account` also refuses them itself.

## Tests
- `tests/test_platform.py` (`IdentityTests`): create with no known password and no mail queued; already-linked identity just signs in; an existing verified account is refused and left untouched; an unverified, unpaid account is reclaimed (squatter's sessions, password and pending emailed codes stop working); Stripe customer, checkout and premium each block reclaim; bridge off, missing CSRF, unconfirmed or anonymous token and a signed-in browser are refused; per-email limit; unlink removes the link, ends linked sessions and allows a new link; unlink needs a password session, the right password and CSRF; unlink limit and bridge-off; a sign-up-made account unlinks only after it sets a password by email; the account page shows the form only to a linked password session; `unlink_account` refuses a linked session without the write-block.
- `tests/bridge_session.mjs`: the failure messages.
- A one-off Chromium run with a stubbed Supabase client against the real app (not in the repo) passed 13/13: create from the paper page, the 409 message, link, wrong-password and right-password unlink, and the sign-in message after unlink.
