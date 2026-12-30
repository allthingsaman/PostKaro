"""YouTube Shorts through the YouTube Data API v3, using the user's own Google app ("Desktop app" client).

A vertical video up to 3 minutes becomes a Short by itself (YouTube decides; there is no Shorts switch).
Scheduling happens on YouTube's side: the video is uploaded as private with `publishAt`, and YouTube makes
it public at that time, even when this laptop is off.

Login: Google's page in the browser, back to http://127.0.0.1:<port>/ (PKCE, offline access). The login
(with the refresh key) is kept in the vault as `youtube:<channel id>`.
"""
import json
import os
import time
from datetime import timedelta

from .. import db, settings, vault
from .base import Platform, PlatformError, network_reason

SCOPES = ['https://www.googleapis.com/auth/youtube',
          'https://www.googleapis.com/auth/yt-analytics.readonly']   # 0.10: read-only numbers (watched %, shares)
os.environ.setdefault('OAUTHLIB_RELAX_TOKEN_SCOPE', '1')   # Google may list the granted scope differently
TOKEN_URI = 'https://oauth2.googleapis.com/token'
CHUNK = 8 * 1024 * 1024
READ_BACK_TRIES, READ_BACK_GAP = 4, 2.0     # Hold: read a video's status back up to 4 times, 2 s apart


def _client_config():
    app = vault.get('app:google')
    if not app:
        raise PlatformError('Save your Google app first (Accounts page, YouTube).')
    return {'installed': {'client_id': app['client_id'], 'client_secret': app['client_secret'],
                          'auth_uri': 'https://accounts.google.com/o/oauth2/auth', 'token_uri': TOKEN_URI,
                          'redirect_uris': ['http://127.0.0.1', 'http://localhost']}}


# ---------- login ----------

def login_start(redirect_uri):
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_config(_client_config(), SCOPES, redirect_uri=redirect_uri,
                                   autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type='offline', prompt='consent select_account')
    return url, {'state': state, 'verifier': flow.code_verifier}


def login_finish(query, data, redirect_uri):
    from google_auth_oauthlib.flow import Flow
    flow = Flow.from_client_config(_client_config(), SCOPES, redirect_uri=redirect_uri, state=data['state'],
                                   code_verifier=data['verifier'], autogenerate_code_verifier=False)
    try:
        flow.fetch_token(code=query['code'])
    except Exception as e:
        raise PlatformError(f'Google did not accept the login ({e}). Press Connect again.')
    creds = flow.credentials
    granted = set(creds.granted_scopes or creds.scopes or [])
    if granted and SCOPES[0] not in granted:
        raise PlatformError('YouTube access was not allowed. Press Connect again and tick the YouTube box on '
                            'Google\'s page.')
    if not creds.refresh_token:
        raise PlatformError('Google gave no lasting login. Press Connect again.')
    yt = _build(creds)
    try:
        r = yt.channels().list(part='snippet', mine=True).execute()
    except Exception as e:
        raise _err(e)
    if not r.get('items'):
        raise PlatformError('This Google account has no YouTube channel. Press Connect again and pick the account '
                            'that owns your channel.')
    ch = r['items'][0]
    cid, name = ch['id'], ch['snippet']['title']
    vault.put(f'youtube:{cid}', json.loads(creds.to_json()))
    db.save_account('youtube', cid, name, extra={'username': (ch['snippet'].get('customUrl') or '').lstrip('@')})
    return [{'platform': 'youtube', 'name': name}]


def disconnect(account):
    info = vault.get(f"youtube:{account['account_id']}")
    if info and info.get('refresh_token'):
        try:
            import requests
            requests.post('https://oauth2.googleapis.com/revoke', params={'token': info['refresh_token']},
                          headers={'content-type': 'application/x-www-form-urlencoded'}, timeout=20)
        except Exception:
            pass                                    # forget it locally anyway
    vault.delete(f"youtube:{account['account_id']}")


# ---------- helpers ----------

def _creds(account):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    info = vault.get(f"youtube:{account['account_id']}")
    if not info:
        raise PlatformError('The YouTube login is missing on this laptop.', login=True)
    # the permissions this login was given (an older login lacks the read-only numbers one: asking for it on a
    # refresh would break the login, so it is only asked for at the next Connect / Reconnect)
    creds = Credentials.from_authorized_user_info(info, info.get('scopes') or SCOPES[:1])
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            raise PlatformError(f'The YouTube login no longer works ({_short(e)}).', login=True)
        except Exception as e:
            raise PlatformError(f'Could not reach Google ({network_reason(e)}).', retry=True)
        vault.put(f"youtube:{account['account_id']}", json.loads(creds.to_json()))
    return creds


