"""How each live post did (0.10, with ClipKaro v2.11 "learn from real views").

PostKaro reads every live post's numbers back from the platform at about 1, 3, 7 and 28 days after it went live
(CHECKPOINTS), in a background thread that never holds up posting. What can be read depends on the login:

    YouTube    views, likes, comments always; engaged views, watched %, shares over the first 7 days with the
               YouTube Analytics API on in your Google project and its read-only permission (Reconnect once)
    Instagram  likes, comments always; views, reach, shares, saves, watch time, 3-second skip rate with the
               instagram_manage_insights permission (Reconnect once)
    Facebook   likes, comments always; plays, watch time, shares with the read_insights permission (Reconnect)

A reading that lacks numbers says why ('missing': enable the API / Reconnect), and the page tells you once.
`python run.py stats` reads everything due now; `--all` every live post; `--json` hands the results to ClipKaro.
"""
import json
import threading
import time
import traceback
from datetime import timedelta

from . import db, settings
from .platforms import get as platform
from .platforms.base import PlatformError

CHECKPOINTS = (1, 3, 7, 28)          # days after going live
EVERY = 600                          # the background thread looks every 10 minutes ...
PER_ROUND = 25                       # ... and reads at most this many posts a round (gentle on the APIs)
MAX_AGE = 35                         # older posts are read once (for the history), then left alone


def age_days(p, now=None):
    t = db.parse(p['posted_at'])
    return ((now or db.now()) - t).total_seconds() / 86400 if t else None


def readings(pid):
    return [{**r, 'data': json.loads(r['data'] or '{}')}
            for r in db.rows('SELECT taken, age_days, data FROM stats WHERE post_id=? ORDER BY taken', (pid,))]


def due(now=None, everything=False):
    """Live posts whose next reading is due, oldest checkpoint first."""
    now = now or db.now()
    out = []
    for p in db.rows("SELECT p.*, c.duration FROM posts p JOIN clips c ON c.id=p.clip_id "
                     "WHERE p.state='live' AND p.posted_at IS NOT NULL ORDER BY p.posted_at"):
        age = age_days(p, now)
        if age is None or age < CHECKPOINTS[0] / 2 and not everything:
            continue
        last = db.one('SELECT age_days FROM stats WHERE post_id=? ORDER BY taken DESC LIMIT 1', (p['id'],))
        if everything:
            out.append(p)
            continue
        if last is None:
            out.append(p)                         # never read: once now (an older post gets its history)
            continue
        if age > MAX_AGE:
            continue
        if any(last['age_days'] < c <= age for c in CHECKPOINTS):
            out.append(p)
    return out


def read_one(p, now=None):
    """Read one post's numbers and keep them. Returns the data, or {'error': ...}."""
    now = now or db.now()
    acct = db.post_account(p)
    if not acct:
        return {'error': 'its account is not connected any more'}
    post = dict(p)
    post['clip'] = {'duration': p.get('duration')}
    try:
        data = platform(p['platform']).stats(post, acct)
    except PlatformError as e:
        data = {'error': str(e)}
    if p.get('duration') and data.get('avg_view_s') and not data.get('avg_view_pct'):
        data['avg_view_pct'] = round(100 * data['avg_view_s'] / p['duration'], 1)   # Instagram / Facebook
    db.run('INSERT INTO stats (post_id, taken, age_days, data) VALUES (?, ?, ?, ?)',
           (p['id'], db.iso(now), round(age_days(p, now) or 0, 2), json.dumps(data)))
    return data


def run(limit=PER_ROUND, everything=False, say=None):
    n = 0
    for p in due(everything=everything)[:None if everything else limit]:
        d = read_one(p)
        n += 1
        if say:
            say(p, d)
    return n


def best(rs):
    """The reading closest to day 7 (a later one rather than an earlier one), else the latest."""
    rs = [r for r in rs if not r['data'].get('error')]
    if not rs:
        return None
    late = [r for r in rs if r['age_days'] >= 7]
    return min(late, key=lambda r: r['age_days']) if late else rs[-1]


def numbers(d):
    """The three numbers ClipKaro learns from, from one reading: reach, watched %, shares per 1,000 views.
    YouTube's first-7-days numbers (when there) win over its lifetime counts, except when that report has no views
    while YouTube's own counter has some (0.14.2: a Short with very few views, or a reading before the report is
    ready): then the counter's views, likes and comments, and no watched % or shares rather than a wrong 0."""
    week = d.get('week') or {}
    if week and not (week.get('engaged_views') or week.get('views')) and d.get('views'):
        week = {}
    reach = (week.get('engaged_views') or week.get('views')) if week else (d.get('views') or d.get('reach'))
    pct = week.get('avg_view_pct') if week else d.get('avg_view_pct')
    shares = week.get('shares') if week else d.get('shares')
    likes = (week.get('likes') if week else None) or d.get('likes')
    comments = (week.get('comments') if week else None) or d.get('comments')
    out = {'reach': reach, 'watched_pct': pct,
           'shares_per_1k': round(1000 * shares / reach, 2) if shares is not None and reach else None,
           'likes': likes, 'comments': comments}
    if out['shares_per_1k'] is None and reach and likes is not None:      # until shares can be read
        out['likes_per_1k'] = round(1000 * (likes + (comments or 0)) / reach, 2)
    return out


