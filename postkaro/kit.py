"""Reading what to post, and adding it to the queue as drafts.

PostKaro reads either
  - a post kit: `post.json` (docs/post-kit.md; ClipKaro writes one after editing), or
  - a ClipKaro project folder without one (output/<project>/: clips.json, project.json, edited/ or clips/),
    so older ClipKaro runs can be posted too.

Text for each platform comes from the kit when it has some, otherwise from the clip's title and caption:
  YouTube    title = clip title; description = caption
  Instagram  caption = caption without #shorts, at most 5 hashtags
  Facebook   caption = caption without #shorts
Then (0.14) each gets a "Full video" line when the full video is on YouTube (full_video_line).
"""
import json
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from . import db, rules, settings

KIT_VERSION = 1


def load(path):
    """A normalized kit from a post.json or a ClipKaro project folder."""
    p = Path(path).expanduser().resolve()
    if p.is_dir():
        return from_file(p / 'post.json') if (p / 'post.json').exists() else from_clipkaro(p)
    if p.suffix == '.json' and p.exists():
        return from_file(p)
    raise ValueError(f'not a post.json or a ClipKaro project folder: {p}')


def from_file(f):
    k = json.loads(f.read_text(encoding='utf-8'))
    if int(k.get('postkit', 0)) > KIT_VERSION:
        raise ValueError(f'{f} is a newer post kit (version {k["postkit"]}); update PostKaro (git pull)')
    src = k.get('source') or {}
    clips = []
    for c in k.get('clips', []):
        fp = Path(c['file'])
        fp = fp if fp.is_absolute() else (f.parent / fp)
        clips.append({**c, 'file': str(fp.resolve())})
    # a project folder is one batch, whether it came in as its folder or as its post.json
    key = str(f.parent.resolve()) if f.name == 'post.json' else str(f.resolve())
    return {'kit': key, 'project': k.get('project') or f.parent.name, 'title': k.get('title'),
            'channel': src.get('channel'), 'channel_url': src.get('channel_url'), 'source_url': src.get('url'),
            'clips': clips}