def _build(creds):
    from googleapiclient.discovery import build
    return build('youtube', 'v3', credentials=creds, cache_discovery=False)


def _short(e):
    return str(e).split('\n')[0][:200]


# the channel's daily upload limit (YouTube: "per 24-hour period", no number given; it covers API uploads). One try
# every 3 hours: a refused upload still costs 1 of the project's 100 uploads a day
UPLOAD_LIMIT_WAIT = timedelta(hours=3)
LIMIT_MSG = ("Your channel reached YouTube's daily upload limit. Channels with advanced features get a higher limit "
             "(YouTube Studio, Settings, Channel, Feature eligibility).")
QUOTA_MSG = ("This Google project used up today's YouTube allowance (100 uploads a day for all your channels "
             "together). It starts again at midnight US Pacific time.")


def _to_pacific_midnight(now=None):
    """How long until 00:05 US Pacific time, when a Google project's daily allowance starts again."""
    from zoneinfo import ZoneInfo
    pt = (now or db.now()).astimezone(ZoneInfo('America/Los_Angeles'))
    return (pt + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0) - pt


def _pacific_day(t):
    """The day YouTube Analytics files this moment under: its days are US Pacific ones."""
    from zoneinfo import ZoneInfo
    return t.astimezone(ZoneInfo('America/Los_Angeles')).date().isoformat()


REASONS = {
    'insufficientPermissions': ('The login lacks YouTube permission.', None),
    'youtubeSignupRequired': ('This Google account has no YouTube channel.', None),
    'invalidPublishAt': ('YouTube refused the posting time.', False),
    'invalidTitle': ('YouTube refused the title (empty, too long or with < >).', False),
    'invalidDescription': ('YouTube refused the description (too long or with < >).', False),
    'invalidTags': ('YouTube refused the tags.', False),
    'forbidden': ('YouTube refused this request.', False),
}


def _err(e):
    """A googleapiclient / network error -> PlatformError with a plain message."""
    from googleapiclient.errors import HttpError
    if isinstance(e, PlatformError):
        return e
    if isinstance(e, HttpError):
        status = int(getattr(e.resp, 'status', 0) or 0)
        reason = ''
        try:
            reason = json.loads(e.content)['error']['errors'][0]['reason']
        except Exception:
            pass
        if reason == 'uploadLimitExceeded':                # 0.18: wait for it, don't fail
            return PlatformError(LIMIT_MSG, wait=UPLOAD_LIMIT_WAIT)
        if reason == 'quotaExceeded':
            return PlatformError(QUOTA_MSG, wait=_to_pacific_midnight())
        if reason in REASONS:
            msg, retry = REASONS[reason]
            return PlatformError(msg, retry=bool(retry), login=retry is None)
        if status == 401:
            return PlatformError('The YouTube login no longer works.', login=True)
        if status >= 500 or status == 429:
            return PlatformError(f'YouTube is busy ({status}).', retry=True)
        return PlatformError(f'YouTube said: {reason or status} {_short(e)}')
    return PlatformError(f'Could not reach YouTube ({network_reason(e)}).', retry=True)


ANALYTICS = ('views,engagedViews,averageViewDuration,averageViewPercentage,shares,likes,comments,subscribersGained')
KEYS = {'views': 'views', 'engagedViews': 'engaged_views', 'averageViewDuration': 'avg_view_s',
        'averageViewPercentage': 'avg_view_pct', 'shares': 'shares', 'likes': 'likes', 'comments': 'comments',
        'subscribersGained': 'subscribers'}

# 0.21: the retention report, YouTube's 100 points over the video. Checked with real requests on 30 Dec 2026: the five
# go in one request, but not together with views (400); each point is the END of its hundredth (0.01 = the first 1%);
# the plays it is based on are the sum of startedWatching (engaged plays, within 1% of engagedViews); a video with
# fewer than about 1,000 engaged plays gets an empty list (measured on Shorts; YouTube names no number)
CURVE = ('audienceWatchRatio,relativeRetentionPerformance,startedWatching,stoppedWatching,totalSegmentImpressions')
CURVE_KEYS = {'elapsedVideoTimeRatio': 'at', 'audienceWatchRatio': 'watching', 'relativeRetentionPerformance': 'relative',
              'startedWatching': 'started', 'stoppedWatching': 'stopped', 'totalSegmentImpressions': 'seen'}
FEW = 'not enough viewers yet'


