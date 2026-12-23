"""The local web server: the page (web/) and the small API it calls. Only reachable from this laptop.

Safety:
  - it listens on 127.0.0.1 only, so other devices on the Wi-Fi can't reach it;
  - requests must say Host 127.0.0.1:<port> or localhost:<port> (blocks "DNS rebinding" tricks);
  - the page needs the key from app.json: the link carries it once (?k=...), then a cookie that other
    websites can't send (SameSite=Strict); changes also need the key in a header, which other websites
    can't add without permission we never give (no CORS).
"""
import json
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, catchup, covers, db, hold, kit, paths, planner, rules, settings, stats, studio, vault, worker
from .platforms import get as platform
from .platforms.base import PlatformError

WORKER = None
PENDING = {}                                   # login state -> (platform, data, time)
LOCK_WAIT = 30


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------- helpers ----------

def key():
    return paths.app_info()['key']


def host_ok(request):
    port = paths.app_info()['port']
    return request.headers.get('host', '') in (f'127.0.0.1:{port}', f'localhost:{port}')


def authed(request, write=False):
    k = key()
    ok = secrets.compare_digest(request.cookies.get('pk', ''), k) or \
        secrets.compare_digest(request.query_params.get('k', ''), k)
    if write:
        port = paths.app_info()['port']
        origin = request.headers.get('origin')
        ok = ok and secrets.compare_digest(request.headers.get('x-postkaro', ''), k) \
            and (origin is None or origin in (f'http://127.0.0.1:{port}', f'http://localhost:{port}')) \
            and request.headers.get('sec-fetch-site', 'same-origin') == 'same-origin'
    return ok


def api(fn):
    """JSON endpoint: checks host and key, reads the body, runs fn(request, body) in a worker thread."""
    async def endpoint(request: Request):
        if not host_ok(request):
            return JSONResponse({'error': 'wrong host'}, 403)
        if not authed(request, write=request.method != 'GET'):
            return JSONResponse({'error': 'Open PostKaro with its link (python run.py open).'}, 401)
        body = {}
        if request.method in ('POST', 'PUT', 'PATCH'):
            raw = await request.body()
            body = json.loads(raw) if raw else {}
        try:
            out = await run_in_threadpool(fn, request, body)
        except ApiError as e:
            return JSONResponse({'error': str(e)}, e.status)
        except (ValueError, vault.VaultError, covers.CoverError) as e:
            return JSONResponse({'error': str(e)}, 400)
        except PlatformError as e:
            return JSONResponse({'error': str(e)}, 502)
        return JSONResponse(out if out is not None else {'ok': True})
    return endpoint


def poke():
    if WORKER:
        WORKER.poke()


def with_lock(pid):
    lk = worker.lock(pid)
    if not lk.acquire(timeout=LOCK_WAIT):
        raise ApiError('PostKaro is busy with this post right now (uploading). Try again in a minute.', 409)
    return lk


# ---------- the review studio (0.9) ----------

def studio_list(request, body):
    """The videos whose clips can be fixed here (ClipKaro project folders), newest first, with their clips."""
    out = []
    for b in db.rows('SELECT * FROM batches ORDER BY id DESC'):
        if not studio.clipkaro_of(b):
            continue
        clips = [clip_view(c) for c in db.rows('SELECT * FROM clips WHERE batch_id=? AND removed=0 ORDER BY no', (b['id'],))]
        out.append({'id': b['id'], 'title': b['title'] or b['project'], 'channel': b['channel'], 'clips': clips})
    return out


def studio_clip(request, body):
    return studio.info(int(request.path_params['id']))


def studio_lines(request, body):
    q = request.query_params
    if q.get('q'):
        return studio.lines(int(request.path_params['id']), text=q['q'][:200])
    try:
        a, b = float(q.get('from', '')), float(q.get('to', ''))
    except ValueError:
        raise ApiError('Give from and to (seconds), or q (words to find).')
    if not 0 <= b - a <= 900:
        raise ApiError('At most 15 minutes of transcript at a time.')
    return studio.lines(int(request.path_params['id']), a, b)


def studio_apply(request, body):
    changes = body.get('changes')
    if not isinstance(changes, dict) or not changes:
        raise ApiError('Nothing to change.')
    return {'job': studio.start(int(request.path_params['id']), changes)}


def studio_undo(request, body):
    return {'job': studio.start(int(request.path_params['id']), undo=True)}


def studio_job(request, body):
    return studio.job_view(request.path_params['jid'])


# ---------- views ----------

def post_view(p, clip, s):
    when = db.parse(p['when_utc'])
    errors, warnings = rules.check(p['platform'], p['title'], p['body'], clip)
    return {'id': p['id'], 'platform': p['platform'], 'enabled': bool(p['enabled']), 'title': p['title'],
            'body': p['body'], 'when': settings.to_local(when, s) if when else '', 'state': p['state'],
            'url': p['url'], 'error': p['error'], 'note': p.get('note'), 'errors': errors, 'warnings': warnings,
            'account': p.get('account') or '',
            'posted': settings.to_local(db.parse(p['posted_at']), s) if p.get('posted_at') else '',   # 0.18
            'progress': worker.progress.get(p['id']), 'attempts': p['attempts'],
            'hashtags': len(rules.hashtags(p['body'])), 'chars': len(p['body'] or ''),
            'title_chars': len(p['title'] or ''), 'desc_bytes': len((p['body'] or '').encode('utf-8'))}


def clip_view(c):
    warn = []                                  # "not your video" is shown once, above all the clips
    if c['note']:
        warn.append(f"Honesty note: {c['note']}")
    f = Path(c['file'])
    v = int(f.stat().st_mtime) if f.exists() else 0      # a re-rendered clip (Studio) gets a fresh URL, not the cache
    return {'id': c['id'], 'no': c['no'], 'title': c['title'], 'duration': c['duration'], 'score': c['score'],
            'deep': bool(c['deep']), 'removed': bool(c['removed']), 'warnings': warn,
            'exists': f.exists(), 'media': f"/media/clip/{c['id']}?v={v}",
            'thumb': cover_url(c) or (f"/media/thumb/{c['id']}?v={v}" if f.exists() else None), 'cover': cover_url(c),
            'cover_kind': c.get('cover_kind'), 'cover_ms': c.get('cover_ms'), 'cover_text': covers.describe(c)}