def from_clipkaro(folder):
    cj = folder / 'clips.json'
    if not cj.exists():
        raise ValueError(f'no clips.json in {folder}: is this a ClipKaro project folder?')
    clips_in = json.loads(cj.read_text(encoding='utf-8')).get('clips', [])
    try:
        proj = json.loads((folder / 'project.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        proj = {}
    files = {}
    for sub in ('clips', 'edited'):                 # edited wins
        for f in (folder / sub).glob('*.mp4') if (folder / sub).is_dir() else ():
            head = f.name.split('-')[0]
            if head.isdigit() and not f.stem.endswith('-landscape'):   # the 16:9 copy is not the short (0.10)
                files[int(head)] = f
    clips = []
    for c in clips_in:
        f = files.get(c.get('id'))
        if not f:
            continue
        clips.append({'id': c['id'], 'file': str(f.resolve()), 'title': c.get('title'), 'caption': c.get('caption'),
                      'clip_score': c.get('clip_score', c.get('score')), 'note': c.get('honesty_note'),
                      'deep': bool(c.get('deep')), 'text': c.get('post') or c.get('text') or {},
                      'duration': sum(e - s for s, e in c.get('ranges', [])) or None})
    src = proj.get('source') if proj.get('kind') == 'youtube' else None
    return {'kit': str(folder.resolve()), 'project': proj.get('slug') or folder.name, 'title': proj.get('title'),
            'channel': proj.get('channel'), 'channel_url': proj.get('channel_url'), 'source_url': src,
            'clips': clips}


def default_text(c, source_url, s=None):
    """{platform: (title, body)} for one clip."""
    s = s or settings.load()
    title = (c.get('title') or '').strip()
    cap = (c.get('caption') or '').strip() or title
    t = c.get('text') or {}
    yt, ig, fb = t.get('youtube') or {}, t.get('instagram') or {}, t.get('facebook') or {}
    desc = yt.get('description')
    if desc is None:
        desc = cap                                  # 0.14: the "Full video" line is added by full_video_line
    return {'youtube': ((yt.get('title') or title)[:100], desc),
            'instagram': ('', ig.get('caption') or rules.drop_tags(cap, keep=rules.LIMITS['instagram']['hashtags'])),
            'facebook': ('', fb.get('caption') or rules.drop_tags(cap))}


def import_kit(path):
    """Add a kit to the queue as drafts. Safe to repeat: clips already there keep the user's edits; new
    clips are added; changed video files (re-edited clips) are picked up. Returns the batch id."""
    k = load(path)
    s = settings.load()
    b = db.one('SELECT id FROM batches WHERE kit=?', (k['kit'],))
    if b:
        bid = b['id']
        db.run('UPDATE batches SET project=?, title=?, channel=?, channel_url=?, source_url=? WHERE id=?',
               (k['project'], k['title'], k['channel'], k['channel_url'], k['source_url'], bid))
    else:
        bid = db.run('INSERT INTO batches (kit, project, title, channel, channel_url, source_url, created) '
                     'VALUES (?, ?, ?, ?, ?, ?, ?)', (k['kit'], k['project'], k['title'], k['channel'],
                                                       k['channel_url'], k['source_url'], db.iso(db.now())))
    auto = auto_accounts(k['kit'], k['channel'], k['source_url']) or {}     # 0.13: new posts go to the account named like the
    picks = {p: auto[p]['account_id'] for p in settings.NAMES if auto.get(p)}   # brand / channel (None: default)
    full = {x: k[x] for x in ('source_url', 'channel', 'channel_url', 'title')}   # 0.14: for the "Full video" line
    for c in k['clips']:
        f = Path(c['file'])
        if not f.exists():
            continue
        dur = probe_duration(f) or c.get('duration')
        size = f.stat().st_size
        row = db.one('SELECT id FROM clips WHERE batch_id=? AND no=?', (bid, c['id']))
        fx = dict(c.get('facts') or {})
        tags = ((c.get('text') or {}).get('youtube') or {}).get('tags')
        if tags:                                        # 0.11: YouTube's own tags (EditKaro's long videos)
            fx['youtube_tags'] = [str(t) for t in tags]
        facts = json.dumps(fx) if fx else None
        kind = c.get('kind') if c.get('kind') in ('long', 'short') else None
        if row:
            db.run('UPDATE clips SET file=?, duration=?, size=?, score=?, title=?, caption=?, note=?, deep=?, '
                   'facts=COALESCE(?, facts), kind=? WHERE id=?', (str(f), dur, size, c.get('clip_score'), c.get('title'),
                                                                   c.get('caption'), c.get('note'), int(bool(c.get('deep'))),
                                                                   facts, kind, row['id']))
            cid = row['id']
        else:
            cid = db.run('INSERT INTO clips (batch_id, no, file, duration, size, score, title, caption, note, deep, '
                         'facts, kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                         (bid, c['id'], str(f), dur, size, c.get('clip_score'), c.get('title'), c.get('caption'),
                          c.get('note'), int(bool(c.get('deep'))), facts, kind))
        texts = default_text(c, k['source_url'], s)
        clip = {'duration': dur, 'size': size, 'kind': kind}
        only = [x for x in c.get('platforms') or [] if x in texts]   # 0.11: a clip for some platforms only
        for plat, (title, body) in texts.items():
            if only and plat not in only:
                continue
            if db.one('SELECT id FROM posts WHERE clip_id=? AND platform=?', (cid, plat)):
                continue
            # a video the platform can't take (too long for a Facebook Reel) starts unticked; text can be fixed
            hard = rules.media_problems(plat, clip)
            if kind != 'long' and not c.get('after'):  # a long video is the full video; a teaser has its own link
                body = with_full_video(plat, body, full, picks.get(plat) or default_account(plat), s)
            db.run('INSERT INTO posts (clip_id, platform, enabled, title, body, state, account, updated) '
                   'VALUES (?, ?, ?, ?, ?, "draft", ?, ?)', (cid, plat, int(not hard), title, body, picks.get(plat),
                                                             db.iso(db.now())))
    link_after(bid, k['clips'])
    return bid


def link_after(bid, clips):
    """0.11: a clip with "after": {"clip": N, "platform": "youtube"} goes out after that post (EditKaro's Instagram
    teaser after its YouTube video): "{youtube_link}" in its text becomes that video's link, and it waits for it."""
    for c in clips:
        a = c.get('after') or {}
        if not a.get('clip'):
            continue
        dep = db.one('SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.batch_id=? AND c.no=? AND '
                     'p.platform=?', (bid, a['clip'], a.get('platform') or 'youtube'))
        me = db.one('SELECT id FROM clips WHERE batch_id=? AND no=?', (bid, c['id']))
        if not dep or not me:
            continue
        name = settings.NAMES.get(a.get('platform') or 'youtube', 'YouTube')
        db.run('UPDATE posts SET after_post=?, note=? WHERE clip_id=? AND after_post IS NULL',
               (dep['id'], f'Goes out after the {name} video of clip {a["clip"]} is public, with its link where the text '
                           'says {youtube_link}.', me['id']))


# ---------- 0.14: the "Full video" line ----------

UNSENT = ('draft', 'scheduled', 'failed', 'missed')    # a missed post counts only when it was never uploaded
TAIL_TAGS = re.compile(r'(?:(?:^|\s+)#[^\s#]+)+\s*$')


def default_account(platform):
    a = db.active_account(platform)
    return a and a['account_id']


def youtube_video(url):
    """A link to one YouTube video (youtu.be, watch, live, shorts), not a channel page."""
    if not from_youtube(url):
        return False
    u = urlparse(url)
    if (u.hostname or '').lower() == 'youtu.be':
        return bool(u.path.strip('/'))
    return (u.path == '/watch' and 'v=' in u.query) or u.path.startswith(('/live/', '/shorts/'))


def channel_id(url):
    m = re.search(r'/channel/(UC[\w-]{22})', url or '')
    return m.group(1) if m else None


def same_channel(account_id, b):
    """Does the YouTube channel a Short goes to hold the full video? By the channel's id, else by its name."""
    if not account_id:
        return False
    cid = channel_id(b.get('channel_url'))
    if cid:
        return cid == account_id
    a = next((x for x in db.accounts('youtube') if x['account_id'] == account_id), None)
    return bool(a and b.get('channel') and squash(a['name']) == squash(b['channel']))


def short_title(title, most=80):
    """The full video's title for Instagram, where it is what viewers search for: the part before "|"."""
    t = re.split(r'\s*\|+\s*', (title or '').strip())[0].strip()
    if len(t) > most:
        t = t[:most].rsplit(' ', 1)[0].rstrip(' ,.-:') + '…'
    return t


def full_video_line(platform, b, account_id=None, s=None):
    """The "Full video" line of one post, or '' (switched off, or the full video is not a YouTube video: a Twitch
    stream's recording is deleted after a few weeks). b: the video (source_url, channel, channel_url, title).
    account_id: the YouTube channel the Short goes to; on the full video's own channel the channel is not named.
      YouTube    🎬 Full video: <link>   /   🎬 Full video at <channel> channel: <link>
      Facebook   🎬 Full video at <channel> channel: <link>
      Instagram  🎬 Full video at <channel> channel on YouTube: "<title>"   (links can't be tapped there)"""
    s = s or settings.load()
    url = (b.get('source_url') or '').strip()
    if not s.get(f'{platform}_full_video_line') or not youtube_video(url):
        return ''
    ch = ' '.join((b.get('channel') or '').split())
    at = f' at {ch}' + ('' if ch.lower().endswith('channel') else ' channel') if ch else ''
    if platform == 'instagram':
        t = short_title(b.get('title'))
        return f'🎬 Full video{at} on YouTube' + (f': "{t}"' if t else '')
    if platform == 'youtube' and same_channel(account_id, b):
        at = ''
    return f'🎬 Full video{at}: {url}'


def has_full_video(body, url):
    return '🎬 Full video' in (body or '') or bool(url and url in (body or ''))


def add_line(body, line):
    """The line on its own, above the hashtags at the end (they stay last)."""
    body = (body or '').rstrip()
    m = TAIL_TAGS.search(body)
    text, tags = (body[:m.start()].rstrip(), body[m.start():].strip()) if m else (body, '')
    return '\n\n'.join(x for x in (text, line, tags) if x)


def fits(platform, body):
    lim = rules.LIMITS[platform]
    if platform == 'youtube':
        return len(body.encode('utf-8')) <= lim['desc_bytes']
    return len(body) <= lim['caption']


def with_full_video(platform, body, b, account_id=None, s=None):
    """The text with its "Full video" line; as it was when it has one already, when there is none, or when the
    line would make it too long for the platform."""
    line = full_video_line(platform, b, account_id, s)
    if not line or has_full_video(body, b.get('source_url')):
        return body
    new = add_line(body, line)
    return new if fits(platform, new) else body


def add_full_video_lines(dry=False, s=None):
    """0.14, once for the videos added before: the "Full video" line on every post not uploaded yet (a draft,
    scheduled, failed, or missed and never uploaded). Uploaded and live posts, long videos and teasers are left
    as they are; a text that has the line keeps it as it is, and the rest of every text stays. Safe to repeat.
    Returns {platform: {'added', 'had', 'none', 'long'}}: given the line, had it already, no line for it (the full
    video is not on YouTube, or the switch is off), too long with it."""
    s = s or settings.load()
    default = {p: default_account(p) for p in settings.NAMES}
    q = ','.join('?' * len(UNSENT))
    rows = db.rows(f"SELECT p.id, p.platform, p.body, p.state, p.remote_id, p.account, b.source_url, b.channel, "
                   f"b.channel_url, b.title FROM posts p JOIN clips c ON c.id=p.clip_id JOIN batches b ON b.id=c.batch_id "
                   f"WHERE p.state IN ({q}) AND p.after_post IS NULL AND COALESCE(c.kind, '') != 'long' "
                   f"AND NOT (p.state='missed' AND p.remote_id IS NOT NULL) ORDER BY p.id", UNSENT)
    out = {p: {'added': 0, 'had': 0, 'none': 0, 'long': 0} for p in settings.NAMES}
    con = None if dry else db.connect()
    try:
        for r in rows:
            n = out[r['platform']]
            line = full_video_line(r['platform'], r, r['account'] or default[r['platform']], s)
            if not line:
                n['none'] += 1
            elif has_full_video(r['body'], r['source_url']):
                n['had'] += 1
            elif not fits(r['platform'], add_line(r['body'], line)):
                n['long'] += 1
            elif dry:
                n['added'] += 1
            else:
                with con:                           # only if nothing changed it meanwhile (the page, the worker)
                    done = con.execute('UPDATE posts SET body=?, updated=? WHERE id=? AND state=? AND body IS ?',
                                       (add_line(r['body'], line), db.iso(db.now()), r['id'], r['state'],
                                        r['body'])).rowcount
                if done:
                    n['added'] += 1
    finally:
        if con:
            con.close()
    return out


# ---------- 0.13: which of your accounts a video's clips go to ----------

def brand_of(kit_key):
    """The brand ClipKaro made the video's clips with ("Brand: mychannel": output/<project>/kit.json, ClipKaro
    2.16), or ''."""
    try:
        k = json.loads((Path(kit_key) / 'kit.json').read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return ''
    b = k.get('brand') if isinstance(k, dict) else None
    return b.strip() if isinstance(b, str) else ''


def squash(name):
    """Names are compared without case, spaces or dots: 'My Channel' and 'my.channel' are both 'mychannel'."""
    return ''.join(ch for ch in (name or '').lower() if ch.isalnum())


def match_account(platform, word):
    """The connected account of a platform named like the word: the one whose name is the word, else the one
    whose name holds it ('mychannel' finds 'My Channel Official'). None when none does, or when two could."""
    w = squash(word)
    if len(w) < 3:
        return None
    accs = db.accounts(platform)
    for found in ([a for a in accs if w in (squash(a['name']), squash(a['extra'].get('username')))],
                  [a for a in accs if len(w) >= 4 and w in squash(a['name'])]):
        if found:
            return found[0] if len(found) == 1 else None
    return None


def from_youtube(url):
    host = (urlparse(url or '').hostname or '').lower()
    return host in ('youtu.be', 'youtube.com') or host.endswith('.youtube.com')


def auto_accounts(kit_key, channel, source_url):
    """Where a video's clips go when nobody picked: on each platform, the account named like the video's brand,
    or, when it has no brand, like the YouTube channel the video came from (a Twitch or Kick stream's channel, or
    a file's, is not one of your accounts, even when the name is the same). {'by': 'brand' | 'channel', 'word':
    ..., platform: account or None}; None when the video has neither. A brand that matches no account on a
    platform picks nothing there (the default stays): the brand says where the clips belong, so they never fall
    back to the source channel."""
    brand = brand_of(kit_key)
    by, word = ('brand', brand) if brand else ('channel', (channel or '').strip() if from_youtube(source_url) else '')
    if not word:
        return None
    return {'by': by, 'word': word, **{p: match_account(p, word) for p in settings.NAMES}}


def is_own(batch, s=None):
    s = s or settings.load()
    ch = (batch.get('channel') or '').strip().lower()
    return not ch or ch in {m.strip().lower() for m in s.get('my_channels', [])}


def probe_duration(f):
    """Length of a video in seconds: ffprobe when it's there, otherwise read from the MP4 header."""
    if shutil.which('ffprobe'):
        try:
            r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of',
                                'default=nw=1:nk=1', str(f)], capture_output=True, text=True, timeout=30)
            return round(float(r.stdout.strip()), 2)
        except (ValueError, subprocess.SubprocessError, OSError):
            pass
    return mp4_duration(f)


def mp4_duration(path):
    try:
        with open(path, 'rb') as f:
            total, pos = os.fstat(f.fileno()).st_size, 0
            while pos + 8 <= total:
                f.seek(pos)
                size, typ = struct.unpack('>I4s', f.read(8))
                head = 8
                if size == 1:
                    size, head = struct.unpack('>Q', f.read(8))[0], 16
                elif size == 0:
                    size = total - pos
                if size < 8:
                    return None
                if typ == b'moov':
                    q, end = pos + head, pos + size
                    while q + 8 <= end:
                        f.seek(q)
                        s2, t2 = struct.unpack('>I4s', f.read(8))
                        if t2 == b'mvhd':
                            version = f.read(4)[0]
                            if version == 1:
                                f.read(16)
                                scale, dur = struct.unpack('>IQ', f.read(12))
                            else:
                                f.read(8)
                                scale, dur = struct.unpack('>II', f.read(8))
                            return round(dur / scale, 2) if scale else None
                        if s2 < 8:
                            return None
                        q += s2
                    return None
                pos += size
    except (OSError, struct.error, IndexError):
        return None
    return None
