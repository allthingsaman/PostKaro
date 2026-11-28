"""Catch up (0.12): post the missed posts one at a time, a set gap apart, whenever this computer is on.

Instagram needs this computer on at the moment a post goes out, so a post whose time passed while it was
off becomes `missed`. Catch up sends them in their old order (oldest first, so a video's clips keep their
#1, #2 order). Each Instagram account gets one at a time: the next starts at least `gap` after the last one
started, never while that one is still going out (a post that waits for Meta's upload server holds the line),
and never inside `gap` of the owner's own scheduled posts on that account. While the computer is off nothing
happens and nothing is missed again; when it is on again the worker carries on by itself. When none is
left, catch up switches itself off and says so in a notification.

YouTube and Facebook make a post live by themselves, so their missed posts get real times at once, one `gap`
apart, and upload straight away.

The state lives in settings.json under "catchup" (settings.DEFAULTS has the fields).
"""
from datetime import timedelta

from . import db, notify, settings

GAPS = (15, 30, 60, 120, 180, 360)          # minutes the page offers; never under 15 (Instagram: ~100 a day)
DAY = timedelta(hours=24)
IG_PER_DAY = 100                             # Instagram counts an account's posts in any 24 hours
UPLOAD_LIFE = timedelta(hours=23)            # an Instagram upload can still be published for this long


def gap_of(c):
    m = int(c.get('gap_min') or 60)
    return timedelta(minutes=m if m in GAPS else 60)


def _default(platform):
    a = db.active_account(platform)
    return a['account_id'] if a else None


def _missed(platforms):
    q = ','.join('?' * len(platforms))
    return db.rows('SELECT p.id, p.platform, p.account, p.when_utc, p.remote_id, p.prepared_at, c.no, '
                   'c.title clip_title, c.batch_id batch FROM posts p JOIN clips c ON c.id=p.clip_id '
                   f"WHERE p.state='missed' AND p.platform IN ({q}) ORDER BY COALESCE(p.when_utc, '0'), p.id",
                   platforms)


def plan(now, s=None):
    """What catch up does next on each Instagram account that has missed posts.
    -> [{key, account, name, left, next (the post it sends next), at (UTC: the earliest it may start it),
         why, busy (its post still going out)}]
    why: None (it starts `next` at `at`), 'busy' (its last post is still going out), 'other' (a post sent with
    Post now is going out), 'limit' (100 posts in 24 hours), 'account' (the account is not connected)."""
    s = s or settings.load()
    c = s['catchup']
    gap = gap_of(c)
    default = _default('instagram')
    names = {a['account_id']: a['name'] for a in db.accounts('instagram')}
    groups = {}
    for p in _missed(('instagram',)):
        groups.setdefault(p['account'] or default, []).append(p)
    if not groups:
        return []
    active = db.rows('SELECT p.id, p.account, p.state, p.when_utc, p.error, c.no, c.title clip_title '
                     'FROM posts p JOIN clips c ON c.id=p.clip_id '
                     f"WHERE p.platform='instagram' AND p.state IN ({','.join('?' * len(db.ACTIVE))})", db.ACTIVE)
    out = []
    for aid, posts in groups.items():
        key = f'instagram:{aid}'
        mine = [a for a in active if (a['account'] or default) == aid]
        cur = (c.get('current') or {}).get(key)
        busy = next((a for a in mine if a['id'] == cur), None)
        other = next((a for a in mine if not a['when_utc'] and a['id'] != cur), None)
        last = db.parse((c.get('last') or {}).get(key))
        at = max(now, last + gap) if last else now
        for t in sorted(db.parse(a['when_utc']) for a in mine if a['when_utc']):
            if abs(t - at) < gap:                   # keep the gap from the owner's own scheduled posts
                at = t + gap
        n24 = db.one("SELECT COUNT(*) n FROM posts WHERE platform='instagram' AND state='live' AND account=? "
                     'AND posted_at>?', (aid, db.iso(now - DAY)))['n']
        why = ('account' if aid not in names else 'busy' if busy else 'other' if other
               else 'limit' if n24 >= IG_PER_DAY else None)
        out.append({'key': key, 'account': aid, 'name': names.get(aid), 'left': len(posts), 'next': posts[0],
                    'at': at, 'why': why, 'busy': busy})
    return out


