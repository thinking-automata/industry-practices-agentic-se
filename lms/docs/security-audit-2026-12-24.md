# OrangeLMS security audit, 24 Dec 2026

Version audited: 2.12.13-rc.1 (commit b9931d7, the same as live).

## How the audit was done

Checklists:
- **agamm/claude-code-owasp** at 1ae29cb. It covers OWASP Top 10:2025, ASVS 5.0, the LLM Top 10 (2026) and the Agentic Top 10 (2026).
- **trailofbits/skills** at c8b8821, using `insecure-defaults`, `sharp-edges` (Python, auth, config, crypto), `static-analysis` and `supply-chain-risk-auditor`.

Method:
- Four read-only code reviews: authentication and sessions; access control; injection and files; AI, config and supply chain.
- Live checks: HTTP headers, TLS, open ports and the container user.
- `pip-audit` against `requirements.txt`.
- Each finding was traced from where the input enters to where it does harm. The two High findings were re-read in the source by hand.

## Findings

Status as of 2.12.14-rc.1 (24 Dec 2026). Still open: S9 Pillow (open upstream, not reachable; watched weekly). S22 fixed in 2.12.15; partly: S12 (breached-password check), S13 (first request in the access log), S21 (alerting).

Ordered by severity, highest first.

| ID | Sev | Title | OWASP / ASVS | Where | Status |
|---|---|---|---|---|---|
| S1 | **High** | Roster account takeover through sign-up. An unauthenticated attacker signs up with a not-yet-activated roster student's email. The attacker's password hash travels in the verify token, and `GET /verify` applies it. One click by the victim, or a mail scanner opening the link, is enough. The attacker can also spend the victim's 3-mails-per-hour quota first. | A07, ASVS 6.4 | `app/routes/auth.py:226-235`, `:269-279` | Fixed in 2.12.14: no password in any token; roster sign-up sends a "choose your password" link to the address (set by POST with CSRF); /verify GET only shows a confirm button; sign-up mails have their own quota (1/h). Test: test_v21214. |
| S2 | **High** | Shared AI answer cache can be poisoned. AI answers are cached for 6 h and shared across the whole role group (`general` scope: across all courses). The cache key keeps only `[a-z0-9]` and Bangla tokens. So a question that adds instructions in another script, or in punctuation, gets the same key as an innocent question. Classmates then receive the attacker's injected answer. | A06/A08, LLM01 Prompt Injection, ASI06 Memory & Context Poisoning | `app/assist/guide.py:213-235`, `app/assist/qcache.py:31-34` | Fixed in 2.12.14: AI answers cached per user (and course); only builtin/excerpt answers shared, keyed by the full normalised question; course in every scope. Test: test_v21214, test_v290. |
| S3 | Medium | Client IP can be spoofed. uvicorn runs with `--forwarded-allow-ips '*'` and nginx appends to `X-Forwarded-For`. That bypasses the per-IP limits on login, sign-up and forgot-password, and forges the IP in the audit log. The per-username hard lockout also lets anyone lock any account, including admins. | A07, ASVS 6.3.1 | `entrypoint.sh:7-8`, live nginx site line 14, `app/security.py:269` | Fixed in 2.12.14: uvicorn trusts X-Forwarded-For only from the Docker gateway; live nginx sends `$remote_addr`; per-username lockout replaced by growing delays (5 s to 60 s); sign-up and forgot counters in their own namespace. Test: test_v21214. |
| S4 | Medium | Logout does not end the session on the server. The session lives in a signed client cookie, and the 12 h idle timer slides with use, with no absolute maximum. | A07, ASVS 7.4.1, 7.3.2 | `app/security.py:61,153-171` | Fixed in 2.12.14: server-side session rows (migration 0028), deleted on logout and "sign out everywhere"; absolute limit SESSION_MAX_HOURS (24 h). Existing sessions end once at deploy. |
| S5 | Medium | When `auto_link_roster=False`, an unauthenticated sign-up deactivates the roster account. That branch also skips the password policy and the mail rate limit. | A07 | `app/routes/auth.py:219-225` | Fixed in 2.12.14: sign-up changes no existing account; with auto-link off, approval becomes pending only after the mailbox holder chooses a password (policy applied, sign-up mail quota). |
| S6 | Medium | A faculty member can take over a student account that has no memberships (for example, after an admin unenrolled it). The faculty member enrols it by email, then resets its password, because `account_control` treats the empty set as a subset. | A01, ASVS 8.2.2 | `app/routes/teacher.py:232-236,305-368` | Fixed in 2.12.14: no control over an account with no memberships; memberships made by linking an existing account are marked (course_members.linked) and give no reset rights. Test: test_v21214. |
| S7 | Medium | "Final" AI marking writes grades with no human check. It uses a model the app's own calibration marks as unsuitable, and the submission text can steer it. | A06, LLM01, ASI09 | `app/tasks.py:173-217` | Fixed in 2.12.14: "final" AI marks only when grading.calibrated() passes for the model; otherwise a draft. |
| S8 | Medium | `/assistant/ask` has no rate limit, and Redis is set to 48 MB with `noeviction`. One user can fill Redis, after which email and AI jobs fail for everyone. There is no daily per-user AI cap. | A06, LLM06 Unbounded Consumption | `app/routes/assist.py:139`, `deploy/docker-compose.yml` | Fixed in 2.12.14: per-minute limit on /assistant/ask; daily per-user AI cap (AI_DAILY_CAP=200, rolling 24 h); Redis `volatile-lru` (only keys with an expiry are evicted, queued jobs stay). |
| S9 | Medium | Dependencies have known CVEs (pip-audit): starlette 0.41.3 (live; Range-header and multipart DoS; fixed in 0.49.1 or later), python-multipart 0.0.20, cryptography 44.0.0, jinja2 3.1.5, markdown 3.7, fpdf2 2.8.2, pillow 13.0.0. There is no hashed lockfile, and the base image is not pinned by digest. | A03 | `requirements.txt`, `Dockerfile` | Fixed in 2.12.14, except Pillow: FastAPI 0.168.4 / Starlette 1.11.2, python-multipart 0.0.37, cryptography 51.0.1, Jinja2 3.1.6, Markdown 3.11.5, fpdf2 2.9.0; hashed requirements.lock; base image pinned by digest. **Pillow: open upstream, not reachable.** CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9): ImageMath integer divide/modulo crashes on INT32_MIN / -1, which needs a mode-I image from a crafted TIFF. PyPI's latest Pillow is 13.0.0, so no fix exists yet. The LMS cannot reach it: there is no `PIL` import in app/; Pillow is installed only because fpdf2 requires it; no installed package besides PIL itself uses ImageMath (grep of site-packages in the live container); uploads accept no TIFF. A weekly dependency check (2.12.16) emails the owner when a fixed Pillow ships; then requirements.lock is bumped, tested and deployed. |
| S10 | Medium | Formula injection in the gradebook XLSX. A student's `full_name` starting with `=` becomes a live formula. The CSV exports already use `SafeWriter`; this file does not. | A05, CWE-1236 | `app/grades.py:85-103` | Fixed in 2.12.14: every generated workbook (grade book, bulk report, quiz bank, course plan) goes through safe_workbook (no formula cells). |
| S11 | Low | The server accepts TLS 1.0 and 1.1. This comes from the server-wide `ssl_protocols` in `/etc/nginx/nginx.conf:33`, which affects other sites too. nginx also shows its version (`server_tokens` is on). | A04/A02 | live server | Fixed in 2.12.14 (LMS only): the orange-lms server block has `server_tokens off` (the header now says `nginx`, no version) and returns 426 for any request over TLS 1.0/1.1. /etc/nginx/nginx.conf and the other sites are unchanged (headers of three other sites compared before and after). Checked live: TLS 1.0 and 1.1 handshakes are already refused (alert 70, protocol version, also with a client at SECLEVEL=0), because the server's OpenSSL security level blocks them, so the 426 is a second layer; TLS 1.2 and 1.3 give 200. The repo's deploy/nginx-orange-lms.conf is now the live file. |
| S12 | Low | The common-password list has only 3 entries, and there is no breached-password check. | A07, ASVS 6.2.4, 6.2.12 | `app/security.py:41-52` | Fixed in 2.12.14: the 10,000 most common passwords (SecLists) are refused. Deferred: a breached-password check (needs an outside service). |
| S13 | Low | Reset tokens: old ones are not revoked on reset or password change, and tokens travel in query strings, so they end up in access logs. | A07, ASVS 14.2.1 | `app/routes/auth.py:150,328` | Fixed in 2.12.14: reset, setup and verify links revoked on reset and password change; the token leaves the address bar after the first request. Still in the nginx access log for that first request (single use, short-lived). |
| S14 | Low | No limit on guesses at the current password during re-authentication. | A07 | `app/routes/auth.py:136`, `security.py:252` | Fixed in 2.12.14: at most 5 wrong passwords per 15 min in re-authentication (dangerous admin actions, password change). |
| S15 | Low | Students removed from a course can still post in that course's feedback threads and private conversations. `/replies` POST also skips `read_only_guard`. | A01 | `app/convos.py:65`, `app/replies.py:52`, `app/routes/loop.py:65-90` | Fixed in 2.12.14: writing in feedback threads and conversations needs a current place in the course; /replies POST runs read_only_guard. |
| S16 | Low | The admin feedback CSV uses a plain `csv.writer` instead of `SafeWriter`. | A05 | `app/routes/feedbackops.py:138` | Fixed in 2.12.14: the admin feedback CSV uses SafeWriter. |
| S17 | Low | `student_id` goes unescaped into ZIP entry names, so an ID like `../` makes a zip-slip entry. | CWE-22 | `app/exports.py:43` | Fixed in 2.12.14: student IDs and file names are reduced to plain names in ZIP paths. |
| S18 | Low | Course plan import reads the whole upload before checking its size. XLSX files are parsed without defusedxml. | A06 | `app/routes/courseplan.py:306` | Fixed in 2.12.14: the course-plan upload is read only up to its limit; defusedxml installed (openpyxl uses it). |
| S19 | Low | The example `SECRET_KEY` (exactly 32 characters) passes the startup length check. Live uses a custom 64-character key. | A02 | `deploy/env.example:3`, `app/main.py:15` | Fixed in 2.12.14: the example key, placeholders and low-variety keys are refused at start-up; local/test keys only without COOKIE_SECURE. Live key checked: passes. |
| S20 | Low | The root cron `backup.sh` writes into a folder the app container can write, so a planted symlink could be followed. `model.sh` validates line by line. Both need app compromise first. | A08 | `deploy/backup.sh`, `deploy/model.sh` | Fixed in 2.12.14: backup.sh writes in a root-only folder and renames into place; model.sh refuses links and checks each value whole (no line injection into .env). |
| S21 | Low (L2) | Security logging gaps: failed logins and lockouts, logouts and 403 denials are not written to the audit log, and nothing alerts. | A09, ASVS 16.3 | `app/main.py:85-91` | Fixed in 2.12.14: failed logins, throttled logins, logouts and every 403 are written to the audit log. Deferred: alerting. |
| S22 | Info (L2) | No MFA for admin or faculty. | ASVS 6.3.3 | | Fixed in 2.12.15: TOTP two-step sign-in, required for admins and faculty, optional for others; replay blocked, sealed secret, local QR, hashed single-use recovery codes, rate-limited and audited second step, admin reset with step-up, CLI break-glass, step-up on dangerous admin actions (docs/two-step-sign-in.md). Later: WebAuthn/passkeys (L3). |
| S23 | Low | TA quiz-attempt marks are final, while TA assignment marks are provisional. This may be a deliberate choice. | A01 | `app/routes/teacher.py:624-660` | Decided, kept: TA quiz marks stay final. They correct answer-level marks of mostly auto-marked questions; every change is audited with before and after; students see them only after a teacher releases the results (the default "after release"); faculty can change them. Caveat: a quiz set to show results immediately shows a TA's manual mark at once. |