def cover_url(c):
    return f"/media/cover/{c['id']}?v={c['cover_v']}" if c.get('cover') and Path(c['cover']).exists() else None


def batch_view(bid):
    s = settings.load()
    b = db.one('SELECT * FROM batches WHERE id=?', (bid,))
    if not b:
        raise ApiError('No such batch.', 404)
    clips = db.rows('SELECT * FROM clips WHERE batch_id=? ORDER BY no', (bid,))
    out = []
    for c in clips:
        cv = clip_view(c)
        cv['posts'] = {p['platform']: post_view(p, c, s)
                       for p in db.rows('SELECT * FROM posts WHERE clip_id=?', (c['id'],))}
        out.append(cv)
    auto = kit.auto_accounts(b['kit'], b['channel'], b['source_url'])      # 0.13: the accounts named like its brand / channel
    return {**{k: b[k] for k in ('id', 'project', 'title', 'channel', 'source_url')},
            'own': kit.is_own(b, s), 'clips': out, 'last_post': last_post(), 'last_posts': last_posts(),
            'studio': studio.clipkaro_of(b) is not None,
            'auto': auto and {'by': auto['by'], 'word': auto['word'],
                              **{p: auto[p] and auto[p]['account_id'] for p in settings.NAMES}}}


def account_view(a):
    return {k: a[k] for k in ('platform', 'account_id', 'name', 'status', 'problem', 'expires', 'checked',
                              'active', 'connected')} | {'username': a['extra'].get('username')}


# ---------- endpoints ----------

def state(request, body):
    s = settings.load()
    return {'version': __version__, 'settings': s, 'accounts': [account_view(a) for a in db.accounts()],
            'apps': {'google': vault.get('app:google') is not None, 'meta': vault.get('app:meta') is not None},
            'vault': vault.status(), 'now': settings.to_local(db.now(), s), 'base': paths.base_url(),
            'redirects': {'google': redirect('google'), 'meta': redirect('meta')},
            'counts': {r['state']: r['n'] for r in db.rows('SELECT state, COUNT(*) n FROM posts GROUP BY state')},
            'catchup': catchup.view(db.now(), s)}


def batches(request, body):
    active = ','.join(f"'{x}'" for x in (*db.ACTIVE, 'missed'))
    rows = db.rows('SELECT b.id, b.project, b.title, b.channel, b.created, '
                   'COUNT(DISTINCT CASE WHEN c.removed=0 THEN c.id END) clips, '
                   'MIN(CASE WHEN c.removed=0 THEN c.id END) first_clip, '
                   "SUM(p.state='draft' AND p.enabled AND c.removed=0) drafts, "
                   f'SUM(p.state IN ({active})) scheduled, '
                   "SUM(p.state='live') live, SUM(p.state='failed') failed, SUM(p.state='held') held "
                   'FROM batches b LEFT JOIN clips c ON c.batch_id=b.id LEFT JOIN posts p ON p.clip_id=c.id '
                   'GROUP BY b.id ORDER BY b.id DESC')
    for r in rows:                                 # 0.18: no still frame to ask for when the clip's file is gone
        f = r['first_clip'] and db.one('SELECT file FROM clips WHERE id=?', (r['first_clip'],))
        if f and not Path(f['file'] or '').exists():
            r['first_clip'] = None
    return rows


def batch(request, body):
    return batch_view(int(request.path_params['id']))


def import_(request, body):
    path = (body.get('path') or '').strip()
    if not path:
        raise ApiError('Give the path of a post.json or a ClipKaro project folder.')
    try:
        bid = kit.import_kit(path)
    except (ValueError, OSError) as e:
        raise ApiError(str(e))
    return {'id': bid}


def edit_post(request, body):
    pid = int(request.path_params['id'])
    s = settings.load()
    lk = with_lock(pid)
    try:
        p = db.post_full(pid)
        if not p:
            raise ApiError('No such post.', 404)
        f = {}
        if 'enabled' in body:
            f['enabled'] = int(bool(body['enabled']))
        for k in ('title', 'body'):
            if k in body:
                f[k] = body[k] or ''
        if 'when' in body:
            f['when_utc'] = db.iso(settings.from_local(body['when'], s)) if body['when'] else None
        if 'account' in body:                      # '' follows the platform's default account
            aid = str(body['account'] or '')
            if aid and not any(a['account_id'] == aid for a in db.accounts(p['platform'])):
                raise ApiError('That account is not connected (Accounts page).')
            if p['state'] != 'draft':
                raise ApiError('The account can only change before the post is scheduled. Move it back to drafts first.')
            f['account'] = aid or None
        if p['state'] in ('uploading', 'publishing'):
            raise ApiError('This post is being sent right now. Try again in a minute.', 409)
        if p['state'] in ('live',):
            raise ApiError('This post is already live; change it on the platform itself.')
        db.update_post(pid, **f)
        if p['state'] in ('processing', 'waiting') and set(f) & {'title', 'body', 'when_utc'}:
            p2 = db.post_full(pid)
            p2['when'] = db.parse(p2['when_utc'])
            plat, acc = platform(p['platform']), db.post_account(p2)
            if not plat.update(p2, acc):            # can't change it there: remove and upload again
                plat.cancel(p2, acc)
                db.update_post(pid, state='scheduled', remote_id=None, remote={}, prepared_at=None)
                db.log(pid, 'changed after upload: uploading again')
                poke()
        if p['state'] == 'held' and p['remote_id'] and set(f) & {'title', 'body'} and \
                not platform(p['platform']).remote_schedule:     # 0.15: Instagram's kept upload has the old text
            db.update_post(pid, remote_id=None, remote={}, prepared_at=None)
            db.log(pid, 'changed while held: uploaded again after the resume')
        return post_view(db.post(pid), p['clip'], s)
    finally:
        lk.release()