def remote(now, gap):
    """YouTube and Facebook missed posts: real times one gap apart from now; they go live by themselves."""
    groups = {}
    for p in _missed(('youtube', 'facebook')):
        groups.setdefault((p['platform'], p['account'] or _default(p['platform'])), []).append(p)
    for posts in groups.values():
        for k, p in enumerate(posts):
            when = now + k * gap if k else None
            db.update_post(p['id'], state='scheduled', when_utc=db.iso(when), attempts=0, next_try=None, error=None)
            db.log(p['id'], f'catch up: scheduled for {db.iso(when) or "now"}')


def step(now, s):
    """One round; the worker calls it every 20 seconds, before it moves the posts along."""
    c = s.get('catchup') or {}
    if not c.get('on'):
        return
    last, current = dict(c.get('last') or {}), dict(c.get('current') or {})
    failed = int(c.get('failed') or 0)
    for key, pid in list(current.items()):          # its posts that have finished: count the failed ones
        p = db.post(pid)
        if not p or p['state'] not in db.ACTIVE:
            failed += bool(p and p['state'] == 'failed')
            current.pop(key)
    changed = current != (c.get('current') or {})
    remote(now, gap_of(c))
    c = {**c, 'last': last, 'current': current, 'failed': failed}
    todo = plan(now, {**s, 'catchup': c})
    if not todo and not current:
        settings.save({'catchup': {**c, 'on': False}})
        notify.send('✅ Caught up: no missed posts are left' +
                    (f' ({failed} failed: see Failed on the Posted page).' if failed else '.'))
        return
    for a in todo:
        if a['why'] or a['at'] > now:
            continue
        p = a['next']
        prepared = db.parse(p['prepared_at'])
        uploaded = p['remote_id'] and prepared and now - prepared < UPLOAD_LIFE   # publish it, no new upload
        db.update_post(p['id'], state='waiting' if uploaded else 'scheduled', when_utc=None, attempts=0,
                       next_try=None, error=None)
        db.log(p['id'], 'catch up: posting now')
        last[a['key']], current[a['key']] = db.iso(now), p['id']
        changed = True
    if changed:
        settings.save({'catchup': c})


def start(gap_min, now=None):
    """Switch catch up on (or change its gap while it runs)."""
    if gap_min not in GAPS:
        raise ValueError('Pick one of the gaps on the page.')
    now = now or db.now()
    c = settings.load()['catchup']
    if not c.get('on'):
        c.update(on=True, started=db.iso(now), failed=0)
    c['gap_min'] = gap_min
    settings.save({'catchup': c})
    remote(now, timedelta(minutes=gap_min))


def pause():
    """Stop starting new ones; a post already going out finishes."""
    settings.save({'catchup': {'on': False}})


def skip_all():
    """Every missed post becomes cancelled (each one can go back to drafts from the Posted page)."""
    ids = [r['id'] for r in db.rows("SELECT id FROM posts WHERE state='missed'")]
    for pid in ids:
        db.update_post(pid, state='cancelled')
        db.log(pid, 'skipped (Skip all)')
    pause()
    return len(ids)


def view(now=None, s=None):
    """For the page (/api/state): is it on, how many are left, and what it does next."""
    now = now or db.now()
    s = s or settings.load()
    c = s['catchup']
    sending = []
    for pid in (c.get('current') or {}).values():
        p = db.one('SELECT p.id, p.state, p.error, c.no, c.title FROM posts p JOIN clips c ON c.id=p.clip_id '
                   'WHERE p.id=?', (pid,))
        if p and p['state'] in db.ACTIVE:
            sending.append(p)
    accounts = [{'name': a['name'], 'left': a['left'], 'why': a['why'], 'at': settings.to_local(a['at'], s),
                 'next': {'no': a['next']['no'], 'title': a['next']['clip_title'], 'batch': a['next']['batch']}}
                for a in plan(now, s)]
    return {'on': bool(c.get('on')), 'gap_min': int(gap_of(c).total_seconds() // 60), 'gaps': GAPS,
            'missed': db.one("SELECT COUNT(*) n FROM posts WHERE state='missed'")['n'],
            'left': sum(a['left'] for a in accounts), 'accounts': accounts, 'sending': sending}
