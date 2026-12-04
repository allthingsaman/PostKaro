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
"""
from datetime import timedelta

from . import db, worker
from .platforms import get as platform
from .platforms.base import PlatformError

HOLDABLE = ('scheduled', 'processing', 'waiting', 'missed')
BUSY = ('uploading', 'publishing')
WAIT_BUSY = 120                              # seconds to wait for an upload in progress before giving up on it
KEEP_MARGIN = timedelta(minutes=2)           # "keep their times" needs every time at least this far ahead


def ids_for(batch=None, held=False):
    """The posts to hold (or, held=True, to resume): of one video, or every one. Soonest first."""
    states = ('held',) if held else (*HOLDABLE, *BUSY)
    sql = (f"SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.state IN ({','.join('?' * len(states))})"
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


def new_times(posts, mode, start=None, now=None):
    """{post id: UTC datetime or None (go now)} for a resume. keep: the times they have (refused when one has
    passed); move: the first goes at `start` (None: now), the rest keep their gaps."""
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
        t = (start or now) + (w - first if w and first else timedelta(0))
        out[pid] = None if not start and t <= now + timedelta(minutes=1) else t
    return out


def resume(ids, mode, start=None, now=None):
    """Send held posts on (mode keep / move, see new_times) or back to drafts (mode drafts).
    -> {'resumed', 'failed': [...]}. Raises ValueError for a choice that can't be done (nothing changes then)."""
    now = now or db.now()
    posts = [p for p in (db.post_full(i) for i in ids) if p and p['state'] == 'held']
    if not posts:
        return {'resumed': 0, 'failed': []}
    times = new_times(posts, mode, start, now) if mode != 'drafts' else {}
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

