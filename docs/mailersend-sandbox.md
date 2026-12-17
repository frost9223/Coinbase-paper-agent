# MailerSend account email rehearsal

## Run offline now

Use the [project virtual environment](../README.md#run-the-development-version) at the repository root.
Only the dependencies are needed. Leave the development server stopped.

```sh
python tests/mailersend_trial.py
```

The rehearsal needs no arguments or credentials. Flask test clients use fresh SQLite storage
and an in-process MailerSend substitute. Two one-shot worker runs exercise verification, password
reset and expiry of the first session without network access, SMTP or inbox delivery.
A pass ends with **Two simulated requests. Zero emails sent.** The temporary account and
queue disappear when the script exits. **Stop here for preparation.**

The trial uses the HTTPS API because [Render Free](https://render.com/docs/free#other-limitations)
blocks common outbound SMTP ports and does not support one-off jobs. An isolated trial leaves
[hosted worker operation and delivery](invitation-only-beta.md#check-account-email-before-enabling-invitations)
open for separate approval and testing.

## Future two-message trial with owner approval

**Sandbox delivers real mail.** This guide grants no provider access. Before any setup or send,
obtain separate approval for the Sandbox account, sender, temporary token, one owner-controlled
inbox and two messages at zero cost. Leave the hosted service and its queues untouched.

1. Choose **Go to Sandbox** below the trial offer. Confirm **Sandbox** and skip payment details.
   Under **Email → Domains**, use the [assigned test domain](https://www.mailersend.com/help/getting-started)
   for the sender, such as `hello@YOUR_TEST_DOMAIN`. Check [Sandbox limits](https://www.mailersend.com/help/sandbox-mode-and-the-professional-trial)
   and remaining capacity. The test domain allows two unique recipients. Use one inbox throughout.
2. Under [Developer Tools → API tokens](https://www.mailersend.com/help/managing-api-tokens), choose
   **Create new token**, name it, select only the test domain and choose
   **Custom access → Email → Full access**. Disable all other permissions.
   Stop if the single Sandbox token slot is occupied. Leave **Expiration date** blank for a 24-hour
   token. Tap **Generate token** and store it directly in an approved secret store.
3. Start with a clean local environment. Share a new temporary SQLite file and a fresh random
   session secret between web and worker. Apply migrations only to this disposable file. Use the
   [MailerSend settings](../README.md#optional-mailersend-https-account-mail) for both processes.
   Use `NORTH_SAMPLE_ONLY=1`, `NORTH_BETA_INVITE_ONLY=0`, `NORTH_STRIPE_TEST=0` and
   `NORTH_LOCAL_HTTP=1` and `FLASK_SKIP_DOTENV=1`. Keep all other integrations off. Run
   `python -m flask --app web run --host 127.0.0.1 --no-reload` without a public tunnel.
   The worker can process up to 20 jobs. Never use `--watch`. Stop the web process before each
   worker run. Confirm the **entire queue** contains just the expected job for the approved
   inbox. Restart the web process with the same settings to redeem each code.
4. In the first browser, open `/register` and tap **Create free account** once. Run
   `python -m flask --app web deliver-account-mail` once. Enter the inbox code under
   **Account → Verify email** within 24 hours. Confirm **Email verified**.
5. In a private browser window, choose **Sign in → Forgot your password? → Request recovery code**.
   Run the same worker once. Enter the second code and a new password within 20 minutes.
   Tap **Change password**. Reload `/account` in the first browser and confirm it requires sign-in.
   Check that the new password works.

On failure, timeout or missing mail, stop. A retry could send a duplicate and
[HTTP 202](https://developers.mailersend.com/api/v1/email) can arrive without delivery.
Revoke the trial token after the test or an early stop. Close the local processes and discard
only the temporary trial workspace. Keep only the revision, UTC time, inbox outcomes and session
results in private notes. Exclude addresses, codes, credentials, message IDs and screenshots.
