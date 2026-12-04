"""The background part: moves every post along at its time, checks logins, sends notifications.

It wakes every 20 seconds (and at once after the page schedules something). One post is handled at a
time, so a big upload never runs next to another one (low memory, simple). See db.py for the states.

  YouTube, Facebook  scheduled -> uploading -> processing -> waiting (the platform makes it live at its
                     time) -> live
  Instagram          scheduled -> (up to 23 h before its time) uploading -> processing -> waiting ->
                     (at its time) publishing -> live

Late posts (the laptop was off, or the uploads kept failing until after the time): with the "late"
setting "ask" they become `missed` and the page asks what to do; with "post" they go out at once.
Catch up (catchup.py, 0.12) sends the missed ones one at a time, a set gap apart, while the computer is on.
"""
import json
import threading
import traceback
from datetime import date, timedelta

from . import catchup, db, notify, settings
from .platforms import get as platform
from .platforms.base import PlatformError

TICK = 20                                   # seconds between rounds
HEALTH_EVERY = timedelta(hours=6)
RETRY = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15)]
# a platform-side fault (PlatformError.patient), e.g. Instagram's upload server timing out (Meta error 1363008):
# it comes and goes from minute to minute, so two quick tries first, then longer waits; each try is a new upload
RETRY_PATIENT = [timedelta(minutes=m) for m in (1, 2, 5, 15, 30, 60, 120)]
PROCESSING_LIMIT = timedelta(hours=2)
LIVE_LIMIT = timedelta(hours=1)             # remote-scheduled post still not live this long after its time
REUPLOAD_AFTER = timedelta(hours=23)        # an Instagram upload expires after 24 h
WARN_DAYS = (7, 1)
WAIT_TAG = 'Waiting: '                      # 0.18: how the error of a post waiting for its account's limit begins

progress = {}                               # post id -> 0..1 while uploading (shown on the page)
_locks, _guard = {}, threading.Lock()


def lock(pid):
    with _guard:
        return _locks.setdefault(pid, threading.Lock())


def label(p):
    c = p['clip']
    return f"#{c['no']} {c['title'] or ''}".strip()


def tick(now=None):
    now = now or db.now()
    s = settings.load()
    try:
        catchup.step(now, s)                         # 0.12: the next missed post, when its turn has come
    except Exception:                                # a bug there must not stop the queue
        traceback.print_exc()
    ids = [r['id'] for r in db.rows(
        f"SELECT id FROM posts WHERE state IN ({','.join('?' * len(db.ACTIVE))}) "
        "ORDER BY COALESCE(when_utc, '0'), id", db.ACTIVE)]
    for pid in ids:
        lk = lock(pid)
        if not lk.acquire(blocking=False):
            continue
        try:
            step(pid, now, s)
        finally:
            lk.release()
    health(now)