def remove_clip(request, body):
    cid = int(request.path_params['id'])
    restore = request.url.path.endswith('/restore')
    if not restore:
        for p in db.rows("SELECT id FROM posts WHERE clip_id=? AND state IN ('scheduled', 'processing', 'waiting', "
                         "'missed')", (cid,)):
            cancel_post(p['id'])
    db.run('UPDATE clips SET removed=? WHERE id=?', (0 if restore else 1, cid))
    return {'ok': True}


def after_cover_change(cid):
    """Instagram takes its cover frame only with the upload: uploads waiting for their time go again.
    YouTube and Facebook get the new thumbnail by themselves (worker.touch_cover)."""
    for r in db.rows("SELECT id FROM posts WHERE clip_id=? AND platform='instagram' AND state IN ('processing', 'waiting')",
                     (cid,)):
        lk = with_lock(r['id'])
        try:
            db.update_post(r['id'], state='scheduled', remote_id=None, remote={}, prepared_at=None)
            db.log(r['id'], 'thumbnail changed: uploading again')
        finally:
            lk.release()
    poke()
    c = db.one('SELECT * FROM clips WHERE id=?', (cid,))
    return clip_view(c)


def cover_frame(request, body):
    cid = int(request.path_params['id'])
    covers.from_frame(cid, float(body.get('t') or 0))
    return after_cover_change(cid)


def cover_remove(request, body):
    cid = int(request.path_params['id'])
    covers.remove(cid)
    return after_cover_change(cid)


async def cover_upload(request: Request):
    """PUT the image file itself (the page sends the chosen file as the request body)."""
    if not host_ok(request):
        return JSONResponse({'error': 'wrong host'}, 403)
    if not authed(request, write=True):
        return JSONResponse({'error': 'Open PostKaro with its link (python run.py open).'}, 401)
    data = await request.body()
    cid = int(request.path_params['id'])
    try:
        await run_in_threadpool(covers.from_image, cid, data)
        return JSONResponse(await run_in_threadpool(after_cover_change, cid))
    except covers.CoverError as e:
        return JSONResponse({'error': str(e)}, 400)


async def cover_file(request: Request):
    if not host_ok(request) or not authed(request):
        return Response('no', 403)
    c = db.one('SELECT cover FROM clips WHERE id=?', (int(request.path_params['id']),))
    if not c or not c['cover'] or not Path(c['cover']).exists():
        return Response('not found', 404)
    return FileResponse(c['cover'], media_type='image/jpeg', headers={'Cache-Control': 'max-age=31536000'})


def plan(request, body):
    """Fill in times for the batch's ticked drafts (still drafts: nothing is scheduled until Schedule)."""
    bid = int(request.path_params['id'])
    s = settings.load()
    connected = {a['platform'] for a in db.accounts() if a['active']}
    todo = db.rows("SELECT p.id, p.platform, c.score, c.no FROM posts p JOIN clips c ON c.id=p.clip_id "
                   "WHERE c.batch_id=? AND c.removed=0 AND p.enabled=1 AND p.state='draft'", (bid,))
    todo = [t for t in todo if t['platform'] in connected or body.get('all_platforms')]
    times = planner.plan(todo, s, taken=planner.queue_taken(exclude_ids={t['id'] for t in todo}))
    for pid, t in times.items():
        db.update_post(pid, when_utc=db.iso(t))
    return batch_view(bid)


YOUTUBE_DAY = 100                  # uploads a day for one Google project (youtube.py, quotaExceeded)
INSTAGRAM_DAY = 100                # published posts a day for one Instagram account


def spread(request, body):
    """"Spread over": even times for the batch's ticked drafts, in clip number order (still drafts:
    Schedule sends them), from now or from the start time picked ('YYYY-MM-DDTHH:MM', the user's time
    zone). {minutes}: over this long; or (0.17) {every}: one clip every this many minutes. Warns when a daily
    limit would be passed. 0.19: with posting hours on, the minutes are posting time, and {days} / {every_days}
    count a day as one stretch of posting hours (24 hours without them). Answers the posting hours used."""
    bid = int(request.path_params['id'])
    rows = db.rows("SELECT p.*, c.id clip FROM posts p JOIN clips c ON c.id=p.clip_id "
                   "WHERE c.batch_id=? AND c.removed=0 AND p.enabled=1 AND p.state='draft' ORDER BY c.no, p.id", (bid,))
    order = list(dict.fromkeys(r['clip'] for r in rows))           # each clip once, in clip number order
    now, s = db.now(), settings.load()
    h = planner.hours(s)
    try:
        start = settings.from_local(body['start'], s) if body.get('start') else None
    except ValueError:
        raise ApiError('Type the start as a date and a time.')
    try:
        every = (float(body['every']) if body.get('every') is not None
                 else float(body['every_days']) * planner.day_minutes(h) if body.get('every_days') is not None else None)
        minutes = (float(body['days']) * planner.day_minutes(h) if body.get('days') is not None
                   else float(body.get('minutes') or 0))
    except (TypeError, ValueError):
        raise ApiError('Type the time as a number.')
    times, gap = planner.spread(order, minutes, now, start, every, h)
    for r in rows:
        db.update_post(r['id'], when_utc=db.iso(times[r['clip']]))
    count = {p: sum(r['platform'] == p for r in rows) for p in ('youtube', 'instagram', 'facebook')}
    first, last = times[order[0]], times[order[-1]]                # first: None when it goes at Schedule
    return {'clips': len(order), 'gap': gap.total_seconds(), 'instagram': count['instagram'],
            'first': settings.to_local(first, s) if first else None, 'last': settings.to_local(last, s) if last else None,
            'hours': posting_hours_view(s),
            'warnings': instagram_day_warnings([r for r in rows if r['platform'] == 'instagram'], times, now)
            + ([f"{count['youtube']} YouTube posts: PostKaro uploads them all right away (YouTube makes each one live "
                f'at its time), and your Google project may upload {YOUTUBE_DAY} a day, so the rest would fail until '
                'the next day.'] if count['youtube'] > YOUTUBE_DAY else [])}


def posting_hours_view(s):
    """{from, to} of the posting hours in use (0.19), or None when every hour counts."""
    ph = s.get('posting_hours') or {}
    return {'from': ph['from'], 'to': ph['to']} if planner.hours(s) else None


