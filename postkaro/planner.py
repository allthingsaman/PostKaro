""""Plan for me": spread the clips over the coming days.

Each platform on its own: the best-scored clips first, `per_day` clips a day at the user's usual times
(settings "times"; a second clip on the same day goes 3 hours after the last usual time), starting with
the first free time at least 20 minutes from now. Times already taken in the queue are skipped.

"Spread over" (spread()): every clip of a video over a time the owner picks, one even gap apart, from
when Schedule is pressed or from a start time the owner picks.

Posting hours (0.19, settings "posting_hours"): the hours of the day PostKaro may post in, say 9:00 to 21:00.
With them on, the clock stops outside them: "Spread over 3 days" means three stretches of 12 hours (36 hours,
not 72), "One every 6 hours" counts only those hours, and a time that falls at night moves to the next start.
The start belongs to the posting hours and the end does not, so a clip due at exactly 21:00 goes at 9:00 the
next day. The hours are read on the local clock of the owner's time zone and may run past midnight (22:00 to
02:00). Only times PostKaro works out follow them; a time the owner types stays as it is.
"""
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import db, settings

LEAD = timedelta(minutes=20)       # time to upload before the first slot (Facebook needs 10 min ahead)
CLASH = timedelta(minutes=30)      # two posts on one platform closer than this count as the same slot
MIN_GAP = timedelta(minutes=1)     # "Spread over": never closer together than this
DAY = timedelta(hours=24)          # Instagram counts its 100 posts in any 24 hours

Hours = namedtuple('Hours', 'start length tz')    # posting hours: minute of the day they start, minutes long, zone


def clock(text):
    """'HH:MM' -> minutes since midnight. ValueError when it is not a time of day."""
    h, m = (int(x) for x in str(text).strip().split(':'))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f'not a time of day: {text!r}')
    return h * 60 + m


def hours(s):
    """The owner's posting hours (0.19) as Hours, or None when they are off (every hour counts)."""
    h = (s or {}).get('posting_hours') or {}
    if not h.get('on'):
        return None
    try:
        start, end = clock(h.get('from')), clock(h.get('to'))
    except (TypeError, ValueError):
        return None
    length = (end - start) % 1440
    return Hours(start, length, ZoneInfo(s.get('timezone') or 'UTC')) if length else None


def day_minutes(h):
    """How long "a day" is when spreading: one stretch of posting hours, or 24 hours without them."""
    return h.length if h else 1440


def _windows(local, h):
    """The stretches of posting hours (opens, closes) on the local clock (no zone), from the one that holds or
    follows `local` on."""
    day = datetime(local.year, local.month, local.day) - timedelta(days=1)
    while True:
        opens = day + timedelta(minutes=h.start)
        closes = opens + timedelta(minutes=h.length)
        if closes > local:
            yield opens, closes
        day += timedelta(days=1)


def _local(t, h):
    return t.astimezone(h.tz).replace(tzinfo=None)


def _utc(local, h):
    return local.replace(tzinfo=h.tz).astimezone(timezone.utc)


def advance(t, gap, h):
    """`t` (UTC) moved on by `gap` of posting time: a time outside the hours first moves to their next start, and
    the clock stops while they are closed. Without posting hours (h None) it is plain t + gap."""
    if h is None:
        return t + gap
    local, left = _local(t, h), gap
    for opens, closes in _windows(local, h):
        at = max(opens, local)
        if left < closes - at:
            return _utc(at + left, h)
        left -= closes - at


def between(a, b, h):
    """How much posting time lies from `a` to `b` (UTC; nothing when b is not after a)."""
    if h is None:
        return b - a
    total, la, lb = timedelta(0), _local(a, h), _local(b, h)
    if lb <= la:
        return total
    for opens, closes in _windows(la, h):
        if opens >= lb:
            return total
        total += min(closes, lb) - max(opens, la)


def series(keys, gap, now, start=None, h=None):
    """{key: UTC time or None}: the keys in their order, `gap` of posting time apart, the first at `start`, or
    without a start from now, the first with no time (it goes at once). At night (outside the posting hours) the
    first gets the next start instead, so nothing goes at once then."""
    base = start or now
    out = {k: advance(base, gap * i, h) for i, k in enumerate(keys)}
    if start is None and keys and out[keys[0]] == now:
        out[keys[0]] = None
    return out