def step(pid, now, s):
    p = db.post_full(pid)
    if not p or p['state'] not in db.ACTIVE:
        return
    if p['next_try'] and db.parse(p['next_try']) > now:
        return
    plat = platform(p['platform'])
    acc = db.post_account(p)
    when = db.parse(p['when_utc'])
    p['when'] = when
    grace = timedelta(minutes=int(s.get('late_grace_min') or 15))
    st = p['state']
    try:
        if not acc and p.get('account'):
            raise PlatformError(f'The {settings.NAMES[p["platform"]]} account picked for this post is no longer '
                                f'connected. Connect it again on the Accounts page (or move the post back to drafts '
                                f'and pick another), then press Retry.')
        if not acc:
            raise PlatformError(f'{settings.NAMES[p["platform"]]} is not connected. Connect it on the Accounts page, '
                                f'then press Retry.')
        if st == 'scheduled':
            if p.get('after_post'):
                if linked(p, now):
                    return                                  # 0.11: waits for the video it links to
                when = p['when']
            if when and plat.remote_schedule and plat.max_ahead and when - now > plat.max_ahead:
                return                                      # too far ahead for the platform: wait
            if when and not plat.remote_schedule and plat.upload_ahead and when - now > plat.upload_ahead:
                return                                      # Instagram: not inside the last 23 h yet
            if when and now > when + grace:
                if s.get('late') != 'post':
                    return missed(p, when)
                when = None
            if when and when - now < plat.min_ahead:
                when = None                                 # too close to schedule: post at once
            if wait_limit(p, acc, now):
                return                                      # 0.18: the account waits for a limit (daily uploads)
            if when is None and p['when_utc']:
                db.update_post(pid, when_utc=None)
            p['when'] = when
            missing_file(p)                                 # 0.18: a clip file that is gone fails in plain words
            db.update_post(pid, state='uploading', error=None, account=acc['account_id'])   # every later step uses it
            progress[pid] = 0.0
            remote = plat.upload(p, acc, lambda f: progress.__setitem__(pid, max(0.0, min(1.0, f))))
            progress.pop(pid, None)
            note = remote.pop('note', None)
            db.update_post(pid, state='processing', remote_id=str(remote.get('id')), remote=remote,
                           prepared_at=db.iso(now), attempts=0, next_try=None, note=note)
            db.log(pid, 'uploaded')
            clear_limit(acc)
        elif st == 'processing':
            status, info = plat.poll(p, acc)
            if status == 'processing':
                if p['prepared_at'] and now - db.parse(p['prepared_at']) > PROCESSING_LIMIT:
                    fail(p, f'{settings.NAMES[p["platform"]]} was still processing the video after 2 hours.')
            elif status == 'ready':
                touch_cover(p, plat, acc)
                db.update_post(pid, state='waiting', attempts=0, next_try=None)
                if not plat.remote_schedule and (when is None or now >= when):
                    step_publish(p, now, s, grace)
            elif status == 'live':
                touch_cover(p, plat, acc)
                live(p, info, now)
            else:
                fail(p, info or 'The platform rejected the video.')
        elif st == 'waiting':
            if plat.remote_schedule:
                touch_cover(p, plat, acc)                   # a thumbnail changed after the upload
                if when and now < when:
                    return
                status, info = plat.poll(p, acc)
                if status == 'live':
                    live(p, info, now)
                elif status == 'failed':
                    fail(p, info or 'The platform rejected the video.')
                else:
                    since = when or db.parse(p['prepared_at']) or now
                    if now > since + LIVE_LIMIT:
                        fail(p, f'It was not live an hour after its time. Check it on {settings.NAMES[p["platform"]]}.')
            else:
                prepared = db.parse(p['prepared_at'])
                if when and now < when:
                    if prepared and now - prepared > REUPLOAD_AFTER:
                        plat.cancel(p, acc)
                        db.update_post(pid, state='scheduled', remote_id=None, remote={}, prepared_at=None)
                        db.log(pid, 'upload expired before its time: uploading again')
                    return
                step_publish(p, now, s, grace)
        elif st == 'uploading':                              # left over from a stop in the middle
            db.update_post(pid, state='scheduled')
        elif st == 'publishing':
            status, info = plat.poll(p, acc)
            if status == 'live':
                live(p, info, now)
            else:
                db.update_post(pid, state='waiting')
    except PlatformError as e:
        progress.pop(pid, None)
        problem(p, st, e, now)
    except Exception as e:                                  # a bug or something unexpected: retry, then fail
        progress.pop(pid, None)
        db.log(pid, 'error: ' + traceback.format_exc(limit=3))
        problem(p, st, PlatformError(f'Unexpected problem: {e}', retry=True), now)