def instagram_day_warnings(rows, times, now):
    """Instagram allows 100 posts in any 24 hours per account. Counts the spread's posts together with the
    ones already on their way to the same account (from other videos too) and the ones it posted in the
    last day."""
    mine = {}
    for r in rows:
        acc = db.post_account(r)
        mine.setdefault(acc and acc['account_id'], (acc, []))[1].append(times[r['clip']] or now)
    out = []
    for key, (acc, new) in mine.items():
        others = []
        for p in db.rows(f"SELECT * FROM posts WHERE platform='instagram' AND (state IN ({','.join('?' * len(db.ACTIVE))}) "
                         "OR (state='live' AND posted_at > ?))", (*db.ACTIVE, db.iso(now - planner.DAY))):
            a = db.post_account(p)
            if (a and a['account_id']) == key:
                others.append(db.parse(p['posted_at'] if p['state'] == 'live' else p['when_utc']) or now)
        peak = planner.busiest_day(new + others)
        if peak > INSTAGRAM_DAY:
            where = f' on {acc["name"]}' if acc else ''
            also = ", counting the posts already scheduled there" if planner.busiest_day(new) < peak else ''
            out.append(f'Up to {peak} Instagram posts{where} fall in one day{also}, and Instagram allows '
                       f'{INSTAGRAM_DAY} a day per account, so the rest would fail. Spread over more time, or start later.')
    return out


def last_posts():
    """0.20.2: {YouTube channel id: its latest YouTube post still on its way, from any video}, so a new spread can
    start after the last one on the channel its clips go to (another channel's posts don't count). A post with no
    channel of its own goes to the default one, as in db.post_account. A channel with nothing scheduled isn't in it."""
    default = (db.active_account('youtube') or {}).get('account_id')
    rows = db.rows(f"SELECT COALESCE(NULLIF(p.account, ''), ?) goes_to, MAX(p.when_utc) when_utc, c.no, b.title, b.project "
                   "FROM posts p JOIN clips c ON c.id=p.clip_id JOIN batches b ON b.id=c.batch_id "
                   f"WHERE p.platform='youtube' AND p.state IN ({','.join('?' * len(db.ACTIVE))}) AND p.when_utc > ? "
                   "GROUP BY goes_to", (default, *db.ACTIVE, db.iso(db.now())))
    return {r['goes_to']: {'when': settings.to_local(db.parse(r['when_utc'])), 'no': r['no'],
                           'video': r['title'] or r['project']} for r in rows if r['goes_to']}


def last_post():
    """The latest post still on its way (any video, any account): what the page starts after when no YouTube channel
    is connected (see last_posts)."""
    p = db.one(f"SELECT p.when_utc, p.platform, c.no, b.title, b.project FROM posts p JOIN clips c ON c.id=p.clip_id "
               f"JOIN batches b ON b.id=c.batch_id WHERE p.state IN ({','.join('?' * len(db.ACTIVE))}) AND p.when_utc > ? "
               "ORDER BY p.when_utc DESC LIMIT 1", (*db.ACTIVE, db.iso(db.now())))
    return p and {'when': settings.to_local(db.parse(p['when_utc'])), 'platform': p['platform'], 'no': p['no'],
                  'video': p['title'] or p['project']}


def batch_platform(request, body):
    """One platform on or off for every clip of the batch that is still a draft (scheduled and live
    posts are left as they are)."""
    bid = int(request.path_params['id'])
    plat = body.get('platform')
    if plat not in ('youtube', 'instagram', 'facebook'):
        raise ApiError('Unknown platform.')
    db.run("UPDATE posts SET enabled=? WHERE platform=? AND state='draft' AND clip_id IN "
           "(SELECT id FROM clips WHERE batch_id=? AND removed=0)", (int(bool(body.get('enabled'))), plat, bid))
    return batch_view(bid)


def batch_account(request, body):
    """0.13: one account for one platform, on every clip of the batch that is still a draft (as the platform
    switch: scheduled and live posts are left as they are). The default account is saved as '', so it follows
    the default, as a pick on one clip does."""
    bid = int(request.path_params['id'])
    plat = body.get('platform')
    if plat not in settings.NAMES:
        raise ApiError('Unknown platform.')
    if not db.one('SELECT id FROM batches WHERE id=?', (bid,)):
        raise ApiError('No such batch.', 404)
    aid = str(body.get('account') or '')
    if not aid or not any(a['account_id'] == aid for a in db.accounts(plat)):
        raise ApiError('That account is not connected (Accounts page).')
    default = db.active_account(plat)
    db.run("UPDATE posts SET account=?, updated=? WHERE platform=? AND state='draft' AND clip_id IN "
           "(SELECT id FROM clips WHERE batch_id=? AND removed=0)",
           (None if default and default['account_id'] == aid else aid, db.iso(db.now()), plat, bid))
    return batch_view(bid)


def schedule(request, body):
    """Schedule the given posts (or every ticked draft of a batch). Posts with problems are skipped and
    listed with their reasons. now=True ("Post now"): every one goes out at once, whatever time it had."""
    if 'batch' in body:
        ids = [r['id'] for r in db.rows("SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.batch_id=? "
                                        "AND c.removed=0 AND p.enabled=1 AND p.state='draft'", (int(body['batch']),))]
    else:
        ids = [int(i) for i in body.get('ids', [])]
    post_now = bool(body.get('now'))
    done, now_n, skipped = 0, 0, []
    for pid in ids:
        p = db.post_full(pid)
        if not p or p['state'] != 'draft' or not p['enabled']:
            continue
        if post_now:
            p['when_utc'] = None
        why = list(rules.check(p['platform'], p['title'], p['body'], p['clip'])[0])
        if not db.post_account(p):
            why.append(f"The {settings.NAMES[p['platform']]} account picked for it is no longer connected (Accounts page)."
                       if p.get('account') else f"{settings.NAMES[p['platform']]} is not connected (Accounts page).")
        if not Path(p['clip']['file']).exists():
            why.append('The video file is gone from its folder.')
        when = db.parse(p['when_utc'])
        if when and when < db.now():
            why.append('This time has passed. Pick a later time, or clear it to post now.')
        if why:
            skipped.append({'id': pid, 'clip': p['clip']['no'], 'platform': p['platform'], 'why': why})
            continue
        db.update_post(pid, state='scheduled', attempts=0, error=None, next_try=None,
                       **({'when_utc': None} if post_now else {}))
        db.log(pid, 'post now' if post_now else f"scheduled for {p['when_utc'] or 'now'}")
        done += 1
        now_n += not when
    poke()
    return {'scheduled': done, 'now': now_n, 'skipped': skipped}


