# Phase 3D: Apple Sign In (built, switched off)

Slice 4 of the identity roadmap, agreed with the owner on 2026-11-28 as "build it now, flag off, no spend". The Apple switch (`NORTH_IDENTITY_APPLE`) stays OFF by default. No migration. No Apple credential, key or account has been created, read or used. Turning it on is the owner's decision because Apple's developer membership costs $99 a year.

## Intent
Let a person start from Apple on the paper page and end up in the same research account system as every other sign-in, without making Apple a new way into anyone else's account.

## What the code does
- The paper page shows **Continue with Apple** only when the identity bridge is on and `NORTH_IDENTITY_APPLE=1` (button `#paper-apple`). It calls Supabase `signInWithOAuth({provider: "apple"})` and returns to `/paper` with the same PKCE session as Supabase email sign-in.
- From there everything is slices 2 and 3: the server verifies the bearer token with Supabase, then the person links, signs in, or creates an account. There is **no new endpoint**, so no access rule changed and nothing in `northsignal/access.py` moved.
- The Apple client secret lives only in Supabase. It never reaches this server, the repository or the browser.
- One change in this slice: a refused **Link existing account** now says why ("use the same email as your account. A hidden Apple email cannot be linked.") instead of "Could not continue". Script cache versions were bumped down the import chain (`paper.js` v17, `paper-account.js` v5, `bridge-session.js` v3).

## Hidden-email rules (tested, no code change needed)
Apple lets a person hide their address. Supabase then receives a random relay address (`...@privaterelay.appleid.com`, with newer ones issued on `...@private.icloud.com`). It can never equal an existing account's email, so:

| Situation | Result |
| --- | --- |
| Hidden address, no account has it | **Create my research account** makes a verified account for the lowercased relay address, with a random password nobody knows. Later sign-in follows the Supabase subject, not the address. |
| Hidden address, person already has an account under their real email | **Link** is refused (403) and **sign-in** says not linked. The only way in is a separate new account; the original is untouched. We do not link by email, and we did not loosen the same-email rule. |
| A second Apple identity arrives with the same hidden address | 409. Nothing changes, nothing is taken over. |
| Apple later issues the person a different address | The account keeps its address and the person still signs in; the subject is the identity. |
| Provider claims such as `user_metadata` or `app_metadata` | Ignored, as before. Only the confirmed, lowercased address and the subject count. |

Tests: `IdentityTests.test_apple_hidden_email_*` and `test_a_second_apple_identity_*` in `tests/test_platform.py`, plus the link message in `tests/bridge_session.mjs`. They passed on first run because slices 2 and 3 already implement these rules, so each was checked by deliberately breaking the production rule and watching it fail: link ignoring the address (fails), no lowercasing (fails), a second identity replacing the link (fails). With only the app-level takeover check removed, the one-link-per-account database constraint still stopped it, which is intended defence in depth.

### Decision left to the owner
A person who picks **Hide My Email** and already has an account cannot link it. They can choose **Share My Email** in Apple's sheet when the shared address matches their account, or they get a second account. Allowing a link on password proof alone for Apple hidden addresses would fix that, but it removes the same-email check from the link path, so it is not built. Say so if you want it, and it will get its own review.

## Limit that must be handled before enabling: mail to hidden addresses
An account made from a hidden address has no password. The only way to set one is the emailed reset code, and Apple's relay **bounces mail from any sender that is not registered with Apple**. Until the steps in "Register the mail sender with Apple" are done:
- that person cannot set a password, so cannot unlink, and cannot recover the account if they lose Apple access;
- the reset code never arrives, and our mailer will not know.

Apple requires the envelope sender (Return-Path / bounce) domain to be registered and pass SPF, or a DKIM signature aligned with the registered From domain. Registering is free once the membership exists (up to 32 sources for an individual).

## Owner runbook
Nothing below has been done. Do it in order; stop at any step that does not match your screen and send a screenshot. Portal labels come from Apple's and Supabase's current docs, not from a live account, so a label may differ slightly.

