# Two-step sign-in (MFA), from LMS 2.12.15

Two-step sign-in asks for two things at each sign-in:
- your password;
- a 6-digit code from an authenticator app on your phone. This is TOTP: a new code every 30 seconds.

It closes audit item S22 (ASVS 5.0 6.3.3).

| Who | Two-step sign-in |
|---|---|
| Administrators | Required. They set it up at their next sign-in; there is no grace period. |
| Faculty | Required, as for administrators. |
| Teaching assistants and students | Optional. They can turn it on under My account › Two-step sign-in. |
| Demo personas | Exempt. They are entered only from the Demo Centre and never with a password. |

## Setting it up

The same steps apply on first sign-in and later.

1. Sign in with your password. A first-time teacher (for example, a new faculty member) first chooses their own password ("Step 1 of 2"). The LMS then opens **Two-step sign-in**; until it is set up, no other page opens.
2. Install a free authenticator app: Google Authenticator, Microsoft Authenticator, 2FAS or Aegis.
3. In the app, add an account and scan the QR code. If you cannot scan, choose "enter a setup key" and type the key shown under the code (time-based).
4. Type your password and the code the app shows, then press **Turn on two-step sign-in**.
5. **Save the ten recovery codes.** They are shown once. Keep them apart from your phone, printed or in a password manager.

Turning it on signs you out on every other device.

## Signing in

1. Type your email or username and your password.
2. On the **Second step** page, type the current code.

The second step must follow the password within 5 minutes. Each code works once. A wrong code makes the next try wait a little longer (5 seconds, then 10, up to 60).

From 2.12.17 there is also a hard limit. After **5 wrong codes in a row** you must type your password again. After **20 in a row** the second step is **locked for 24 hours**, and you and the owner admin get an email. An administrator can open it earlier with **Unlock login** on your Admin › People page, or reset two-step sign-in.

You also get an email whenever two-step sign-in is turned on, off or reset, when new recovery codes are made, and when your password is changed or reset.

## If your phone is lost or not with you

- **Use a recovery code.** On the second step page, type one of your recovery codes (`abcde-fghjk`) instead of the code. Each works once. After using one, make new codes under My account › Two-step sign-in. This needs your password and a code.
- **Phone and codes both lost.** Ask an administrator. Under Admin › People › (the person) › Two-step sign-in, they press **Reset two-step sign-in**. This needs their password, a typed confirmation and a fresh code from their own app. Only the owner admin can reset the owner's. The reset signs you out everywhere, and you set it up again at your next sign-in.
- **The only administrator is locked out.** This is the break-glass step, for the server operator only. On the server, run:

  ```sh
  cd /opt/agentic-se && docker compose exec app python -m app.cli mfa-reset --username ADMIN-USERNAME
  ```

  It removes the second factor and the recovery codes and ends the sessions. It is written to the audit log as `mfa_reset_cli`. The administrator then signs in with their password and sets up two-step sign-in again.

## For administrators: what else changed

- **Dangerous actions.** Archive, rollover, role change, delete, void, model switch and backup download now also ask for a fresh code from your app.
- **Turning it off.** Administrators and faculty cannot turn it off. Others can, with their password and a code.
- **Resetting a staff password** (2.12.17). For an admin, faculty member, TA or anyone with two-step sign-in, a password reset also needs your password, `RESET <username>` and a code.
- **Audit log.** Two-step events are recorded: `login_password_ok`, `login` (with `mfa: totp/recovery`), `mfa_failed` (with the count), `mfa_throttled`, `mfa_locked`, `mfa_locked_refused`, `mfa_secret_unreadable`, `mfa_enabled`, `mfa_disabled`, `mfa_recovery_regenerated`, `mfa_reset`, `mfa_reset_cli`, `keys_rotated_cli`.

## How it works

- **The secret.** It is sealed with a key derived from the server's key-encryption key (`AI_KEY_KEK`, HKDF; the AI key vault uses the KEK itself) and bound to the account's id. With `MFA_REQUIRED` on, the LMS refuses to start without a valid key. A secret being set up belongs to the browser session it was shown in, and is thrown away when the password changes.
- **Rotating the key.** Put the new key first: `AI_KEY_KEK=<new>,<old>`, restart, run `docker compose exec app python -m app.cli rotate-keys`, then remove `<old>`. If the stored secret cannot be opened, recovery codes still work.
- **Codes.** One 30-second step of clock drift either way is accepted. A step that has been used once, and anything before it, is refused, so a code cannot be replayed.
- **Recovery codes.** Each has 50 random bits and is stored only as an HMAC-SHA256 with a derived key (codes made before 2.12.17: SHA-256). Using one is atomic: two requests with the same code cannot both win.
- **The QR code.** It is drawn by the LMS itself (segno, SVG). The secret never goes to an outside service.
- **The half-done sign-in.** After the password, the session holds only a pending marker, not a signed-in user. The signed-in session (a new server-side row) is created only after the second step.
- **Development and tests.** `MFA_REQUIRED=0` switches the requirement off. The default is on.

## Later

WebAuthn and passkeys (a hardware or platform authenticator, ASVS L3) are planned as a later item.