def cancel_post(pid):
    lk = with_lock(pid)
    try:
        p = db.post_full(pid)
        if p['state'] in ('uploading', 'publishing'):
            raise ApiError('This post is being sent right now. Try again in a minute.', 409)
        if p['state'] == 'live':
            raise ApiError('This post is already live; delete it on the platform itself.')
        if p['remote_id'] and p['state'] in ('processing', 'waiting', 'held'):
            p['when'] = db.parse(p['when_utc'])
            platform(p['platform']).cancel(p, db.post_account(p))
        db.update_post(pid, state='cancelled', remote_id=None, remote={}, prepared_at=None, next_try=None)
        db.log(pid, 'cancelled')
    finally:
        lk.release()


def post_action(request, body):
    pid = int(request.path_params['id'])
    action = request.path_params['action']
    s = settings.load()
    p = db.post(pid)
    if not p:
        raise ApiError('No such post.', 404)
    if action == 'cancel':
        cancel_post(pid)
    elif action == 'draft':                         # back to the Post page (after cancel / fail)
        if p['state'] not in ('cancelled', 'failed', 'missed'):
            raise ApiError('Only cancelled, failed or missed posts can go back to drafts.')
        db.update_post(pid, state='draft', remote_id=None, remote={}, prepared_at=None, error=None, attempts=0)
    elif action in ('retry', 'now', 'time'):
        if p['state'] not in ('failed', 'missed', 'draft'):
            raise ApiError('Only failed, missed or draft posts can be sent again.')
        when = None
        if action == 'time':
            when = settings.from_local(body.get('when', ''), s)
            if when < db.now():
                raise ApiError('Pick a time in the future.')
        elif action == 'retry':
            old = db.parse(p['when_utc'])
            when = old if old and old > db.now() else None
        f = {'state': 'scheduled', 'when_utc': db.iso(when) if when else None, 'attempts': 0, 'next_try': None,
             'error': None}
        if p['state'] == 'failed' and p['remote_id']:
            f.update(remote_id=None, remote={}, prepared_at=None)
        db.update_post(pid, **f)
        db.log(pid, f'{action}: scheduled for {f["when_utc"] or "now"}')
        poke()
    elif action == 'skip':
        db.update_post(pid, state='cancelled')
    else:
        raise ApiError('Unknown action.', 404)
    return post_view(db.post(pid), db.one('SELECT * FROM clips WHERE id=?', (p['clip_id'],)), s)


def listing(states, order, limit=None, offset=0, ids=None):
    """Posts in these states with their clip and video. limit None: all of them (the Queue pages them itself).
    ids (0.18): only these posts, in this order."""
    s = settings.load()
    out = []
    page = f' LIMIT {int(limit)} OFFSET {int(offset)}' if limit else ''
    only = f" AND p.id IN ({','.join(str(int(i)) for i in ids) or '0'})" if ids is not None else ''
    for p in db.rows(f"SELECT p.*, c.no, c.title clip_title, c.duration, c.size, c.file clip_file, c.cover, c.cover_v, "
                     f"b.project, b.title video, b.id batch "
                     f"FROM posts p JOIN clips c ON c.id=p.clip_id JOIN batches b ON b.id=c.batch_id "
                     f"WHERE p.state IN ({','.join('?' * len(states))}){only} ORDER BY {order}{page}", states):
        v = post_view(p, {'duration': p['duration'], 'size': p['size']}, s)
        v.update(no=p['no'], clip_title=p['clip_title'], video=p['video'] or p['project'], batch=p['batch'],
                 clip_id=p['clip_id'],                    # 0.18: no still frame when the clip's file is gone
                 thumb=cover_url({'id': p['clip_id'], 'cover': p['cover'], 'cover_v': p['cover_v']})
                 or (f"/media/thumb/{p['clip_id']}" if Path(p['clip_file'] or '').exists() else None),
                 posted=settings.to_local(db.parse(p['posted_at']), s) if p['posted_at'] else '',
                 updated=settings.to_local(db.parse(p['updated']), s) if p['updated'] else '')
        out.append(v)
    if ids is not None:
        at = {int(i): k for k, i in enumerate(ids)}
        out.sort(key=lambda v: at[v['id']])
    return out


def by_views(states):
    """0.18: these posts' ids, most views first (each post's best reading, as the Posted page shows it); posts
    without numbers after, newest first, as before."""
    readings = {}
    for r in db.rows('SELECT post_id, taken, age_days, data FROM stats ORDER BY post_id, taken'):
        readings.setdefault(r['post_id'], []).append({**r, 'data': json.loads(r['data'] or '{}')})

    def views(pid):
        b = stats.best(readings.get(pid, []))
        return (stats.numbers(b['data']).get('reach') or 0) if b else -1

    ids = [r['id'] for r in db.rows(
        f"SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id JOIN batches b ON b.id=c.batch_id "
        f"WHERE p.state IN ({','.join('?' * len(states))}) ORDER BY p.updated DESC, p.id DESC", states)]
    return sorted(ids, key=lambda i: -views(i))           # a stable sort: equal views keep newest first


def queue(request, body):
    # every waiting post (0.16: no longer cut at 300; one video's 97 clips on 3 platforms are 291 posts)
    return listing((*db.ACTIVE, 'missed', 'held'), "COALESCE(p.when_utc, '0'), p.id")


# ---------- hold (0.15): stop scheduled posts from going out, and send them on later ----------

def _hold_ids(body, held, state=None):
    if body.get('all'):
        return hold.ids_for(None, held, state)
    if body.get('batch'):
        return hold.ids_for(int(body['batch']), held, state)
    return [int(i) for i in body.get('ids') or []]


