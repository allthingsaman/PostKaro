"""What every platform plug-in does. Adding a platform later = one new file with these methods.

The worker (worker.py) calls them; they never touch the database themselves except through the
`post` dict they get and the dict they return.
"""
from datetime import timedelta


class PlatformError(Exception):
    """retry=True: try again later (network, platform busy). login=True: the login is broken, the user must
    reconnect. Otherwise the post fails with this message (written for the user, in plain words).
    patient=True: a fault on the platform's side that can last a while: retry more times, further apart.
    wait=timedelta (0.18): a limit on the whole account (YouTube's daily uploads, Meta's guard against posting too
    often): the post doesn't fail, it and the account's other posts wait this long, then try again."""

    def __init__(self, message, retry=False, login=False, patient=False, wait=None):
        super().__init__(message)
        self.retry, self.login, self.patient, self.wait = retry, login, patient, wait


def network_reason(e):
    """Why a call to a platform never got an answer, in plain words (requests' exceptions are named, not
    imported, so a stand-in requests module works too). Anything else: the first line of its message."""
    names = {c.__name__ for c in type(e).__mro__}
    if names & {'Timeout', 'ReadTimeout', 'ConnectTimeout', 'TimeoutError'}:
        return 'no answer in time; the internet or the platform is slow'
    if 'SSLError' in names:
        return 'the secure connection failed'
    if 'ConnectionError' in names:
        return 'no connection; check the internet'
    return str(e).split('\n')[0][:120]


class Platform:
    name = ''
    remote_schedule = True             # True: the platform makes the post live at its time by itself
    upload_ahead = None                # how long before the time the upload may start (None: any time)
    max_ahead = None                   # remote_schedule only: the farthest ahead the platform accepts
    min_ahead = timedelta(0)           # a time closer than this is posted at once
    curves = False                     # True: it says who is still watching at each point of a video (curve())

    def check(self, account):
        """Is the login working? -> {'ok': bool, 'name': str, 'expires': iso or None, 'problem': str or None}"""
        raise NotImplementedError

    def upload(self, post, account, progress):
        """Send the video. progress(fraction) may be called. -> dict saved as post['remote']
        (must hold 'id'). The post's time is post['when'] (UTC datetime, or None for "now")."""
        raise NotImplementedError

    def poll(self, post, account):
        """-> ('processing', None) | ('ready', None) | ('live', url) | ('failed', reason)"""
        raise NotImplementedError

    def publish(self, post, account):
        """Only for platforms without remote scheduling (Instagram): make it live now. -> dict merged into
        post['remote'] (may hold 'url')."""
        raise NotImplementedError

    def update(self, post, account):
        """Change the text or time of an uploaded post on the platform. -> True if done, False if it can't
        be changed (the worker then removes it and uploads again)."""
        return False

    def cancel(self, post, account):
        """Remove an uploaded post that isn't live yet (or the waiting upload)."""
        return None

    def hold(self, post, account):
        """0.15: stop an uploaded post from going live at its time. -> True: it stays uploaded (a resume only sets its
        time again); False: it was removed (a resume uploads it again). Instagram (no remote schedule): nothing to do,
        PostKaro publishes it itself and skips a held post. A platform that schedules by itself: removed."""
        if not self.remote_schedule:
            return True
        self.cancel(post, account)
        return False

    def stats(self, post, account):
        """The live post's numbers (0.10): a dict with any of views, engaged_views, reach, likes, comments, shares,
        saves, avg_view_pct, avg_view_s, skip_rate, subscribers, plus 'window_days' (how many days they cover) and
        'missing': [{'what', 'fix': 'enable' | 'reconnect' | 'later', 'link'?}] for numbers it couldn't read."""
        raise PlatformError(f'{self.name} gives no numbers in PostKaro yet.')

    def curve(self, post, account):
        """0.21, only where `curves` is True (YouTube): who is still watching at each point of the live video, from the
        upload until now. -> {'points': 100, 'plays': how many plays it is based on, 'at': [0.01 ... 1.0], 'watching':
        [...], ...}, or {'points': 0, 'note': why} when there is nothing to show yet: that is an answer, not an error."""
        raise PlatformError(f'{self.name} gives no curve of who is still watching.')

    def apply_cover(self, post, account):
        """Set the clip's custom thumbnail on the uploaded video, if this platform can and it isn't set yet.
        -> None (nothing to do) or a dict merged into post['remote']: {'cover_v': version, 'note': text or None}.
        Never stops a post: the worker turns problems into a note."""
        return None
