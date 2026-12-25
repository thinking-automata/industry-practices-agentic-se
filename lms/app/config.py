"""Settings from environment variables (secrets live only in the server's .env file)."""
import os


def _bool(name, default):
    """2.12.17 (L-3): only clear words; a typo such as 'ture' stops the app instead of silently meaning False."""
    raw = os.environ.get(name)
    v = (raw if raw is not None else '').strip().lower()
    if v == '':
        return bool(default)
    if v in ('1', 'true', 'yes', 'on'):
        return True
    if v in ('0', 'false', 'no', 'off'):
        return False
    raise RuntimeError(f'{name}={raw!r} is not a yes/no value: use 1/0, true/false, yes/no or on/off.')


DATABASE_URL = os.environ.get('DATABASE_URL', 'postgresql+psycopg://lms:lms@localhost:5432/lms')
SECRET_KEY = os.environ.get('SECRET_KEY', '')
COOKIE_SECURE = _bool('COOKIE_SECURE', True)
SESSION_HOURS = int(os.environ.get('SESSION_HOURS', '12'))
MFA_REQUIRED = _bool('MFA_REQUIRED', True)    # 2.12.15 (S22): a second factor for admins and faculty (0 only for development and tests)
SESSION_MAX_HOURS = int(os.environ.get('SESSION_MAX_HOURS', '24'))   # 2.12.14 (S4): absolute end of a session, however active
CONTENT_DIR = os.environ.get('CONTENT_DIR', os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
# graded quizzes come only from this PRIVATE folder (synced from the private assessments repo), never from CONTENT_DIR
ASSESSMENTS_DIR = os.environ.get('ASSESSMENTS_DIR', '/assessments')
UPLOAD_DIR = os.environ.get('UPLOAD_DIR', '/data/uploads')
TIMEZONE = os.environ.get('TIMEZONE', 'Asia/Dhaka')
# 2.12.10: the Demo Experience Centre (synthetic course, personas, guided steps) is a local presenting tool. Off unless the
# environment turns it on: the live server's .env does not, so its demo pages answer 404 and no link to them is shown.
DEMO_CENTRE = _bool('DEMO_CENTRE', False)
SITE_URL = os.environ.get('SITE_URL', 'https://orange-lms.62-171-148-12.sslip.io')
COURSE_SITE = 'https://thinking-automata.github.io/industry-practices-agentic-se/'

MAX_FILE_BYTES = int(os.environ.get('MAX_FILE_MB', '10')) * 1024 * 1024
MAX_FILES = 3
ALLOWED_EXT = ('pdf', 'docx', 'pptx', 'xlsx', 'zip', 'png', 'jpg', 'jpeg', 'txt', 'md', 'py', 'js', 'ts', 'java', 'ipynb')

PRACTICE_ATTEMPTS = 5
PRACTICE_SETS = 3
LOGIN_MAX_PER_USER = 5      # failed logins per username per window
LOGIN_MAX_PER_IP = 30       # failed logins per address per window
LOGIN_WINDOW_MIN = 15
LOGIN_DELAY_BASE = 5          # 2.12.14 (S3): seconds; doubles with each further failure for one username
LOGIN_DELAY_MAX = 60
MFA_FAILS_RELOGIN = 5           # 2.12.17 (M-1): wrong second-step codes in a row before the password is asked again
MFA_FAILS_LOCK = 20             # ... and before the second step is locked (an admin resets it, or it opens after MFA_LOCK_HOURS)
MFA_LOCK_HOURS = 24
SUBMIT_GRACE_MIN = 5        # minutes after a quiz closes (or its time runs out) that a started attempt may still be submitted

# ---- queue, email, AI (all optional: the app works without them) ----
REDIS_URL = os.environ.get('REDIS_URL', '')
JOBS_INLINE = _bool('JOBS_INLINE', False)          # tests: run jobs in-process instead of on the worker
SMTP_HOST = os.environ.get('SMTP_HOST', 'smtp.gmail.com')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587'))
SMTP_USER = os.environ.get('SMTP_USER', '')
SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')
SMTP_STARTTLS = _bool('SMTP_STARTTLS', True)
SMTP_AUTH = _bool('SMTP_AUTH', True)
MAIL_FROM_NAME = os.environ.get('MAIL_FROM_NAME', 'Agentic SE course (MBSTU · Orangebd)')
MAIL_BACKEND = os.environ.get('MAIL_BACKEND', 'smtp')          # smtp | memory (tests)
MAIL_ALLOWLIST = [a.strip().lower() for a in os.environ.get('MAIL_ALLOWLIST', '').split(',') if a.strip()]  # if set, only these get mail
EMAIL_DOMAINS = ('gmail.com', 'orangebd.com', 'mbstu.ac.bd')   # mbstu.ac.bd includes its subdomains
VERIFY_HOURS = 24
RESET_MINUTES = 60
MAIL_PER_HOUR = 3                                              # verification / reset emails per address per hour
LLM_URL = os.environ.get('LLM_URL', '')                        # llama.cpp server (OpenAI-compatible), e.g. http://llm:8080
LLM_MODEL = os.environ.get('LLM_MODEL', 'qwen2.5-1.5b-instruct')
EMBED_URL = os.environ.get('EMBED_URL', '')                    # llama.cpp server started with --embedding
EMBED_MODEL = os.environ.get('EMBED_MODEL', 'nomic-embed-text-v1.5')
AI_TIMEOUT = int(os.environ.get('AI_TIMEOUT', '240'))
AI_DAILY_CAP = int(os.environ.get('AI_DAILY_CAP', '200'))       # 2.12.14 (S8): AI requests per person per 24 hours
SIMILARITY_FLAG = float(os.environ.get('SIMILARITY_FLAG', '0.92'))


def email_configured():
    # a local capture server (mailpit, SMTP_AUTH=0) needs no account; Gmail needs the user and App Password
    return MAIL_BACKEND == 'memory' or bool(SMTP_HOST and (not SMTP_AUTH or (SMTP_USER and SMTP_PASSWORD)))


def ai_configured():
    return bool(LLM_URL)

# ---- admin portal (1.3) ----
OWNER_ADMIN_EMAIL = os.environ.get('OWNER_ADMIN_EMAIL', 'jahidapon@gmail.com').strip().lower()   # can never be demoted, deactivated or deleted
HOST_BACKUPS_DIR = os.environ.get('HOST_BACKUPS_DIR', '/host/backups')    # the server's backup folder, mounted into the app
HOST_STATUS_FILE = os.environ.get('HOST_STATUS_FILE', '/host/status/status.json')   # container stats written by the host every few minutes
ARCHIVE_DIR = os.environ.get('ARCHIVE_DIR', '/data/archives')            # semester archives (read-only ZIPs)

# 2.5 personal AI providers (Master Prompt 05). AI_KEY_KEK: a Fernet key (32 url-safe base64 bytes) generated ON THE SERVER and kept
# only in its .env; without it nobody can save a personal API key (fail closed). Never in git or the image.
# 2.12.17 (M-3): several keys may be given, comma-separated: the first seals, all of them open (key rotation). Required when
# MFA_REQUIRED is on: the app refuses to start without a valid one.
AI_KEY_KEK = os.environ.get('AI_KEY_KEK', '')
AI_PROVIDER_TIMEOUT = int(os.environ.get('AI_PROVIDER_TIMEOUT', '30'))      # seconds per outbound request
AI_MAX_RESPONSE_BYTES = int(os.environ.get('AI_MAX_RESPONSE_BYTES', str(2 * 1024 * 1024)))
AI_OUTBOUND = os.environ.get('AI_OUTBOUND', 'on') != 'off'                   # 'off' = no external AI requests at all (tests, CI)