def touch_cover(p, plat, acc):
    """Set the clip's custom thumbnail on the uploaded video when the platform can take it. Never stops a
    post: any problem becomes a note on it (network trouble: tried again next round)."""
    try:
        r = plat.apply_cover(p, acc)
    except PlatformError as e:
        if e.retry:
            return
        r = {'cover_v': p['clip'].get('cover_v'), 'note': f'Custom thumbnail not set: {e}'}
    except Exception as e:                                  # a bug here must not cost the post
        db.log(p['id'], 'cover error: ' + traceback.format_exc(limit=3))
        r = {'cover_v': p['clip'].get('cover_v'), 'note': f'Custom thumbnail not set: {e}'}
    if not r:
        return
    note = r.pop('note', None)
    p['remote'] = {**p['remote'], **r}
    db.update_post(p['id'], remote=p['remote'], note=note)
    db.log(p['id'], f'thumbnail: {note or "set"}')


AFTER_GAP = timedelta(minutes=15)           # a teaser goes out this long after the video it links to is public


def linked(p, now):
    """0.11: a post that goes out after another (EditKaro's Instagram teaser after its YouTube video). It waits until
    that one is uploaded (and, when that one goes out at once, until it is live); then "{youtube_link}" in its text
    becomes the video's link, and its time is moved to at least AFTER_GAP after the video's. -> True while it waits."""
    dep = db.post(p['after_post'])
    name = settings.NAMES.get((dep or {}).get('platform'), 'YouTube')
    if not dep or dep['state'] in ('failed', 'cancelled', 'missed') or not dep['enabled']:
        raise PlatformError(f'The {name} video this post links to is not going out (failed, removed or not ticked). '
                            f'Post it first (or take the link out of this text), then press Retry.')
    if not dep.get('remote_id') or (not dep.get('when_utc') and dep['state'] != 'live'):
        why = (f'Waiting for the {name} video: schedule it first.' if dep['state'] == 'draft' else
               f'Waiting for the {name} video to be uploaded: its link goes into this text.')
        if p.get('note') != why:
            db.update_post(p['id'], note=why)
        db.update_post(p['id'], next_try=db.iso(now + timedelta(minutes=1)))
        return True
    link = f"https://youtu.be/{dep['remote_id']}" if dep['platform'] == 'youtube' else (dep.get('url') or '')
    if '{youtube_link}' in (p.get('body') or '') and link:
        p['body'] = p['body'].replace('{youtube_link}', link)
        db.update_post(p['id'], body=p['body'], note=f'Links to the {name} video: {link}')
    dep_when = db.parse(dep['when_utc'])
    if dep_when and (p['when'] or now) < dep_when + AFTER_GAP:
        p['when'] = dep_when + AFTER_GAP
        db.update_post(p['id'], when_utc=db.iso(p['when']))
        db.log(p['id'], f'moved to {db.iso(p["when"])}: after the {name} video')
    return False


def step_publish(p, now, s, grace):
    """Instagram at its time: press publish (or ask, when the laptop was off at the time)."""
    when = p['when']
    if when and now > when + grace and s.get('late') != 'post':
        return missed(p, when)
    prepared = db.parse(p['prepared_at'])
    plat = platform(p['platform'])
    acc = db.post_account(p)
    if prepared and now - prepared > timedelta(hours=24):
        db.update_post(p['id'], state='scheduled', remote_id=None, remote={}, prepared_at=None)
        db.log(p['id'], 'upload expired: uploading again')
        return
    if wait_limit(p, acc, now):
        return
    db.update_post(p['id'], state='publishing')
    res = plat.publish(p, acc) or {}
    remote = {**p['remote'], **res}
    db.update_post(p['id'], remote=remote)
    clear_limit(acc)
    live(p, res.get('url'), now)


# ---------- 0.18: limits on a whole account, and a clip file that is gone ----------

