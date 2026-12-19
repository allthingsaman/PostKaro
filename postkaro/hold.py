"""Hold (0.15): stop scheduled posts from going out, and send them on later.

A held post goes nowhere until it is resumed, also while this computer is off:
  Instagram   nothing to undo: PostKaro publishes Instagram itself and skips a held post. Its upload is kept;
              one older than 23 hours is uploaded again after the resume (Instagram keeps an upload 24 hours).
  YouTube     the uploaded video stays on YouTube, private, without its publish time, read back to be sure.
              If YouTube keeps the time anyway, the video is deleted and uploaded again after the resume.
  Facebook    a scheduled reel can't be unscheduled: it is removed from Facebook and uploaded again after the
              resume.
A post being uploaded or published right now is waited for (the worker holds its lock), then held.

Resume: keep the times (when none has passed), or move them so the first goes at a chosen time and the rest
keep their gaps, or send them back to drafts (then Spread or Plan for me on the Post page).
With posting hours on (0.19, planner.py), the gaps that are kept are posting time, so a moved series stays inside
the hours; Retry's "One every" counts posting time too.
"""
from datetime import timedelta

from . import db, planner, worker
from .platforms import get as platform
from .platforms.base import PlatformError

HOLDABLE = ('scheduled', 'processing', 'waiting', 'missed')
BUSY = ('uploading', 'publishing')
WAIT_BUSY = 120                              # seconds to wait for an upload in progress before giving up on it
KEEP_MARGIN = timedelta(minutes=2)           # "keep their times" needs every time at least this far ahead


def ids_for(batch=None, held=False, state=None):
    """The posts to hold (or, held=True, to resume; state='failed', 0.18: to retry): of one video, or every one.
    Soonest first."""
    states = (state,) if state else ('held',) if held else (*HOLDABLE, *BUSY)
    sql = (f"SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.removed=0 AND p.state IN ({','.join('?' * len(states))})"
           + (' AND c.batch_id=?' if batch else '') + " ORDER BY COALESCE(p.when_utc, '0'), p.id")
    return [r['id'] for r in db.rows(sql, (*states, *([int(batch)] if batch else [])))]


def _short(p):
    return {'id': p['id'], 'clip': p['clip']['no'], 'platform': p['platform']}


def hold(ids):
    """Hold the posts. -> {'held', 'removed' (of those: taken off YouTube / Facebook, uploaded again on resume),
    'failed': [{id, clip, platform, why}] (these still go out)}."""
    held, removed, failed = 0, 0, []
    for pid in ids:
        lk = worker.lock(pid)
        if not lk.acquire(timeout=WAIT_BUSY):
            p = db.post_full(pid)
            failed.append({**_short(p), 'why': 'It was still being uploaded after 2 minutes. Press Hold again.'})
            continue
        try:
            p = db.post_full(pid)
            if not p or p['state'] not in HOLDABLE:
                if p and p['state'] in BUSY:                   # the lock was free a moment before the worker took it
                    failed.append({**_short(p), 'why': 'It was being sent right now. Press Hold again.'})
                continue
            rid, remote, prepared = p['remote_id'], p['remote'] or {}, p['prepared_at']
            if rid and p['state'] in ('processing', 'waiting'):   # uploaded: the platform must not post it
                p['when'] = db.parse(p['when_utc'])
                if not platform(p['platform']).hold(p, db.post_account(p)):
                    rid, remote, prepared = None, {}, None
                    removed += 1
            db.update_post(pid, state='held', remote_id=rid, prepared_at=prepared, next_try=None, error=None,
                           remote={**remote, 'held_from': p['state']} if rid else {})
            db.log(pid, 'held' + ('' if rid or p['state'] in ('scheduled', 'missed') else ': removed from the platform'))
            held += 1
        except PlatformError as e:
            failed.append({**_short(p), 'why': str(e)})
        except Exception as e:                                  # a bug must not stop the other posts
            db.log(pid, f'hold error: {e!r}')
            failed.append({**_short(p), 'why': f'Unexpected problem: {e}'})
        finally:
            lk.release()
    return {'held': held, 'removed': removed, 'failed': failed}


def new_times(posts, mode, start=None, now=None, h=None):
    """{post id: UTC datetime or None (go now)} for a resume. keep: the times they have (refused when one has
    passed); move: the first goes at `start` (None: now), the rest keep their gaps (0.19: in posting time, h)."""
    now = now or db.now()
    whens = {p['id']: db.parse(p['when_utc']) for p in posts}
    if mode == 'keep':
        late = [p for p in posts if whens[p['id']] and whens[p['id']] < now + KEEP_MARGIN]
        if late:
            raise ValueError(f"{len(late)} of their times {'has' if len(late) == 1 else 'have'} passed. "
                             'Move them to a new start instead.')
        return whens
    if mode != 'move':
        raise ValueError('Unknown way to resume.')
    if start and start < now - timedelta(minutes=1):
        raise ValueError('Pick a start time that has not passed (or leave it empty for now).')
    first = min((w for w in whens.values() if w), default=None)
    out = {}
    for pid, w in whens.items():
        t = planner.advance(start or now, planner.between(first, w, h) if w and first else timedelta(0), h)
        out[pid] = None if not start and t <= now + timedelta(minutes=1) else t
    return out