def analytics_problem(e):
    """Why the YouTube Analytics numbers can't be read, as {'what', 'fix', 'link'?}."""
    import re
    text = str(getattr(e, 'content', b'') or e)
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'replace')
    if 'has not been used in project' in text or 'it is disabled' in text or 'SERVICE_DISABLED' in text:
        m = re.search(r'https://console\.developers\.google\.com/apis/api/youtubeanalytics\.googleapis\.com/overview\?project=\d+', text)
        return {'what': 'watched %, shares', 'fix': 'enable',
                'link': m.group(0) if m else 'https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com'}
    if 'insufficient' in text.lower() or 'scope' in text.lower() or 'Forbidden' in text:
        return {'what': 'watched %, shares', 'fix': 'reconnect'}
    return {'what': 'watched %, shares', 'fix': 'later', 'why': _short(e)}


# ---------- the plug-in ----------


def _facts(post):
    try:
        import json
        return json.loads((post.get('clip') or {}).get('facts') or '{}') or {}
    except (TypeError, ValueError):
        return {}


def _long(post):
    """0.11: a long video (EditKaro), or anything over YouTube's 3 minutes for a Short: a normal video's link."""
    c = post.get('clip') or {}
    return c.get('kind') == 'long' or (c.get('duration') or 0) > 180

