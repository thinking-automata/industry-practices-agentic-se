"""2.5.6: the free-model orchestrator. The user does not choose a model ("Automatic"): for each click the LMS picks, from the
models OpenRouter currently lists at $0 for every price item, the healthiest ones and tries at most 3 within 25 seconds,
stopping at the first reply that passes the LMS checks. Every hop is checked as free first; never a paid model; no
OpenRouter-side fallback (the LMS chooses each next model itself).

Model health is shared and built only from real requests: no user data, no keys. A busy model (429) cools down for 2
minutes, doubling up to 30; a data-policy or "no endpoints" refusal cools it down for 6 hours."""
import time
from datetime import timedelta

from ..models import AIModelHealth, now
from .providers import ProviderError

AUTO = 'auto'
BUDGET_S, TRY_MAX_S, MAX_TRIES = 25, 15, 3
COOL_MIN, COOL_MAX, POLICY_COOL = 120, 1800, 6 * 3600
MOVE_ON = ('busy', 'empty', 'policy', 'model', 'timeout', 'unavailable', 'bad_reply', 'invalid')


class AllFailed(Exception):
    def __init__(self, kinds):
        super().__init__(', '.join(kinds) or 'no model')
        self.kinds = kinds


def _router(mid):
    mid = str(mid)
    return mid.startswith('~') or mid.endswith('/auto') or mid in ('openrouter/free', 'openrouter/auto')


def score(h, m):
    """Success rate x speed, minus penalties; models with structured output or JSON mode first. Unknown models start neutral."""
    if h is None:
        base = 0.5
        speed = 1.0
        empty = 0.0
    else:
        base = (h.ok + 1) / (h.ok + h.fail + 2)
        speed = 1 / (1 + (h.latency_ms or 5000) / 10000)
        empty = min(0.3, 0.1 * h.empty)
    fmt = 0.1 if m.get('structured') else (0.05 if m.get('json') else 0)
    return base * speed - empty + fmt


def candidates(db, ad, conn, free_left=None):
    """The models to try, best first (at most MAX_TRIES; 1 when the user's free requests left are 3 or fewer)."""
    t = now()
    health = {h.model: h for h in db.query(AIModelHealth).all()}
    pool = [m for m in ad.models() if m['zero']]
    real = [m for m in pool if not _router(m['id'])] or pool
    ready = [m for m in real if not (health.get(m['id']) and health[m['id']].cooldown_until and health[m['id']].cooldown_until > t)]
    ranked = [m['id'] for m in sorted(ready, key=lambda m: -score(health.get(m['id']), m))]
    feats = conn.features or {}
    if conn.model and conn.model != AUTO:                       # a pinned model first; then Automatic unless switched off
        ranked = [conn.model] + ([x for x in ranked if x != conn.model] if feats.get('_fallback', True) else [])
    n = 1 if (free_left is not None and free_left <= 3) else MAX_TRIES
    return ranked[:n]


def note(db, model, outcome, latency_ms=None):
    """Update the shared health of a model after one real request."""
    h = db.get(AIModelHealth, model) or AIModelHealth(model=model, ok=0, fail=0, empty=0, cooldown_s=0)
    t = now()
    if outcome == 'ok':
        h.ok += 1
        h.last_ok_at, h.cooldown_s, h.cooldown_until = t, 0, None
        if latency_ms is not None:
            h.latency_ms = latency_ms if not h.latency_ms else int(0.7 * h.latency_ms + 0.3 * latency_ms)
    else:
        h.fail += 1
        if outcome == 'empty':
            h.empty += 1
        if outcome == 'busy':
            h.cooldown_s = min(COOL_MAX, max(COOL_MIN, (h.cooldown_s or 0) * 2))
            h.last_busy_at, h.cooldown_until = t, t + timedelta(seconds=h.cooldown_s)
        elif outcome in ('policy', 'model'):
            h.last_policy_at, h.cooldown_until = t, t + timedelta(seconds=POLICY_COOL)
    h.updated_at = t
    db.add(h)
    db.flush()


def run(db, ad, key, conn, system, prompt, schema, max_tokens, check, on_attempt, free_left=None, budget=None):
    """check(text, usage) -> (clean or None, problems). Returns (clean, usage, model, attempts). Raises ProviderError for
    auth, quota or a charge (stop at once) and AllFailed when no model gave an acceptable reply in the budget."""
    budget_s, try_max_s = budget or (BUDGET_S, TRY_MAX_S)      # 2.20.0: a long draft (course setup) gets a longer budget, in the worker
    deadline = time.monotonic() + budget_s
    kinds = []
    for m in candidates(db, ad, conn, free_left):
        left = deadline - time.monotonic()
        if left < 3:
            break
        ok, _, _ = ad.zero_cost(key, m)                       # every hop checked as free first
        if not ok:
            kinds.append('blocked')
            continue
        t0 = time.monotonic()
        try:
            text, usage = ad.generate(key, m, system, prompt, schema, max_tokens, timeout=min(try_max_s, left))
        except ProviderError as e:
            note(db, m, e.kind)
            on_attempt(m, e.kind, {})
            kinds.append(e.kind)
            if e.kind not in MOVE_ON:
                raise
            continue
        ms = int((time.monotonic() - t0) * 1000)
        clean, problems = check(text, usage)
        if clean is None:
            note(db, m, 'invalid')
            on_attempt(m, 'invalid_output', usage)
            kinds.append('invalid')
            continue
        note(db, m, 'ok', ms)
        return clean, usage, m, problems
    raise AllFailed(kinds)