def resume(ids, mode, start=None, now=None, h=None):
    """Send held posts on (mode keep / move, see new_times) or back to drafts (mode drafts).
    -> {'resumed', 'failed': [...]}. Raises ValueError for a choice that can't be done (nothing changes then)."""
    now = now or db.now()
    posts = [p for p in (db.post_full(i) for i in ids) if p and p['state'] == 'held']
    if not posts:
        return {'resumed': 0, 'failed': []}
    times = new_times(posts, mode, start, now, h) if mode != 'drafts' else {}
    done, failed = 0, []
    for p in posts:
        lk = worker.lock(p['id'])
        lk.acquire()
        try:
            p = db.post_full(p['id'])
            if p['state'] != 'held':
                continue
            remote = dict(p['remote'] or {})
            was = remote.pop('held_from', None)
            plat, acc = platform(p['platform']), db.post_account(p)
            if mode == 'drafts':
                if p['remote_id']:
                    plat.cancel(p, acc)                        # a private YouTube video waiting for its time
                db.update_post(p['id'], state='draft', remote_id=None, remote={}, prepared_at=None, error=None,
                               attempts=0, next_try=None)
                db.log(p['id'], 'resumed: back to drafts')
                done += 1
                continue
            when = times[p['id']]
            f = {'when_utc': db.iso(when) if when else None, 'attempts': 0, 'next_try': None, 'error': None}
            if p['remote_id']:                                 # still uploaded: YouTube (private) or Instagram
                p['when'] = when
                if plat.remote_schedule and not plat.update(p, acc):   # YouTube: its publish time again
                    f.update(state='scheduled', remote_id=None, remote={}, prepared_at=None)
                else:
                    f.update(state=was if was in ('processing', 'waiting') else 'waiting', remote=remote)
            else:
                f['state'] = 'scheduled'
            db.update_post(p['id'], **f)
            db.log(p['id'], f"resumed: {f['when_utc'] or 'now'}")
            done += 1
        except PlatformError as e:
            failed.append({**_short(p), 'why': str(e)})
        finally:
            lk.release()
    return {'resumed': done, 'failed': failed}


def every_times(posts, every, start=None, now=None, h=None):
    """0.18 Retry's "One every": the posts in their order, `every` minutes apart, the first at `start` (None: now).
    0.19: minutes of posting time (h), so at night the first waits for the next start."""
    now = now or db.now()
    if not every or every < 1:
        raise ValueError('Pick a gap of at least 1 minute.')
    if start and start < now - timedelta(minutes=1):
        raise ValueError('Pick a start time that has not passed (or leave it empty for now).')
    return planner.series([p['id'] for p in posts], timedelta(minutes=every), now, start, h)


def retry(ids, mode, start=None, now=None, every=None, h=None):
    """0.18: send failed posts again, all at once: keep their times (when none has passed), one every `every` minutes
    (in their order, the first at `start`, None: now; failed posts can be weeks apart, so their old gaps mean
    nothing), or back to drafts. Each is uploaded again from the start. A post whose clip file is gone is left
    failed (it would only fail again). -> {'retried', 'failed'}. Raises ValueError for a choice that can't be done
    (nothing changes then)."""
    from pathlib import Path
    now = now or db.now()
    posts = [p for p in (db.post_full(i) for i in ids) if p and p['state'] == 'failed']
    if not posts:
        return {'retried': 0, 'failed': []}
    if mode != 'drafts':
        gone = [p for p in posts if not Path(p['clip']['file'] or '').is_file()]
        failed = [{**_short(p), 'why': "Its video file is gone (deleted or moved)."} for p in gone]
        posts = [p for p in posts if p not in gone]
        if not posts:
            return {'retried': 0, 'failed': failed}
        if mode == 'every':
            times = every_times(posts, every, start, now, h)
        elif mode == 'keep':
            times = new_times(posts, mode, start, now, h)
        else:
            raise ValueError('Unknown way to retry.')
    else:
        failed, times = [], {}
    done = 0
    for p in posts:
        lk = worker.lock(p['id'])
        with lk:
            p = db.post_full(p['id'])
            if p['state'] != 'failed':
                continue
            f = {'remote_id': None, 'remote': {}, 'prepared_at': None, 'error': None, 'attempts': 0, 'next_try': None}
            if mode == 'drafts':
                db.update_post(p['id'], state='draft', **f)
                db.log(p['id'], 'retry: back to drafts')
            else:
                when = times[p['id']]
                db.update_post(p['id'], state='scheduled', when_utc=db.iso(when) if when else None, **f)
                db.log(p['id'], f"retry: scheduled for {db.iso(when) if when else 'now'}")
            done += 1
    return {'retried': done, 'failed': failed}

