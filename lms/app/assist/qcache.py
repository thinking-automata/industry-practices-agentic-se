"""2.9: the assistant's answer cache, so similar questions do not reach the backends or the models again.

* Normalised keys: case, punctuation, Bangla vs ASCII digits and filler words do not change the key; word order does not either.
* Near duplicates: within a scope, a new question whose word set overlaps a recent one by >= THRESHOLD (Jaccard) reuses it.
* Scopes: 'shared' answers (built only from published course material and navigation) are shared by every user of the same
  course, role group and language, and expire when the course content changes (the content version is part of the scope).
  'personal' answers (built from the user's own records) are per user and short-lived.
* Single flight: while one request computes an answer, identical requests wait briefly for it instead of calling again.
* Redis with a TTL when available (shared by the app's processes); an in-process LRU otherwise (tests, laptop).
* Counters (hits, near hits, misses, AI calls saved) for Admin › Live grid and the admin's assistant card.
"""
import hashlib
import json
import re
import threading
import time
from collections import OrderedDict

THRESHOLD = 0.8
RECENT = 200
TTL = {'shared': 6 * 3600, 'personal': 120, 'user': 3600}
BN_DIGITS = str.maketrans('০১২৩৪৫৬৭৮৯', '0123456789')
FILLER = set('please plz pls kindly can could would you tell me i the a an is are to of for about my what whats do does how hi hello '
             'dear sir madam thanks thank একটু দয়া করে প্লিজ কি কী আমাকে আমি বলুন বলেন বলো জানাও জানান দিন দাও তো একটা ভাই আপু '
             'স্যার ম্যাম আমার হবে আছে'.split())
_mem = OrderedDict()
_lock = threading.Lock()
_flight = {}


def words(q):
    q = (q or '').lower().translate(BN_DIGITS)
    toks = re.findall(r'[a-z0-9]+|[ঀ-৿]+', q)
    return frozenset(t for t in toks if t not in FILLER)


def key_of(ws):
    return hashlib.sha256(' '.join(sorted(ws)).encode()).hexdigest()[:32]


def full_key(q):
    """2.12.14 (S2): the whole question, normalised only for case, width and spacing. Every other character (another script,
    punctuation, an instruction added at the end) gives a different key, so a shared answer is reused only for the same text."""
    import unicodedata
    t = ' '.join(unicodedata.normalize('NFKC', q or '').lower().translate(BN_DIGITS).split())
    return 'f' + hashlib.sha256(t.encode()).hexdigest()[:31]


def _akey(scope, question, exact):
    if exact:
        return f'lms:qcache:a:{scope}:{full_key(question)}' if (question or '').strip() else None
    ws = words(question)
    return f'lms:qcache:a:{scope}:{key_of(ws)}' if ws else None


def _redis():
    try:
        from .. import jobs
        return jobs.redis()
    except Exception:
        return None


def _count(name, n=1):
    r = _redis()
    if r is not None:
        try:
            r.hincrby('lms:qcache:stats', name, n)
            return
        except Exception:
            pass
    with _lock:
        _mem.setdefault('__stats__', {})
        _mem['__stats__'][name] = _mem['__stats__'].get(name, 0) + n


def stats():
    r = _redis()
    if r is not None:
        try:
            return {k.decode() if isinstance(k, bytes) else k: int(v) for k, v in (r.hgetall('lms:qcache:stats') or {}).items()}
        except Exception:
            pass
    return dict(_mem.get('__stats__', {}))


def _get(k):
    r = _redis()
    if r is not None:
        try:
            v = r.get(k)
            return json.loads(v) if v else None
        except Exception:
            pass
    with _lock:
        item = _mem.get(k)
        if item and item[0] > time.time():
            _mem.move_to_end(k)
            return item[1]
        _mem.pop(k, None)
    return None


def _set(k, value, ttl):
    r = _redis()
    if r is not None:
        try:
            r.set(k, json.dumps(value, ensure_ascii=False, default=str), ex=ttl)
            return
        except Exception:
            pass
    with _lock:
        _mem[k] = (time.time() + ttl, value)
        while len(_mem) > 2000:
            _mem.popitem(last=False)


def _recent(scope_key):
    return _get(f'lms:qcache:recent:{scope_key}') or []


def _remember(scope_key, ws, k, ttl):
    lst = [x for x in _recent(scope_key) if x[1] != k]
    lst.insert(0, [sorted(ws), k])
    _set(f'lms:qcache:recent:{scope_key}', lst[:RECENT], ttl)


def scope_key(kind, *parts):
    return kind + ':' + hashlib.sha256('|'.join(str(p) for p in parts).encode()).hexdigest()[:20]


def lookup(scope, question, exact=False):
    """(answer or None, how): how is 'exact', 'near' or None. exact: only the same full question (no near duplicates)."""
    ws = words(question)
    k = _akey(scope, question, exact)
    if not k:
        return None, None
    hit = _get(k)
    if hit is not None:
        _count('hits')
        return hit, 'exact'
    if exact or not ws:
        _count('misses')
        return None, None
    best, best_k = 0.0, None
    for toks, kk in _recent(scope):
        t = set(toks)
        j = len(ws & t) / len(ws | t) if (ws | t) else 0
        if j > best:
            best, best_k = j, kk
    if best >= THRESHOLD and best_k:
        hit = _get(best_k)
        if hit is not None:
            _count('near_hits')
            return hit, 'near'
    _count('misses')
    return None, None


def store(scope, question, answer, kind='shared', exact=False):
    k = _akey(scope, question, exact)
    if not k:
        return
    ttl = TTL.get(kind, 300)
    _set(k, answer, ttl)
    if not exact:
        _remember(scope, words(question), k, ttl)


def single_flight(scope, question, compute, wait=12.0, exact=False):
    """Run compute() once for concurrent identical questions; the others wait for its stored answer (then compute themselves
    if it never came). Returns (answer, cached_how)."""
    hit, how = lookup(scope, question, exact)
    if hit is not None:
        return hit, how
    k = 'lms:qcache:lock:' + (_akey(scope, question, exact) or f'{scope}:-').split('lms:qcache:a:', 1)[-1]
    r = _redis()
    got = True
    if r is not None:
        try:
            got = bool(r.set(k, '1', nx=True, ex=int(wait) + 30))
        except Exception:
            got = True
    else:
        with _lock:
            got = k not in _flight
            _flight[k] = time.time()
    if not got:
        end = time.time() + wait
        while time.time() < end:
            time.sleep(0.4)
            hit, how = lookup(scope, question, exact)
            if hit is not None:
                _count('waited')
                return hit, 'waited'
    try:
        return compute(), None
    finally:
        if r is not None:
            try:
                r.delete(k)
            except Exception:
                pass
        with _lock:
            _flight.pop(k, None)


def expire(scope, question, text):
    """2.11.2: a 👎 on a reused answer removes it from the cache, but only if the stored answer is the one that was shown."""
    if not scope or not question:
        return False
    for k in (_akey(scope, question, True), _akey(scope, question, False)):
        hit = _get(k) if k else None
        if hit and (hit.get('text') or '') == (text or ''):
            break
    else:
        return False
    r = _redis()
    if r is not None:
        try:
            r.delete(k)
        except Exception:
            pass
    with _lock:
        _mem.pop(k, None)
    _count('flagged')
    return True