Info items, which are hardening rather than vulnerabilities:
- Redis has no password, but it is not published.
- The llama.cpp containers run as root.
- The committed nginx file is the plain-HTTP version from before certbot, so it differs from live.
- nginx has no `limit_req`.
- HSTS has no `includeSubDomains`.
- There is no Fernet key rotation (MultiFernet).
- AI messages have no retention limit.
- Repo HTML pages run under a looser CSP; only repo committers can reach this.

## Already in place

Checked in code and/or live:
- Argon2id password hashing, with a dummy-hash comparison so timing does not reveal accounts.
- Messages that do not reveal whether an account exists.
- Minimum password length 10, with no composition rules.
- Session rebuilt at login, and `session_version` bumped on every account change.
- CSRF token on every router that has POSTs.
- `safe_next` blocks open redirects.
- Hashed, single-use, expiring tokens.
- Re-authentication plus typed confirmation for dangerous admin actions.
- Live headers:
  - CSP `default-src 'self'` with no unsafe-inline and `frame-ancestors 'none'`
  - HSTS
  - `nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy`
  - session cookie HttpOnly, Secure and SameSite=Lax
  - HTTP redirects to HTTPS
- `/docs` and `/openapi.json` return 404.
- Generic error pages.
- App container runs as uid 10001.
- DB and Redis are not reachable from outside; the app listens on 127.0.0.1 only.
- Markdown sanitised: raw HTML is off, links are allow-listed, and the tests for script, onerror and javascript: links all came out clean.
- Every SQL `text()` call is a constant.
- No pickle, yaml, eval or shell calls.
- Uploads: allowed extensions, size caps, magic-byte checks, UUID names, path confinement, served as attachments.
- SSRF guard: https only, allow-listed hosts, public IPs only, IP pinned against DNS rebinding, redirects re-checked.
- AI key vault: Fernet, fails closed, bound to the owner's user id, keys shown masked and redacted from errors.
- $0 cost guard.
- AI drafts need teacher approval (except S7).
- Retrieval limited to the open weeks of the user's own course.
- Demo Centre is off unless `DEMO_CENTRE` is set.