class YouTube(Platform):
    name = 'youtube'
    remote_schedule = True
    upload_ahead = None
    max_ahead = None
    min_ahead = timedelta(minutes=2)

    def check(self, account):
        try:
            yt = _build(_creds(account))
            r = yt.channels().list(part='snippet', mine=True).execute()
        except PlatformError as e:
            if e.login:
                return {'ok': False, 'problem': str(e)}
            raise
        except Exception as e:
            err = _err(e)
            if err.login:
                return {'ok': False, 'problem': str(err)}
            raise err
        if not r.get('items'):
            return {'ok': False, 'problem': 'The channel is gone from this Google account.'}
        return {'ok': True, 'name': r['items'][0]['snippet']['title'], 'expires': None}

    def upload(self, post, account, progress):
        from googleapiclient.http import MediaFileUpload
        s = settings.load()
        when = post.get('when')
        vis = s.get('youtube_visibility') or 'public'
        status = {'selfDeclaredMadeForKids': bool(s.get('youtube_made_for_kids')), 'containsSyntheticMedia': False}
        if when and vis == 'public':
            status.update(privacyStatus='private', publishAt=db.iso(when))
        else:
            status['privacyStatus'] = vis
        body = {'snippet': {'title': post['title'], 'description': post['body'] or '',
                            'categoryId': settings.youtube_category(s, (account or {}).get('account_id'))},
                'status': status}
        tags = _facts(post).get('youtube_tags')
        if tags:                                        # 0.11: a long video's tags (EditKaro)
            body['snippet']['tags'] = tags
        yt = _build(_creds(account))
        req = yt.videos().insert(part='snippet,status', body=body,
                                 notifySubscribers=bool(s.get('youtube_notify_subscribers', True)),
                                 media_body=MediaFileUpload(post['clip']['file'], mimetype='video/mp4',
                                                            chunksize=CHUNK, resumable=True))
        resp, tries = None, 0
        while resp is None:
            try:
                st, resp = req.next_chunk(num_retries=3)
                if st:
                    progress(st.progress())
            except Exception as e:
                err = _err(e)
                tries += 1
                if not err.retry or tries > 5:
                    raise err
                time.sleep(min(30, 2 ** tries))
        progress(1.0)
        return {'id': resp['id'], 'visibility': vis, 'scheduled': bool(when and vis == 'public')}

    def poll(self, post, account):
        vid = post['remote_id']
        try:
            r = _build(_creds(account)).videos().list(part='status,processingDetails', id=vid).execute()
        except Exception as e:
            raise _err(e)
        if not r.get('items'):
            return 'failed', 'The video is no longer on YouTube (deleted?).'
        item = r['items'][0]
        st = item.get('status', {})
        up = st.get('uploadStatus')
        if up == 'failed':
            return 'failed', f"YouTube could not process the video ({st.get('failureReason', 'unknown reason')})."
        if up == 'rejected':
            return 'failed', f"YouTube rejected the video ({st.get('rejectionReason', 'unknown reason')})."
        if up == 'deleted':
            return 'failed', 'The video was deleted on YouTube.'
        proc = (item.get('processingDetails') or {}).get('processingStatus')
        if proc in ('failed', 'terminated'):
            return 'failed', 'YouTube could not process the video.'
        if up != 'processed':
            return 'processing', None
        expected = post['remote'].get('visibility', 'public')
        if st.get('privacyStatus') == expected and not (expected == 'public' and st.get('publishAt')):
            return 'live', (f'https://www.youtube.com/watch?v={vid}' if _long(post) else
                            f'https://www.youtube.com/shorts/{vid}')
        return 'ready', None

    def update(self, post, account):
        """New title, description or time for an uploaded, not yet public video."""
        vid = post['remote_id']
        yt = _build(_creds(account))
        try:
            item = yt.videos().list(part='snippet,status', id=vid).execute()['items'][0]
        except (IndexError, KeyError):
            return False
        except Exception as e:
            raise _err(e)
        sn, st = item['snippet'], item['status']
        snippet = {'title': post['title'], 'description': post['body'] or '', 'categoryId': sn.get('categoryId', '24')}
        for k in ('tags', 'defaultLanguage', 'defaultAudioLanguage'):
            if sn.get(k):
                snippet[k] = sn[k]
        status = {k: st[k] for k in ('embeddable', 'license', 'publicStatsViewable') if k in st}
        vis = post['remote'].get('visibility', 'public')
        when = post.get('when')
        if vis == 'public' and when and when > db.now() + timedelta(minutes=2):
            status.update(privacyStatus='private', publishAt=db.iso(when))
        else:
            status['privacyStatus'] = vis               # no future time: publish now
        try:
            yt.videos().update(part='snippet,status', body={'id': vid, 'snippet': snippet, 'status': status}).execute()
        except Exception as e:
            raise _err(e)
        return True

    def cancel(self, post, account):
        if not post.get('remote_id'):
            return
        from googleapiclient.errors import HttpError
        try:
            _build(_creds(account)).videos().delete(id=post['remote_id']).execute()
        except HttpError as e:
            if int(getattr(e.resp, 'status', 0) or 0) != 404:
                raise _err(e)
        except Exception as e:
            raise _err(e)

    def hold(self, post, account):
        """0.15: the uploaded video stays private, without its publish time, and is read back to be sure. YouTube's
        docs don't say that leaving publishAt out of an update clears it, so if it is still there (or YouTube refuses
        the change) the video is deleted instead: -> False, a resume uploads it again. -> True: kept, private."""
        vid = post['remote_id']
        yt = _build(_creds(account))

        def status():
            try:
                items = yt.videos().list(part='status', id=vid).execute().get('items') or []
            except Exception as e:
                raise _err(e)
            return items[0]['status'] if items else None

        def note(text):                                 # 0.18: why, in the post's history
            if post.get('id'):
                db.log(post['id'], text)

        st = status()
        if st is None:
            note('hold: YouTube no longer has the video; a resume uploads it again')
            return False
        if st.get('privacyStatus') != 'private':
            raise PlatformError('It is already public on YouTube, so it can no longer be held.')
        if not st.get('publishAt'):
            note('hold: kept on YouTube, private (it had no publish time)')
            return True                                 # private with no time: it goes nowhere by itself
        body = {k: st[k] for k in ('embeddable', 'license', 'publicStatsViewable') if k in st}  # else reset
        body['privacyStatus'] = 'private'
        try:
            yt.videos().update(part='status', body={'id': vid, 'status': body}).execute()
        except Exception as e:
            err = _err(e)
            if err.retry or err.login or err.wait:
                raise err
            note(f'hold: YouTube refused to take the publish time off ({err}); deleted, a resume uploads it again')
            self.cancel(post, account)
            return False
        for _ in range(READ_BACK_TRIES):                # 0.18: right after a change YouTube can still show the old time
            st = status()
            if not st or (st.get('privacyStatus') == 'private' and not st.get('publishAt')):
                break
            time.sleep(READ_BACK_GAP)
        if st is None:
            note('hold: the video was gone from YouTube after the change; a resume uploads it again')
            return False
        if st.get('publishAt') or st.get('privacyStatus') != 'private':
            note(f"hold: YouTube still showed the publish time ({st.get('publishAt')}, "
                        f"{st.get('privacyStatus')}) after the change; deleted, a resume uploads it again")
            self.cancel(post, account)                  # YouTube kept the time: delete it, upload again later
            return False
        note('hold: kept on YouTube, private, its publish time taken off')
        return True

    def publish(self, post, account):
        raise PlatformError('YouTube publishes by itself.')

    def stats(self, post, account):
        """Views, likes, comments (always); engaged views, watched %, shares over the first 7 days (YouTube Analytics,
        when its API is on in your Google project and the login has its read-only permission).
        0.21.1: the 7 days start when YouTube says the video went public ('from'), not when PostKaro saw it live (the
        laptop can be off for hours), and on YouTube's own days: a UTC date lost the first hours of many posts."""
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
        creds = _creds(account)
        vid = post['remote_id']
        try:
            r = _build(creds).videos().list(part='snippet,statistics', id=vid).execute()
        except Exception as e:
            raise _err(e)
        if not r.get('items'):
            raise PlatformError('YouTube no longer has this video (deleted or private?).')
        st = r['items'][0].get('statistics') or {}
        out = {'views': int(st.get('viewCount', 0)), 'likes': int(st.get('likeCount', 0)),
               'comments': int(st.get('commentCount', 0)), 'missing': []}
        live = db.parse((r['items'][0].get('snippet') or {}).get('publishedAt') or post['posted_at'])
        end = min(db.now(), live + timedelta(days=7))
        try:
            a = build('youtubeAnalytics', 'v2', credentials=creds, cache_discovery=False)
            q = a.reports().query(ids='channel==MINE', startDate=_pacific_day(live),
                                  endDate=_pacific_day(end), metrics=ANALYTICS, filters=f'video=={vid}').execute()
            names = [h['name'] for h in q.get('columnHeaders', [])]
            row = (q.get('rows') or [[0] * len(names)])[0]
            out['week'] = {KEYS[n]: v for n, v in zip(names, row) if n in KEYS}
            out['week'].update(days=round((end - live).total_seconds() / 86400, 1), **{'from': db.iso(live)})
        except HttpError as e:
            out['missing'].append(analytics_problem(e))
        except Exception as e:
            out['missing'].append({'what': 'watched %, shares', 'fix': 'later', 'why': _short(e)})
        return out

    curves = True

    def curve(self, post, account):
        """0.21: who is still watching at each of 100 points, from the upload until now (one YouTube Analytics request).
        'watching': the share still watching (over 1 where people go back); 'relative': 0 to 1 against all YouTube
        videos of about this length (0.5 = the middle); 'started', 'stopped', 'seen': plays that began, ended or
        passed there. Too few viewers: 'points' 0 and a note."""
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
        creds = _creds(account)
        # from its planned time when PostKaro saw it live later (the laptop was off), and a day earlier, because
        # YouTube's days are US Pacific ones. Too early is always safe: nobody watched before the upload
        start = min(filter(None, (db.parse(post['posted_at']), db.parse(post.get('when_utc'))))) - timedelta(days=1)
        try:
            a = build('youtubeAnalytics', 'v2', credentials=creds, cache_discovery=False)
            q = a.reports().query(ids='channel==MINE', startDate=start.date().isoformat(),
                                  endDate=db.now().date().isoformat(), dimensions='elapsedVideoTimeRatio', metrics=CURVE,
                                  filters=f"video=={post['remote_id']}").execute(num_retries=2)   # it answers 500 at times
        except HttpError as e:
            fix = analytics_problem(e)['fix']
            if fix == 'enable':
                raise PlatformError('The YouTube Analytics API is off in your Google project (Posted has the link).')
            if fix == 'reconnect':
                raise PlatformError('The YouTube login may not read its numbers: press Reconnect in Accounts.')
            raise _err(e)
        except Exception as e:
            raise _err(e)
        names = [CURVE_KEYS.get(h['name']) for h in q.get('columnHeaders', [])]
        rows = q.get('rows') or []                       # nothing to show: an empty list, or no 'rows' at all
        if not rows or 'at' not in names:
            return {'points': 0, 'note': FEW}
        rows = sorted(rows, key=lambda r: r[names.index('at')])
        out = {k: [round(r[i], 4) if isinstance(r[i], float) else r[i] for r in rows] for i, k in enumerate(names) if k}
        return {'points': len(rows), 'plays': sum(n or 0 for n in out.get('started', [])), **out}

    def apply_cover(self, post, account):
        """The clip's custom thumbnail (after processing, which poll() has seen by then). 50 quota units."""
        from pathlib import Path
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload
        c = post['clip']
        if not c.get('cover') or post['remote'].get('cover_v') == c.get('cover_v') or not Path(c['cover']).exists():
            return None
        try:
            _build(_creds(account)).thumbnails().set(
                videoId=post['remote_id'], media_body=MediaFileUpload(c['cover'], mimetype='image/jpeg')).execute()
        except HttpError as e:
            status = int(getattr(e.resp, 'status', 0) or 0)
            if status >= 500 or status == 429:
                raise PlatformError(f'YouTube is busy ({status}).', retry=True)
            why = ('your channel needs custom thumbnails switched on: verify it at youtube.com/verify, then set the '
                   'thumbnail again') if status == 403 else _short(e)
            return {'cover_v': c['cover_v'], 'note': f'Custom thumbnail not set on YouTube: {why}.'}
        return {'cover_v': c['cover_v'], 'note': None}