def hold_posts(request, body):
    """{batch: id} | {all: true} | {ids: [...]}: hold them. -> {held, removed, failed: [{id, clip, platform, why}]}"""
    r = hold.hold(_hold_ids(body, held=False))
    poke()
    return r


def resume_posts(request, body):
    """{batch | all | ids, mode: keep | move | drafts, start: 'YYYY-MM-DDTHH:MM' (move; empty: now)}."""
    s = settings.load()
    try:
        start = settings.from_local(body['start'], s) if body.get('start') else None
        r = hold.resume(_hold_ids(body, held=True), body.get('mode') or 'keep', start, h=planner.hours(s))
    except ValueError as e:
        raise ApiError(str(e))
    poke()
    return r


def retry_posts(request, body):
    """0.18: {batch | all | ids, mode: keep | every | drafts, every: minutes, start}: send failed posts again.
    -> {retried, failed: [{id, clip, platform, why}]} (failed: left as they were, e.g. the clip file is gone).
    0.19: {every_days} instead of every counts a day as one stretch of posting hours."""
    s = settings.load()
    h = planner.hours(s)
    try:
        start = settings.from_local(body['start'], s) if body.get('start') else None
    except ValueError:
        raise ApiError('Type the start as a date and a time.')
    try:
        every = (float(body['every']) if body.get('every') not in (None, '')
                 else float(body['every_days']) * planner.day_minutes(h) if body.get('every_days') not in (None, '')
                 else None)
    except (TypeError, ValueError):
        raise ApiError('Type the gap as a number.')
    try:
        r = hold.retry(_hold_ids(body, held=False, state='failed'), body.get('mode') or 'keep', start, every=every, h=h)
    except ValueError as e:
        raise ApiError(str(e))
    poke()
    return r


POSTED_SHOW = {'all': db.DONE, 'live': ('live',), 'failed': ('failed',), 'cancelled': ('cancelled',)}


def posted(request, body):
    """Done posts, newest first, one page at a time. ?show=all|live|failed|cancelled, ?limit= how many (the page's
    20, 50 or 100), ?offset= how many newer ones come before it, ?sort=views (0.18): most views first.
    -> {posts, counts: {live, failed, cancelled} over every post, total: how many match ?show}"""
    states = POSTED_SHOW.get(request.query_params.get('show', 'all'))
    if not states:
        raise ApiError('Unknown filter.')
    try:
        limit = max(1, min(int(request.query_params.get('limit', 300)), 5000))
        offset = max(0, int(request.query_params.get('offset', 0)))
    except ValueError:
        raise ApiError('The limit and offset must be numbers.')
    if request.query_params.get('sort') == 'views':
        out = listing(states, 'p.id', ids=by_views(states)[offset:offset + limit])
    else:
        out = listing(states, 'p.updated DESC, p.id DESC', limit, offset)  # the id keeps pages apart on equal times
    for v in out:                                  # how a live post did (0.10): its best reading
        if v['state'] == 'live':
            b = stats.best(stats.readings(v['id']))
            if b:
                v['numbers'] = {**stats.numbers(b['data']), 'age_days': b['age_days']}
    n = {r['state']: r['n'] for r in db.rows(       # the same joins as listing(), so the counts match the list
        f"SELECT p.state, COUNT(*) n FROM posts p JOIN clips c ON c.id=p.clip_id JOIN batches b ON b.id=c.batch_id "
        f"WHERE p.state IN ({','.join('?' * len(db.DONE))}) GROUP BY p.state", db.DONE)}
    counts = {s: n.get(s, 0) for s in db.DONE}
    return {'posts': out, 'counts': counts, 'total': sum(counts[s] for s in states)}


# ---------- catch up (0.12): the missed posts one at a time, while this computer is on ----------

def catchup_start(request, body):
    """{gap_min}: switch catch up on, or change its gap while it runs."""
    try:
        gap = int(body.get('gap_min') or 0)
    except (TypeError, ValueError):
        raise ApiError('Pick one of the gaps on the page.')
    catchup.start(gap)
    poke()
    return catchup.view()


def catchup_pause(request, body):
    catchup.pause()
    return catchup.view()


def catchup_skip(request, body):
    n = catchup.skip_all()
    return {**catchup.view(), 'skipped': n}


def numbers_gaps(request, body):
    return stats.gaps()


def save_settings(request, body):
    if 'posting_hours' in body:                     # 0.19: two times of day, not the same; checked before saving
        ph = body['posting_hours'] if isinstance(body['posting_hours'], dict) else {}
        ph = {**settings.load()['posting_hours'], **ph}
        try:
            a, b = planner.clock(ph.get('from')), planner.clock(ph.get('to'))
        except (TypeError, ValueError):
            raise ApiError('Type the posting hours as two times of day, like 09:00 and 21:00.')
        if a == b:
            raise ApiError('Posting hours need an end time that differs from the start.')
        body = {**body, 'posting_hours': {'on': bool(ph.get('on')), 'from': f'{a // 60:02d}:{a % 60:02d}',
                                          'to': f'{b // 60:02d}:{b % 60:02d}'}}
    if 'youtube_categories' in body:                # 0.20: channel id -> category id ('' = the default)
        cats = body['youtube_categories'] if isinstance(body['youtube_categories'], dict) else {}
        body = {**body, 'youtube_categories': {str(k): str(v) for k, v in cats.items()
                                               if k and isinstance(v, (str, int)) and (v == '' or str(v).isdigit())}}
    if 'youtube_category' in body and not str(body['youtube_category'] or '').isdigit():
        raise ApiError('Pick a YouTube category from the list.')
    s = settings.save(body)
    try:
        settings.to_local(db.now(), s)
    except Exception:
        raise ApiError('Unknown time zone.')
    return s


# ---------- apps and accounts ----------

def redirect(name):
    """Where Google / Meta send the browser back. Google: the page's own address (desktop apps use the plain
    loopback address). Meta: a fixed localhost address, which Meta allows while the app is in development."""
    port = paths.app_info()['port']
    return f'http://localhost:{port}/oauth/meta' if name == 'meta' else f'http://127.0.0.1:{port}/'