def export():
    """Every live post with its best reading, for ClipKaro (run.py stats --json)."""
    rows = []
    for p in db.rows("SELECT p.id, p.platform, p.account, p.posted_at, p.url, c.no, c.duration, c.title, c.score, "
                     "c.facts, b.kit, b.project, p.clip_id FROM posts p JOIN clips c ON c.id=p.clip_id "
                     "JOIN batches b ON b.id=c.batch_id WHERE p.state='live' AND p.posted_at IS NOT NULL ORDER BY p.posted_at"):
        acct = db.post_account({'platform': p['platform'], 'account': p['account']}) or {}
        b = best(readings(p['id']))
        rows.append({'post': p['id'], 'platform': p['platform'], 'account': acct.get('account_id') or p['account'],
                     'account_name': acct.get('name'), 'posted_at': p['posted_at'], 'url': p['url'],
                     'kit': p['kit'], 'project': p['project'], 'clip': p['no'], 'title': p['title'],
                     'duration': p['duration'], 'score': p['score'],
                     'facts': json.loads(p['facts']) if p.get('facts') else None,
                     'age_days': b['age_days'] if b else None,
                     'numbers': numbers(b['data']) if b else None, 'raw': b['data'] if b else None})
    return rows


def login_of(platform, account, fix, meta_users):
    """Whose fix it is. The YouTube Analytics API is switched on for the whole Google project ('enable'); a
    Reconnect is per login: one YouTube channel, or one Meta login for all its Instagram accounts and Pages; a post
    whose account isn't known (an old one) counts for the whole platform."""
    if fix == 'enable' or not account:
        return '*'
    return meta_users.get((platform, account)) or account if platform != 'youtube' else account


def gaps():
    """What can't be read now, once per platform: [{'platform', 'what', 'fix', 'link'?, 'posts'}], from each post's
    latest reading. 0.14.3: only while it lasts. Old posts are read again only at their next checkpoint, so their
    latest reading can be from before the API was switched on or the login reconnected: a gap is left out once a
    newer reading of the same login (for 'enable', of the platform) has those numbers."""
    meta_users = {(a['platform'], a['account_id']): a['extra'].get('meta_user') for a in db.accounts()
                  if a['platform'] != 'youtube'}
    rows = db.rows("SELECT s.id, s.post_id, s.data, p.platform, p.account FROM stats s JOIN posts p ON p.id=s.post_id "
                   "ORDER BY s.id")
    latest, ok = {}, {}                  # post -> its latest good reading; (platform, login, fix) -> newest reading without it
    for r in rows:
        d = json.loads(r['data'] or '{}')
        if d.get('error'):
            continue
        missing = d.get('missing') or []
        latest[r['post_id']] = (r, missing)
        have = {m.get('fix') for m in missing}
        for fix in ('enable', 'reconnect', 'later'):
            if fix not in have:
                for login in {'*', login_of(r['platform'], r['account'], fix, meta_users)}:
                    ok[(r['platform'], login, fix)] = r['id']
    out = {}
    for r, missing in latest.values():
        for m in missing:
            login = login_of(r['platform'], r['account'], m.get('fix'), meta_users)
            if ok.get((r['platform'], login, m.get('fix')), -1) > r['id']:
                continue                 # fixed since: a newer reading of this login has the numbers
            g = out.setdefault((r['platform'], m.get('fix')), {'platform': r['platform'], **m, 'posts': 0})
            g['posts'] += 1
    return sorted(out.values(), key=lambda g: (g['platform'], g['fix']))


class StatsWorker(threading.Thread):
    """Reads the numbers in the background, a few posts every 10 minutes."""

    def __init__(self):
        super().__init__(daemon=True, name='postkaro-stats')
        self.stopped = threading.Event()

    def run(self):
        self.stopped.wait(60)                     # let the posting worker start first
        while not self.stopped.is_set():
            try:
                if settings.load().get('read_numbers', True):
                    run()
            except Exception:
                traceback.print_exc()
            self.stopped.wait(EVERY)

    def stop(self):
        self.stopped.set()