**0. Decide on the membership.** $99/year. Enroll at https://developer.apple.com/programs/enroll/ with an Apple Account that has two-factor on. Individual enrollment is enough.

**Apple Developer portal** (https://developer.apple.com/account/resources)
1. **Team ID.** Membership details, or the menu top right. Ten characters. Write it down.
2. **Identifiers → + → App IDs → App.** Description "North Signal", an explicit Bundle ID such as `com.northsignal.app`. Tick **Sign in with Apple** under Capabilities. Leave the server-to-server notification endpoint blank. Register.
3. **Identifiers → + → Services IDs.** Description "North Signal web", identifier such as `com.northsignal.web`. Register, open it, tick **Sign in with Apple**, press **Configure**:
   - Primary App ID: the one from step 2.
   - Domains and Subdomains: `<project-ref>.supabase.co`
   - Return URLs: `https://<project-ref>.supabase.co/auth/v1/callback`
   Save through to the end. `<project-ref>` is the first part of `SUPABASE_URL` in Render.
4. **Keys → +.** Name "North Signal Sign in", tick **Sign in with Apple**, Configure, pick the Primary App ID, Continue, Register. **Download the `.p8` now; Apple shows it once.** Write down the **Key ID**. Keep the file in your password manager, never in the repo, a chat or an email.
5. **Register the mail sender with Apple.** Services → **Sign in with Apple for Email Communication** → Configure → Email Sources → **+**. Add (a) the domain of `NORTH_MAIL_FROM` and (b) MailerSend's return-path domain for that sender, shown in MailerSend under Domains → your domain → DNS records. Add both exactly as shown. The table reports whether each passed the SPF check; if one fails, fix the SPF record MailerSend lists for it and re-check. This is what lets reset codes reach hidden addresses.

**Supabase** (dashboard → your project → Authentication)
6. **Providers → Apple.** Enable it. **Client IDs:** your Services ID, listed **first** (the web flow uses the first entry; an App ID there first makes web sign-in fail).
7. **Secret key.** Supabase's generator at https://supabase.com/docs/guides/auth/social-login/auth-apple builds it in your browser from Team ID, Services ID, Key ID and the `.p8`; the key does not leave your machine. **It does not work in Safari. Use Firefox or Chrome on a computer.** It signs an ES256 token (header key id = Key ID; issuer = Team ID; subject = Services ID; audience `https://appleid.apple.com`) that Apple limits to six months. Paste the result into the Apple secret field on that page and save.
8. **URL Configuration → Redirect URLs.** Add exactly `<NORTH_PUBLIC_ORIGIN>/paper`.

**Render**
9. Confirm `NORTH_IDENTITY_BRIDGE=1`, `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` are set, then set `NORTH_IDENTITY_APPLE=1`. The button appears after the next deploy.

**Check it (about five minutes, on your iPhone)**
- Paper page → **Continue with Apple** → Share My Email → you return to `/paper` signed in. Create or link.
- Repeat with a second Apple account using **Hide My Email**, create the account, sign out, use **Forgot password** with the hidden address and confirm the code arrives. That proves step 5.
- First-real-test unknown: Supabase must mark Apple users' email as confirmed, or the server correctly refuses them (401). I could not confirm that from documentation.

**Every 6 months: rotate the secret.** Put a calendar reminder at five months. Repeat step 7 and paste the new secret. If you miss it, Apple sign-in fails (invalid_client) while every other sign-in keeps working. No rotation is needed for a native-only app.

**Switching it off.** Set `NORTH_IDENTITY_APPLE=0` in Render. The button disappears. Existing links and accounts are not affected.

## Not verified
Nothing here has run against real Apple or Supabase. The server side is covered by tests with a stubbed Supabase token check; the browser side by earlier stubbed-client runs. Apple portal labels, MailerSend's return-path domain, whether Supabase confirms Apple emails, and real relay delivery are all open until the first live test.
