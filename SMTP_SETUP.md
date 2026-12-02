# Email verification setup

The sign-in flow already creates a one-time code and sends it through SMTP. Configure an SMTP sender before starting the app in production. Without SMTP, production requests now return an error instead of silently logging a code that users cannot receive. Development mode can still print codes to the server log.

## Docker Compose

1. Copy `.env.example` to `.env`.
2. Replace the example sender address and password with credentials from your email provider. For Gmail, use a provider-generated app password when the account supports it; do not use your normal account password. School-managed accounts may require the school's approved SMTP host or administrator permission.
3. Start or restart the app:

   ```sh
   docker compose up -d --build
   ```

The sample uses STARTTLS on port 587. For an SMTP provider that requires implicit TLS, set `SMTP_SECURITY=ssl` and use its SSL port, commonly 465. The allowed student email domain defaults to `g.nccu.edu.tw`; change `DX_EMAIL_DOMAIN` only if the school uses a different domain.

## Other hosting platforms

Add the same variables from `.env.example` in the host's environment-variable or secrets settings. Keep `DX_DEV_MODE` set to `0`. Do not commit `.env` or paste the SMTP password into source code.

## Confirm delivery

Open the login page, request a code for an allowed email address, and check the mailbox's inbox and spam folder. The API response reports `channel: smtp` after successful delivery. If delivery fails, the request returns HTTP 503 and the code is removed so the user can request another one. Server logs include SMTP connection errors but never print production codes or the SMTP password.