def save_app(request, body):
    name = request.path_params['name']
    if name == 'google':
        cfg = body.get('client') or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except ValueError:
                raise ApiError('That is not the JSON file Google gave you (client_secret_....json).')
        inner = cfg.get('installed') or cfg.get('web') or cfg
        if not inner.get('client_id') or not inner.get('client_secret'):
            raise ApiError('The file needs client_id and client_secret. Download it again from Google Cloud '
                           '(Clients -> your Desktop client -> Download JSON).')
        if 'web' in cfg:
            raise ApiError('This is a "Web application" client. Make a "Desktop app" client instead '
                           '(docs/connect-accounts.md).')
        vault.put('app:google', {'client_id': inner['client_id'], 'client_secret': inner['client_secret']})
    elif name == 'meta':
        app_id, secret_ = str(body.get('app_id', '')).strip(), str(body.get('app_secret', '')).strip()
        if not app_id.isdigit() or len(secret_) < 16:
            raise ApiError('Paste the App ID (only digits) and the App Secret from the Meta app\'s Basic settings.')
        vault.put('app:meta', {'app_id': app_id, 'app_secret': secret_})
    else:
        raise ApiError('Unknown app.', 404)
    return {'ok': True}


def delete_app(request, body):
    vault.delete('app:' + request.path_params['name'])
    return {'ok': True}


def connect(request, body):
    name = request.path_params['name']
    mod = login_module(name)
    url, data = mod.login_start(redirect(name))
    st = data['state']
    PENDING[st] = (name, data, time.time())
    for k in [k for k, v in PENDING.items() if time.time() - v[2] > 1800]:
        PENDING.pop(k, None)
    return {'url': url}


def login_module(name):
    if name == 'google':
        from .platforms import youtube
        return youtube
    if name == 'meta':
        from .platforms import meta
        return meta
    raise ApiError('Unknown login.', 404)


async def oauth_callback(request: Request, name=None):
    """Google / Meta send the browser back here after "Allow". Checked by the one-time `state` value (the
    cookie isn't sent on a return from another site, so it can't be the check)."""
    if not host_ok(request):
        return Response('wrong host', 403)
    name = name or request.path_params['name']
    q = dict(request.query_params)
    pending = PENDING.pop(q.get('state', ''), None)
    back = f"{paths.base_url()}/#/accounts"
    if not pending or pending[0] != name:
        return HTMLResponse(page_msg('This login link is old or was already used. Go back to PostKaro and press '
                                     'Connect again.', back), 400)
    if 'error' in q or 'code' not in q:
        why = q.get('error_description') or q.get('error_reason') or q.get('error') or 'no permission was given'
        return HTMLResponse(page_msg(f'The login was not completed ({why}).', back), 400)
    try:
        saved = await run_in_threadpool(login_module(name).login_finish, q, pending[1], redirect(name))
    except PlatformError as e:
        return HTMLResponse(page_msg(str(e), back), 400)
    names = ', '.join(f"{settings.NAMES[a['platform']]}: {a['name']}" for a in saved) or 'nothing'
    return HTMLResponse(page_msg(f'Connected ({names}). You can close this tab.', back, ok=True))


def page_msg(text, back, ok=False):
    from html import escape
    return (f'<!doctype html><meta charset="utf-8"><title>PostKaro</title><body style="font:16px system-ui;'
            f'max-width:560px;margin:15vh auto;padding:0 16px"><h2>{"✅" if ok else "⚠"} PostKaro</h2>'
            f'<p>{escape(text)}</p><p><a href="{escape(back)}">Back to PostKaro</a></p>'
            f'{"<script>setTimeout(()=>location.href=" + json.dumps(back) + ",1500)</script>" if ok else ""}')


def account_action(request, body):
    plat, aid, action = request.path_params['platform'], request.path_params['aid'], request.path_params['action']
    a = next((x for x in db.accounts(plat) if x['account_id'] == aid), None)
    if not a:
        raise ApiError('No such account.', 404)
    if action == 'check':
        return account_view(worker.check_account(a) or a)
    if action == 'activate':
        db.run('UPDATE accounts SET active=(account_id=?) WHERE platform=?', (aid, plat))
        return {'ok': True}
    if action == 'disconnect':
        mod = login_module('google' if plat == 'youtube' else 'meta')
        mod.disconnect(a)
        db.run('DELETE FROM accounts WHERE platform=? AND account_id=?', (plat, aid))
        return {'ok': True}
    raise ApiError('Unknown action.', 404)


# ---------- page, media, health ----------

def asset_version():
    """The ?v= on the page's styles and scripts: it changes whenever one of those files changes, so a browser
    never keeps an old style.css or app.js after an update (the version number alone stays the same)."""
    newest = max((int(f.stat().st_mtime) for f in paths.WEB.iterdir() if f.suffix in ('.css', '.js')), default=0)
    return f'{__version__}-{newest}'


async def index(request: Request):
    if not host_ok(request):
        return Response('wrong host', 403)
    st = request.query_params.get('state')
    if st and st in PENDING and PENDING[st][0] == 'google':     # Google's login coming back
        return await oauth_callback(request, 'google')
    if not authed(request):
        return HTMLResponse(page_msg('Open PostKaro with its link. In a terminal, in the PostKaro folder: '
                                     'python run.py open', paths.base_url()), 401)
    html = (paths.WEB / 'index.html').read_text(encoding='utf-8').replace('{{KEY}}', key()) \
        .replace('{{VERSION}}', asset_version())
    r = HTMLResponse(html, headers={'Cache-Control': 'no-store'})
    r.set_cookie('pk', key(), httponly=True, samesite='strict', max_age=3600 * 24 * 365)
    if request.query_params.get('k'):                # drop the key from the address bar (the #/page stays)
        r = RedirectResponse('/', 303)
        r.set_cookie('pk', key(), httponly=True, samesite='strict', max_age=3600 * 24 * 365)
    return r


async def media(request: Request):
    if not host_ok(request) or not authed(request):
        return Response('no', 403)
    c = db.one('SELECT file FROM clips WHERE id=?', (int(request.path_params['id']),))
    if not c or not Path(c['file']).exists():
        return Response('not found', 404)
    return FileResponse(c['file'], media_type='video/mp4')


