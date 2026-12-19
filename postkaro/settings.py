"""The user's posting defaults. Saved in the data folder as settings.json and changed on the Accounts page."""
import json
import os
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import paths

PLATFORMS = ('youtube', 'instagram', 'facebook')
NAMES = {'youtube': 'YouTube', 'instagram': 'Instagram', 'facebook': 'Facebook'}

DEFAULTS = {
    'timezone': 'Asia/Kolkata',
    'times': {'youtube': ['18:00'], 'instagram': ['19:00'], 'facebook': ['20:00']},
    'per_day': 1,                    # clips per day on each platform ("Plan for me")
    # 0.19: the hours of the day PostKaro may put posts in (planner.py). Spread over, One every, Retry and Resume
    # count only these hours ("3 days" = three of them); off: every hour counts. "to" before "from": past midnight
    'posting_hours': {'on': False, 'from': '09:00', 'to': '21:00'},
    'my_channels': [],               # no "not your video" warning for these channel names
    'youtube_made_for_kids': False,
    'youtube_notify_subscribers': True,
    'youtube_category': '24',        # Entertainment. 22 = People & Blogs, 27 = Education, 20 = Gaming
    # 0.20: a category for each YouTube channel: channel id (the account's account_id) -> category id; a channel
    # missing here, or set to '' ("Same as default" on the Accounts page), gets youtube_category
    'youtube_categories': {},
    'youtube_visibility': 'public',  # public / unlisted / private
    # 0.14: a "Full video" line on new posts when the full video is on YouTube (kit.full_video_line)
    'youtube_full_video_line': True,    # in the description: the link
    'instagram_full_video_line': True,  # in the caption: the channel and the title (links can't be tapped)
    'facebook_full_video_line': True,   # in the caption: the link
    'late': 'ask',                   # Instagram when the laptop was off at posting time: ask / post
    'late_grace_min': 15,            # minutes late that still count as on time
    'ig_light': True,                # 0.12.1: clips over 20 MB go to Instagram as a lighter copy (igcopy.py)
    # 0.12 catch up (catchup.py): post the missed posts one every gap_min minutes while this computer is on.
    # started: when it was switched on; last: per account, when it started the last one; posts: the posts it
    # sent since it was switched on (0.12.0 had current, one per account, and failed, a count)
    'catchup': {'on': False, 'gap_min': 60, 'started': None, 'last': {}, 'posts': [], 'current': {}, 'failed': 0},
}
_lock = threading.RLock()            # the page and the worker both save: one at a time


def load():
    try:
        saved = json.loads((paths.data_dir() / 'settings.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    s = json.loads(json.dumps(DEFAULTS))
    for k, v in saved.items():
        if k in s and isinstance(s[k], dict) and isinstance(v, dict):
            s[k].update(v)
        elif k in s:
            s[k] = v
    return s


def save(new):
    with _lock:
        s = load()
        for k, v in new.items():
            if k not in DEFAULTS:
                continue
            if isinstance(DEFAULTS[k], dict) and isinstance(v, dict):
                s[k].update(v)
            else:
                s[k] = v
        # written whole and then swapped in, so a reader never sees half a file (and falls back to the defaults)
        path = paths.data_dir() / 'settings.json'
        tmp = path.with_name('settings.json.tmp')
        tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)
        return s


def youtube_category(s, account_id=None):
    """The category a YouTube upload gets (0.20): its channel's own, else the default, else Entertainment."""
    own = (s.get('youtube_categories') or {}).get(account_id or '')
    return str(own or s.get('youtube_category') or '24')


def tz(s=None):
    return ZoneInfo((s or load()).get('timezone') or 'UTC')


def to_local(dt, s=None):
    """UTC datetime -> 'YYYY-MM-DDTHH:MM' in the user's time zone (what the page's time boxes use)."""
    return dt.astimezone(tz(s)).strftime('%Y-%m-%dT%H:%M')


def from_local(text, s=None):
    """'YYYY-MM-DDTHH:MM' in the user's time zone -> UTC datetime."""
    try:
        naive = datetime.strptime((text or '').strip()[:16], '%Y-%m-%dT%H:%M')
    except ValueError:
        raise ValueError(f'not a date and time: {text!r}')
    return naive.replace(tzinfo=tz(s)).astimezone(timezone.utc)