def spread(clips, minutes, now, start=None, every=None, h=None):
    """clips: clip ids in posting order (clip number order) -> ({clip id: UTC time}, gap).
    The time is divided into one even gap, so the last clip goes out just before the time is up; or (0.17)
    `every` minutes is the gap itself: one clip, then the next that long after. Without `start`, the first clip
    has no time (it goes out when Schedule is pressed) and the rest count from now; with `start` (it must still
    be ahead), the first clip goes out at that time and the rest follow it. A clip's platforms share its time.
    h (0.19): the posting hours; minutes and every then count only posting time (see series())."""
    n = len(clips)
    if not n:
        raise ValueError('No clip has a platform switched on.')
    if every is not None:
        if not every or every <= 0:
            raise ValueError('Pick how long to wait between two clips.')
        gap = timedelta(minutes=every)
        if gap < MIN_GAP:
            raise ValueError('Pick a gap of at least 1 minute between two clips.')
    else:
        if not minutes or minutes <= 0:
            raise ValueError('Pick how long to spread the clips over.')
        gap = timedelta(minutes=minutes) / n
        if gap < MIN_GAP:
            raise ValueError(f'{n} clips need at least {n} minutes (one a minute at most). Pick a longer time.')
    if start is not None and start <= now:
        raise ValueError('That start time has passed. Pick a later time, or leave it empty to start when you press '
                         'Schedule.')
    return series(clips, gap, now, start, h), gap


def busiest_day(times):
    """The most of these times that fall inside any 24 hours (both ends counted)."""
    ts, best, j = sorted(times), 0, 0
    for i, t in enumerate(ts):
        while ts[j] < t - DAY:
            j += 1
        best = max(best, i - j + 1)
    return best


def day_times(platform, s):
    """A day's times for "Plan for me": the usual times as typed, then (more clips a day) one 3 hours after the
    last, up to 23:00 and (0.19) never outside the posting hours."""
    times = sorted(s['times'].get(platform) or ['18:00'])
    per_day = max(1, int(s.get('per_day') or 1))
    out = [tuple(map(int, t.split(':'))) for t in times[:per_day]]
    ph = hours(s)
    while len(out) < per_day:
        h, m = out[-1]
        if h + 3 > 23 or (ph and ((h + 3) * 60 + m - ph.start) % 1440 >= ph.length):
            break
        out.append((h + 3, m))
    return out


def slots(platform, s, now):
    tz = ZoneInfo(s.get('timezone') or 'UTC')
    day = now.astimezone(tz).date()
    while True:
        for h, m in day_times(platform, s):
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
            if t >= now + LEAD:
                yield t.astimezone(timezone.utc)
        day += timedelta(days=1)


def plan(posts, s=None, now=None, taken=None):
    """posts: [{'id', 'platform', 'score', 'no'}]  ->  {post id: UTC datetime}.
    taken: {platform: [UTC datetimes already in the queue]}."""
    s = s or settings.load()
    now = now or db.now()
    taken = taken or {}
    out = {}
    for plat in {p['platform'] for p in posts}:
        mine = sorted((p for p in posts if p['platform'] == plat), key=lambda p: (-(p.get('score') or 0), p['no']))
        busy = list(taken.get(plat, []))
        gen = slots(plat, s, now)
        for p in mine:
            t = next(gen)
            while any(abs(t - b) < CLASH for b in busy):
                t = next(gen)
            out[p['id']] = t
            busy.append(t)
    return out


def queue_taken(exclude_ids=()):
    """{platform: [UTC times]} of posts already scheduled or waiting."""
    taken = {}
    for r in db.rows(f"SELECT id, platform, when_utc FROM posts WHERE state IN ({','.join('?' * len(db.ACTIVE))})",
                     db.ACTIVE):
        if r['id'] not in exclude_ids and r['when_utc']:
            taken.setdefault(r['platform'], []).append(db.parse(r['when_utc']))
    return taken