def make_thumb(cid):
    """A still frame for the video player (made once with ffmpeg, kept in the data folder)."""
    import shutil
    import subprocess
    c = db.one('SELECT file FROM clips WHERE id=?', (cid,))
    if not c or not Path(c['file']).exists() or not shutil.which('ffmpeg'):
        return None
    f = Path(c['file'])
    out = paths.data_dir() / 'thumbs' / f'{cid}-{int(f.stat().st_mtime)}.jpg'
    if not out.exists():
        out.parent.mkdir(exist_ok=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '1', '-i', str(f), '-frames:v', '1', '-vf', 'scale=360:-2',
                        '-q:v', '4', str(out)], capture_output=True, timeout=60)
    return out if out.exists() else None


async def thumb(request: Request):
    if not host_ok(request) or not authed(request):
        return Response('no', 403)
    out = await run_in_threadpool(make_thumb, int(request.path_params['id']))
    if not out:
        return Response('no still frame', 404)
    return FileResponse(out, media_type='image/jpeg', headers={'Cache-Control': 'max-age=86400'})


async def health(request: Request):
    return JSONResponse({'app': 'postkaro', 'version': __version__})


@asynccontextmanager
async def lifespan(app):
    global WORKER
    db.connect().close()
    WORKER = worker.Worker()
    WORKER.start()
    numbers = stats.StatsWorker()                  # 0.10: how live posts did, read in the background
    numbers.start()
    yield
    numbers.stop()
    WORKER.stop()


def routes():
    R = Route
    return [
        R('/', index), R('/health', health), R('/media/clip/{id:int}', media), R('/media/thumb/{id:int}', thumb),
        R('/media/cover/{id:int}', cover_file),
        R('/api/clip/{id:int}/cover-frame', api(cover_frame), methods=['POST']),
        R('/api/clip/{id:int}/cover', cover_upload, methods=['PUT']),
        R('/api/clip/{id:int}/cover', api(cover_remove), methods=['DELETE']),
        R('/oauth/{name}', oauth_callback),
        R('/api/state', api(state)), R('/api/batches', api(batches)),
        R('/api/batch/{id:int}', api(batch)), R('/api/import', api(import_), methods=['POST']),
        R('/api/batch/{id:int}/plan', api(plan), methods=['POST']),
        R('/api/batch/{id:int}/spread', api(spread), methods=['POST']),
        R('/api/batch/{id:int}/platform', api(batch_platform), methods=['POST']),
        R('/api/batch/{id:int}/account', api(batch_account), methods=['POST']),
        R('/api/hold', api(hold_posts), methods=['POST']), R('/api/resume', api(resume_posts), methods=['POST']),
        R('/api/retry', api(retry_posts), methods=['POST']),
        R('/api/schedule', api(schedule), methods=['POST']),
        R('/api/post/{id:int}', api(edit_post), methods=['PATCH']),
        R('/api/post/{id:int}/{action}', api(post_action), methods=['POST']),
        R('/api/clip/{id:int}/remove', api(remove_clip), methods=['POST']),
        R('/api/clip/{id:int}/restore', api(remove_clip), methods=['POST']),
        R('/api/queue', api(queue)), R('/api/posted', api(posted)), R('/api/numbers/gaps', api(numbers_gaps)),
        R('/api/catchup', api(catchup_start), methods=['POST']),
        R('/api/catchup/pause', api(catchup_pause), methods=['POST']),
        R('/api/catchup/skip', api(catchup_skip), methods=['POST']),
        R('/api/studio', api(studio_list)), R('/api/studio/clip/{id:int}', api(studio_clip)),
        R('/api/studio/clip/{id:int}/lines', api(studio_lines)),
        R('/api/studio/clip/{id:int}/apply', api(studio_apply), methods=['POST']),
        R('/api/studio/clip/{id:int}/undo', api(studio_undo), methods=['POST']),
        R('/api/studio/job/{jid}', api(studio_job)),
        R('/api/settings', api(save_settings), methods=['PUT']),
        R('/api/apps/{name}', api(save_app), methods=['POST']),
        R('/api/apps/{name}', api(delete_app), methods=['DELETE']),
        R('/api/connect/{name}', api(connect), methods=['POST']),
        R('/api/account/{platform}/{aid}/{action}', api(account_action), methods=['POST']),
        Mount('/static', StaticFiles(directory=paths.WEB), name='static'),
    ]


class NoLiveConnection:
    """0.18: something in the browser (an extension or an open page) asks PostKaro's port for a live connection (a
    WebSocket) every 30 seconds. PostKaro has none: say no at once, and write who asked once a day (its origin and
    path) instead of two warning lines every time."""

    def __init__(self, app):
        self.app, self.noted = app, None

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            h = dict(scope.get('headers') or [])
            if h.get(b'upgrade', b'').lower() == b'websocket':
                today = time.strftime('%Y-%m-%d')
                if self.noted != today:
                    self.noted = today
                    who = h.get(b'origin', b'no origin').decode('latin-1')[:120]
                    print(f"Something asks PostKaro for a live connection (origin: {who}, path: {scope.get('path')}). "
                          f"PostKaro has none and says no. This line shows once a day.", flush=True)
                await send({'type': 'http.response.start', 'status': 400,
                            'headers': [(b'content-type', b'text/plain'), (b'connection', b'close')]})
                await send({'type': 'http.response.body', 'body': b'PostKaro has no live connection.'})
                return
        await self.app(scope, receive, send)


def make_app():
    from starlette.middleware import Middleware
    return Starlette(routes=routes(), lifespan=lifespan, middleware=[Middleware(NoLiveConnection)])


class QuietUpgrades:
    """0.18: drop uvicorn's two warning lines for each live-connection request (NoLiveConnection answers them)."""

    def filter(self, record):
        m = record.getMessage()
        return not (m.startswith('Unsupported upgrade request') or m.startswith('No supported WebSocket library'))


def serve():
    import logging
    import uvicorn
    logging.getLogger('uvicorn.error').addFilter(QuietUpgrades())
    info = paths.app_info()
    uvicorn.run(make_app(), host='127.0.0.1', port=int(info['port']), log_level='warning', log_config=None)