def at_text(t, now, s=None):
    """'at 18:20', 'tomorrow at 01:20' or 'on Dec 6 at 09:00', in the user's time."""
    s = s or settings.load()
    a, b = settings.to_local(t, s), settings.to_local(now, s)
    d = (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days
    day = '' if d <= 0 else 'tomorrow ' if d == 1 else f'on {date.fromisoformat(a[:10]):%b} {int(a[8:10])} '
    return f'{day}at {a[11:16]}'


def _save_extra(acc, extra):
    acc['extra'] = extra
    db.run('UPDATE accounts SET extra=? WHERE platform=? AND account_id=?',
           (json.dumps(extra), acc['platform'], acc['account_id']))


def limit_until(acc, now):
    """When the account's limit lifts (it reached YouTube's daily uploads, or Meta's guard), or None."""
    t = db.parse(((acc or {}).get('extra') or {}).get('limit_until'))
    return t if t and t > now else None


def wait_limit(p, acc, now):
    """Before an upload or a publish: while the account waits for a limit, the post waits with it (no try is
    made, so no try is wasted). -> True when it waits."""
    until = limit_until(acc, now)
    if not until:
        return False
    why = acc['extra'].get('limit_why') or 'The account reached a limit.'
    db.update_post(p['id'], next_try=db.iso(until), error=f'{WAIT_TAG}{why} PostKaro tries again {at_text(until, now)}.')
    return True


def hit_limit(p, st, e, now):
    """A platform said the account reached a limit (PlatformError.wait): the post goes back a step and waits, and so
    do the account's other posts; one notification when the limit starts, not one per post or per try."""
    until = now + e.wait
    acc = db.post_account(db.post(p['id']) or p)
    first = True
    if acc:
        extra = dict(acc.get('extra') or {})
        first = not extra.get('limit_since')
        _save_extra(acc, {**extra, 'limit_until': db.iso(until), 'limit_why': str(e),
                          'limit_since': extra.get('limit_since') or db.iso(now)})
    back = {'uploading': 'scheduled', 'publishing': 'waiting'}.get(st, st)
    at = at_text(until, now)
    db.update_post(p['id'], state=back, next_try=db.iso(until), error=f'{WAIT_TAG}{e} PostKaro tries again {at}.')
    db.log(p['id'], f'waits for a limit until {db.iso(until)}: {e}')
    if first:
        who = f' ({acc["name"]})' if acc and acc.get('name') else ''
        notify.send(f'⏸ {settings.NAMES[p["platform"]]}{who}: {e} Its posts wait; PostKaro tries again {at}.')


def clear_limit(acc):
    """Something went through: the account's limit is over."""
    extra = (acc or {}).get('extra') or {}
    if any(k.startswith('limit_') for k in extra):
        _save_extra(acc, {k: v for k, v in extra.items() if not k.startswith('limit_')})


def missing_file(p):
    """A clip whose video file is gone (deleted, or its folder moved) can't be posted: say so plainly, at once,
    instead of trying again three times with a raw error."""
    from pathlib import Path
    f = (p.get('clip') or {}).get('file')
    if f and not Path(f).exists():
        short = '/'.join(Path(f).parts[-3:])
        raise PlatformError(f"The clip's video file is gone (…/{short}). It was deleted, or its folder was moved. "
                            f"Make the clip again in ClipKaro, or cancel this post.")


def live(p, url, now=None):
    db.update_post(p['id'], state='live', url=url, error=None, posted_at=db.iso(now or db.now()), next_try=None)
    db.log(p['id'], f'live {url or ""}')
    notify.send(f'✅ {label(p)} is live on {settings.NAMES[p["platform"]]}')


def fail(p, reason):
    db.update_post(p['id'], state='failed', error=reason, next_try=None)
    db.log(p['id'], f'failed: {reason}')
    notify.send(f'❌ {label(p)} on {settings.NAMES[p["platform"]]}: {reason}', urgent=True)


def missed(p, when):
    # 0.18: a post kept back by its account's limit (see wait_limit) says so, not "the laptop was off"
    limit = (p.get('error') or '').startswith(WAIT_TAG)
    while_ = 'its account was waiting for a daily limit' if limit else 'this laptop was off'
    db.update_post(p['id'], state='missed')
    db.log(p['id'], f"missed its time ({'a limit on the account kept it back' if limit else 'the laptop was off'})")
    if settings.load()['catchup'].get('on'):          # 0.12: catch up sends it in its turn
        return notify.send(f'⏰ {label(p)} was due on {settings.NAMES[p["platform"]]} while {while_}: '
                           f'catch up sends it in its turn.')
    notify.send(f'⏰ {label(p)} was due on {settings.NAMES[p["platform"]]} while {while_}. '
                f'Open PostKaro to post it now, pick a new time or skip it, or catch up on the Queue page.',
                urgent=True)


def problem(p, st, e, now):
    if e.login:
        acc = db.post_account(db.post(p['id']) or p)
        if acc:
            db.run("UPDATE accounts SET status='broken', problem=? WHERE platform=? AND account_id=?",
                   (str(e), acc['platform'], acc['account_id']))
        return fail(p, f'{e} Reconnect on the Accounts page, then press Retry.')
    if getattr(e, 'wait', None):
        return hit_limit(p, st, e, now)
    n = int(p['attempts'] or 0)
    waits = RETRY_PATIENT if getattr(e, 'patient', False) else RETRY
    if e.retry and n < len(waits):
        back = {'uploading': 'scheduled', 'publishing': 'waiting'}.get(st, st)
        at = settings.to_local(now + waits[n], settings.load())[11:16]
        db.update_post(p['id'], state=back, attempts=n + 1, next_try=db.iso(now + waits[n]),
                       error=f'{e} PostKaro tries again at {at}.')
        db.log(p['id'], f'retry {n + 1}: {e}')
        return
    fail(p, str(e))


def health(now, force=False):
    """Check each connected account every 6 hours: is the login working, does it end soon?"""
    for a in db.accounts():
        checked = db.parse(a['checked'])
        if not force and checked and now - checked < HEALTH_EVERY:
            continue
        check_account(a, now)


def check_account(a, now=None):
    now = now or db.now()
    try:
        r = platform(a['platform']).check(a)
    except Exception as e:                                  # network down etc.: try again in 10 minutes
        if isinstance(e, PlatformError) and e.login:
            r = {'ok': False, 'problem': str(e)}
        else:
            r = None
    if r is None:
        db.run('UPDATE accounts SET checked=? WHERE platform=? AND account_id=?',
               (db.iso(now - HEALTH_EVERY + timedelta(minutes=10)), a['platform'], a['account_id']))
        return a
    extra = a['extra']
    status, prob = 'ok', None
    expires = r.get('expires') or a.get('expires')
    if not r.get('ok'):
        status, prob = 'broken', r.get('problem') or 'The login no longer works.'
        if a['status'] != 'broken':
            notify.send(f'❌ {settings.NAMES[a["platform"]]} ({a["name"]}): {prob} Reconnect on the Accounts page.',
                        urgent=True)
    elif expires:
        left = db.parse(expires) - now
        for d in WARN_DAYS:
            if left < timedelta(days=d):
                status = 'warn'
                prob = f'The login ends on {db.parse(expires).date().isoformat()}: reconnect before then.'
                if extra.get('warned') != d:
                    extra['warned'] = d
                    notify.send(f'⚠ {settings.NAMES[a["platform"]]} login ends in {max(0, left.days)} day(s). '
                                f'Reconnect on the Accounts page.')
    db.run('UPDATE accounts SET checked=?, status=?, problem=?, expires=?, extra=?, name=COALESCE(?, name) '
           'WHERE platform=? AND account_id=?',
           (db.iso(now), status, prob, expires, json.dumps(extra), r.get('name'), a['platform'], a['account_id']))
    return db.one('SELECT * FROM accounts WHERE platform=? AND account_id=?', (a['platform'], a['account_id']))


class Worker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name='postkaro-worker')
        self.wake = threading.Event()
        self.stopped = threading.Event()

    def run(self):
        while not self.stopped.is_set():
            try:
                tick()
            except Exception:
                traceback.print_exc()
            self.wake.wait(TICK)
            self.wake.clear()

    def poke(self):
        self.wake.set()

    def stop(self):
        self.stopped.set()
        self.wake.set()
