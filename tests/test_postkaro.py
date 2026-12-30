"""PostKaro tests. No real accounts: the platforms are fakes, logins go to a throwaway folder.

    .venv/bin/python -m unittest discover -s tests -v        (Windows: .venv\\Scripts\\python)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = tempfile.mkdtemp(prefix='postkaro-test-')
os.environ.update(POSTKARO_HOME=HOME, POSTKARO_VAULT='file', POSTKARO_NO_NOTIFY='1')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from postkaro import catchup, covers, db, igcopy, kit, paths, planner, rules, settings, stats, studio, vault, worker  # noqa: E402
from postkaro import platforms  # noqa: E402
from postkaro.platforms.base import Platform, PlatformError  # noqa: E402

UTC = timezone.utc
HAS_FFMPEG = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def make_mp4(path, seconds):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=blue:s=108x192:d={seconds}',
                    '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono', '-t', str(seconds), '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(path)], check=True)


def reset_db():
    for f in Path(HOME).glob('postkaro.db*'):
        f.unlink()
    (Path(HOME) / 'settings.json').unlink(missing_ok=True)


def clipkaro_project(root, durations=(5, 100), channel='Some Podcast'):
    """A small ClipKaro project folder: clips.json, project.json, edited/NN-*.mp4."""
    p = Path(root) / 'my-video-abc123'
    (p / 'edited').mkdir(parents=True)
    clips = []
    for i, d in enumerate(durations, 1):
        make_mp4(p / 'edited' / f'{i:02d}-clip-{i}.mp4', d)
        clips.append({'id': i, 'title': f'Clip number {i}', 'ranges': [[10.0 * i, 10.0 * i + d]],
                      'caption': f'Kya baat hai {i} #one #two #three #four #five #six #Shorts', 'clip_score': 5 + i,
                      'honesty_note': 'one judge objected' if i == 2 else None})
    (p / 'clips.json').write_text(json.dumps({'clips': clips}))
    (p / 'project.json').write_text(json.dumps({'kind': 'youtube', 'source': 'https://youtu.be/abc123',
                                                'title': 'My long video', 'channel': channel, 'slug': p.name}))
    return p


class Fake(Platform):
    """remote=True behaves like YouTube/Facebook, remote=False like Instagram."""

    def __init__(self, name, remote):
        self.name, self.remote_schedule = name, remote
        self.upload_ahead = None if remote else timedelta(hours=23)
        self.max_ahead = None
        self.min_ahead = timedelta(0)
        self.calls, self.fail_upload, self.login_broken, self.now = [], [], False, None
        self.updatable = True
        self.used = []                         # (step, account id) for each upload and poll

    def check(self, account):
        if self.login_broken:
            return {'ok': False, 'problem': 'login gone'}
        return {'ok': True, 'name': account['name'], 'expires': account.get('expires')}

    def upload(self, post, account, progress):
        self.calls.append(('upload', post['id'], post['when']))
        self.used.append(('upload', account['account_id']))
        if self.login_broken:
            raise PlatformError('login gone', login=True)
        if self.fail_upload:
            raise self.fail_upload.pop(0)
        progress(1.0)
        return {'id': f'R{post["id"]}'}

    def poll(self, post, account):
        self.calls.append(('poll', post['id']))
        self.used.append(('poll', account['account_id']))
        when = post['when']
        if self.remote_schedule and (when is None or self.now >= when):
            return 'live', f'https://example/{post["remote_id"]}'
        return 'ready', None

    def publish(self, post, account):
        self.calls.append(('publish', post['id']))
        return {'url': f'https://example/ig/{post["remote_id"]}'}

    def update(self, post, account):
        self.calls.append(('update', post['id']))
        return self.updatable

    def cancel(self, post, account):
        self.calls.append(('cancel', post['id']))

    numbers = None

    def stats(self, post, account):
        self.calls.append(('stats', post['id']))
        if self.numbers is None:
            raise PlatformError('no numbers here')
        return dict(self.numbers)

    cover_result = 'ok'

    def apply_cover(self, post, account):
        c = post['clip']
        if not c.get('cover') or post['remote'].get('cover_v') == c.get('cover_v'):
            return None
        self.calls.append(('cover', post['id'], c['cover_v']))
        if self.cover_result == 'boom':
            raise RuntimeError('thumbnail bug')
        return {'cover_v': c['cover_v'], 'note': None if self.cover_result == 'ok' else self.cover_result}


class Base(unittest.TestCase):
    def setUp(self):
        reset_db()
        self.tmp = tempfile.mkdtemp(prefix='pk-proj-')
        self.fakes = {'youtube': Fake('youtube', True), 'facebook': Fake('facebook', True),
                      'instagram': Fake('instagram', False)}
        platforms.OVERRIDE.clear()
        platforms.OVERRIDE.update(self.fakes)
        worker.progress.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        platforms.OVERRIDE.clear()

    def connect_all(self):
        db.save_account('youtube', 'UC1', 'My Channel')
        db.save_account('facebook', 'P1', 'My Page', extra={'meta_user': 'U1'})
        db.save_account('instagram', 'IG1', 'myhandle', extra={'meta_user': 'U1', 'username': 'myhandle'})


class TestRules(unittest.TestCase):
    def test_hashtags_and_drop(self):
        text = 'Ramayan ka budget #ramayan #बॉलीवुड #budget, #Shorts!'
        self.assertEqual(rules.hashtags(text), ['#ramayan', '#बॉलीवुड', '#budget', '#Shorts'])
        self.assertEqual(rules.drop_tags(text), 'Ramayan ka budget #ramayan #बॉलीवुड #budget, !')
        self.assertEqual(rules.hashtags(rules.drop_tags('#a #b #c #d #e #f #g', keep=5)), ['#a', '#b', '#c', '#d', '#e'])
        self.assertEqual(rules.hashtags('price is 5#3 and C# rocks'), [])

    def test_checks(self):
        err, _ = rules.check('youtube', 'x' * 101, '', {'duration': 30})
        self.assertTrue(any('101' in e for e in err))
        err, warn = rules.check('youtube', 'ok', 'd', {'duration': 200})
        self.assertFalse(err)
        self.assertTrue(any('normal video' in w for w in warn))
        err, _ = rules.check('youtube', 'a <b>', '', {'duration': 30})
        self.assertTrue(any('<' in e for e in err))
        err, _ = rules.check('youtube', 'ok', 'है' * 1700, {'duration': 30})
        self.assertTrue(any('bytes' in e for e in err))
        err, _ = rules.check('instagram', '', '#a #b #c #d #e #f', {'duration': 30})
        self.assertTrue(any('6 hashtags' in e for e in err))
        err, _ = rules.check('facebook', '', 'hi', {'duration': 95})
        self.assertTrue(any('90 seconds' in e for e in err))
        _, warn = rules.check('facebook', '', 'hi', {'duration': 30}, own=False, channel='X')
        self.assertTrue(any('Not your video (X)' in w for w in warn))


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestKit(Base):
    def test_import_clipkaro_folder(self):
        proj = clipkaro_project(self.tmp)
        bid = kit.import_kit(proj)
        clips = db.rows('SELECT * FROM clips WHERE batch_id=? ORDER BY no', (bid,))
        self.assertEqual(len(clips), 2)
        self.assertAlmostEqual(clips[0]['duration'], 5, delta=0.2)
        self.assertEqual(clips[1]['note'], 'one judge objected')
        posts = {(p['clip_id'], p['platform']): p for p in db.rows('SELECT * FROM posts')}
        self.assertEqual(len(posts), 6)
        yt = posts[(clips[0]['id'], 'youtube')]
        self.assertEqual(yt['title'], 'Clip number 1')
        self.assertIn('🎬 Full video at Some Podcast channel: https://youtu.be/abc123', yt['body'])   # 0.14
        ig = posts[(clips[0]['id'], 'instagram')]
        self.assertEqual(len(rules.hashtags(ig['body'])), 5)
        self.assertNotIn('#Shorts', ig['body'])
        self.assertNotIn('#Shorts', posts[(clips[0]['id'], 'facebook')]['body'])
        self.assertFalse(posts[(clips[1]['id'], 'facebook')]['enabled'])      # 100 s: too long for a Reel
        self.assertTrue(posts[(clips[1]['id'], 'youtube')]['enabled'])
        b = db.one('SELECT * FROM batches WHERE id=?', (bid,))
        self.assertFalse(kit.is_own(b))
        settings.save({'my_channels': ['some podcast']})
        self.assertTrue(kit.is_own(b))

    def test_reimport_keeps_edits(self):
        proj = clipkaro_project(self.tmp)
        bid = kit.import_kit(proj)
        pid = db.one("SELECT id FROM posts WHERE platform='youtube'")['id']
        db.update_post(pid, title='My own title')
        self.assertEqual(kit.import_kit(proj), bid)
        self.assertEqual(db.post(pid)['title'], 'My own title')
        self.assertEqual(db.one('SELECT COUNT(*) n FROM posts')['n'], 6)

    def test_post_kit_file(self):
        d = Path(self.tmp) / 'kit'
        d.mkdir()
        make_mp4(d / 'a.mp4', 4)
        (d / 'post.json').write_text(json.dumps({'postkit': 1, 'project': 'p', 'title': 'T', 'source': {
            'channel': 'Me', 'url': 'https://youtu.be/x'}, 'clips': [{
                'id': 1, 'file': 'a.mp4', 'title': 'Hello', 'caption': 'cap #a', 'clip_score': 7.1, 'text': {
                    'youtube': {'title': 'YT title', 'description': 'YT desc'},
                    'instagram': {'caption': 'IG cap'}, 'facebook': {'caption': 'FB cap'}}}]}))
        bid = kit.import_kit(d)
        got = {p['platform']: p for p in db.rows('SELECT * FROM posts')}
        self.assertEqual((got['youtube']['title'], got['youtube']['body']),          # 0.14: the "Full video" line too
                         ('YT title', 'YT desc\n\n🎬 Full video at Me channel: https://youtu.be/x'))
        self.assertEqual(got['instagram']['body'], 'IG cap\n\n🎬 Full video at Me channel on YouTube: "T"')
        self.assertEqual(got['facebook']['body'], 'FB cap\n\n🎬 Full video at Me channel: https://youtu.be/x')
        self.assertTrue(bid)
        (d / 'post.json').write_text(json.dumps({'postkit': 99, 'clips': []}))
        with self.assertRaises(ValueError):
            kit.load(d)

    def accounts_to_pick_from(self):
        db.save_account('youtube', 'UC1', 'My Channel')                            # the defaults
        db.save_account('facebook', 'P1', 'My Page', extra={'meta_user': 'U1'})
        db.save_account('instagram', 'IG1', 'myhandle', extra={'meta_user': 'U1', 'username': 'myhandle'})
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        db.save_account('facebook', 'P2', 'Second Channel Official', extra={'meta_user': 'U1'}, active=False)

    def picks(self):
        return {p['platform']: p['account'] for p in db.rows('SELECT platform, account FROM posts')}

    def test_auto_pick_by_brand(self):
        """0.13: the clips go to the accounts named like the video's ClipKaro brand: the same name first, else the
        one name that holds it; a platform with none keeps the default. The brand wins over the video's channel."""
        self.accounts_to_pick_from()
        proj = clipkaro_project(self.tmp, channel='My Channel')
        (proj / 'kit.json').write_text(json.dumps({'brand': 'secondchannel'}))
        bid = kit.import_kit(proj)
        self.assertEqual(self.picks(), {'youtube': 'UC2', 'facebook': 'P2', 'instagram': None})
        auto = kit.auto_accounts(str(proj), 'My Channel', 'https://youtu.be/abc123')
        self.assertEqual((auto['by'], auto['word'], auto['instagram']), ('brand', 'secondchannel', None))
        b = db.one('SELECT * FROM batches WHERE id=?', (bid,))
        self.assertEqual(kit.auto_accounts(b['kit'], b['channel'], b['source_url'])['youtube']['account_id'], 'UC2')
        twitch = kit.auto_accounts(str(proj), 'my_twitch', 'https://www.twitch.tv/videos/1')   # a brand: any source
        self.assertEqual(twitch['youtube']['account_id'], 'UC2')

    def test_auto_pick_by_channel(self):
        """No brand: the account named like the YouTube channel the video came from; a dot or a space makes no
        difference ('my.handle' is 'myhandle'). A video from someone else's channel matches nothing, and so does
        a stream from Twitch (its channel is not one of your accounts, even when the name is the same)."""
        self.accounts_to_pick_from()
        for url in ('https://youtu.be/x', 'https://www.youtube.com/live/x', 'https://m.youtube.com/watch?v=x'):
            self.assertEqual(kit.auto_accounts(self.tmp, 'Second Channel', url)['youtube']['account_id'], 'UC2', url)
        for url in ('https://www.twitch.tv/videos/1', 'https://kick.com/x', None, 'https://notyoutube.com/x'):
            self.assertIsNone(kit.auto_accounts(self.tmp, 'Second Channel', url), url)
        kit.import_kit(clipkaro_project(self.tmp, channel='second channel'))
        self.assertEqual(self.picks(), {'youtube': 'UC2', 'facebook': 'P2', 'instagram': None})
        reset_db()
        self.accounts_to_pick_from()
        kit.import_kit(clipkaro_project(tempfile.mkdtemp(dir=self.tmp), channel='my.handle'))
        self.assertEqual(self.picks(), {'youtube': None, 'facebook': None, 'instagram': 'IG1'})
        reset_db()
        self.accounts_to_pick_from()
        kit.import_kit(clipkaro_project(tempfile.mkdtemp(dir=self.tmp)))                # 'Some Podcast'
        self.assertEqual(self.picks(), {'youtube': None, 'facebook': None, 'instagram': None})

    def test_auto_pick_never_guesses(self):
        """A brand that names no account picks nothing, not the video's channel; two accounts that could both be
        meant pick nothing; a re-import keeps the account picked on the page."""
        self.accounts_to_pick_from()
        proj = clipkaro_project(self.tmp, channel='Second Channel')
        (proj / 'kit.json').write_text(json.dumps({'brand': 'animestuff'}))
        kit.import_kit(proj)
        self.assertEqual(self.picks(), {'youtube': None, 'facebook': None, 'instagram': None})
        db.save_account('youtube', 'UC3', 'Second Channel Clips', active=False)
        self.assertIsNone(kit.match_account('youtube', 'second'))                     # Second Channel, ... Clips
        self.assertEqual(kit.match_account('youtube', 'Second Channel')['account_id'], 'UC2')   # the same name wins
        self.assertIsNone(kit.match_account('youtube', 'my'))                         # too short to mean anything
        db.run("UPDATE posts SET account='UC1' WHERE platform='youtube'")
        (proj / 'kit.json').write_text(json.dumps({'brand': 'secondchannel'}))
        kit.import_kit(proj)
        self.assertEqual(self.picks()['youtube'], 'UC1')


class TestFullVideo(Base):
    """0.14: a "Full video" line on every platform when the full video is on YouTube, and the one-time update of the
    posts added before."""
    CH = 'UC' + 'x' * 22

    def video(self, **kw):
        return {'source_url': 'https://youtu.be/abc', 'channel': 'HERO TALKS',
                'channel_url': f'https://www.youtube.com/channel/{self.CH}',
                'title': 'Hero Wapas Aa Sakta Hai || Comics Explained in Hindi', **kw}

    def test_above_the_hashtags(self):
        self.assertEqual(kit.add_line('Kya baat hai 👇 #a #b', 'L'), 'Kya baat hai 👇\n\nL\n\n#a #b')
        self.assertEqual(kit.add_line('No tags here', 'L'), 'No tags here\n\nL')
        self.assertEqual(kit.add_line('#a #b', 'L'), 'L\n\n#a #b')
        self.assertEqual(kit.add_line('', 'L'), 'L')
        self.assertEqual(kit.add_line('A #mid tag, then words', 'L'), 'A #mid tag, then words\n\nL')

    def test_the_line_on_each_platform(self):
        b = self.video()
        self.assertEqual(kit.full_video_line('youtube', b, 'UC_another'),
                         '🎬 Full video at HERO TALKS channel: https://youtu.be/abc')
        self.assertEqual(kit.full_video_line('youtube', b, self.CH), '🎬 Full video: https://youtu.be/abc')   # its own channel
        self.assertEqual(kit.full_video_line('facebook', b), '🎬 Full video at HERO TALKS channel: https://youtu.be/abc')
        self.assertEqual(kit.full_video_line('instagram', b),             # no link: links can't be tapped on Instagram
                         '🎬 Full video at HERO TALKS channel on YouTube: "Hero Wapas Aa Sakta Hai"')
        self.assertTrue(kit.full_video_line('youtube', self.video(source_url='https://www.youtube.com/live/abc')))
        for url in ('https://www.twitch.tv/videos/123', 'https://www.youtube.com/@mychannel', None):
            self.assertEqual(kit.full_video_line('facebook', self.video(source_url=url)), '', url)
        db.save_account('youtube', 'UC1', 'Hero Talks')                  # no channel link: the same name counts
        self.assertEqual(kit.full_video_line('youtube', self.video(channel_url=None), 'UC1'),
                         '🎬 Full video: https://youtu.be/abc')
        settings.save({'instagram_full_video_line': False})
        self.assertEqual(kit.full_video_line('instagram', b), '')
        self.assertTrue(kit.full_video_line('facebook', b))

    def test_not_twice_and_never_too_long(self):
        b = self.video()
        once = kit.with_full_video('facebook', 'Hi #a', b)
        self.assertEqual(kit.with_full_video('facebook', once, b), once)
        self.assertEqual(kit.with_full_video('youtube', 'see https://youtu.be/abc', b), 'see https://youtu.be/abc')
        self.assertEqual(kit.with_full_video('instagram', 'x' * 2190, b), 'x' * 2190)    # 2,200 characters at most

    @unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
    def test_on_its_own_channel_the_channel_is_not_named(self):
        self.connect_all()                                                # YouTube: My Channel (UC1)
        kit.import_kit(clipkaro_project(self.tmp, channel='My Channel'))
        yt = db.one("SELECT body FROM posts WHERE platform='youtube'")['body']
        self.assertTrue(yt.endswith('🎬 Full video: https://youtu.be/abc123\n\n#one #two #three #four #five #six #Shorts'), yt)

    @unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
    def test_the_posts_added_before(self):
        settings.save({f'{p}_full_video_line': False for p in settings.NAMES})     # added before 0.14: no line
        bid = kit.import_kit(clipkaro_project(self.tmp))
        settings.save({f'{p}_full_video_line': True for p in settings.NAMES})
        post = {(r['no'], r['platform']): r['id'] for r in db.rows(
            'SELECT p.id, p.platform, c.no FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.batch_id=?', (bid,))}
        self.assertFalse(any('🎬' in r['body'] for r in db.rows('SELECT body FROM posts')))
        db.update_post(post[1, 'youtube'], state='live', remote_id='v1', body='live text')
        db.update_post(post[1, 'instagram'], state='waiting', remote_id='c1', body='uploaded text')
        db.update_post(post[2, 'instagram'], state='missed', remote_id='c2', body='uploaded, missed')
        db.update_post(post[1, 'facebook'], body='My own words #x')
        db.update_post(post[2, 'facebook'], body='x' * 4990)
        before = {r['id']: r['body'] for r in db.rows('SELECT id, body FROM posts')}
        dry = kit.add_full_video_lines(dry=True)
        self.assertEqual({r['id']: r['body'] for r in db.rows('SELECT id, body FROM posts')}, before)   # nothing changed
        self.assertEqual((dry['youtube']['added'], dry['facebook']['added'], dry['facebook']['long']), (1, 1, 1))
        res = kit.add_full_video_lines()
        self.assertEqual(res, dry)
        body = {k: db.post(v)['body'] for k, v in post.items()}
        self.assertEqual(body[1, 'facebook'], 'My own words\n\n🎬 Full video at Some Podcast channel: https://youtu.be/abc123\n\n#x')
        self.assertIn('🎬 Full video at Some Podcast channel: https://youtu.be/abc123', body[2, 'youtube'])
        self.assertEqual((body[1, 'youtube'], body[1, 'instagram'], body[2, 'instagram'], body[2, 'facebook']),
                         ('live text', 'uploaded text', 'uploaded, missed', 'x' * 4990))     # uploaded, live, too long
        again = kit.add_full_video_lines()
        self.assertEqual((again['youtube']['added'], again['youtube']['had'], again['facebook']['had']), (0, 1, 1))

    def test_no_line_for_a_long_video_or_a_teaser(self):
        d = Path(self.tmp)
        (d / 'long.mp4').write_bytes(b'0' * 100)
        (d / 'teaser.mp4').write_bytes(b'0' * 50)
        (d / 'post.json').write_text(json.dumps({'postkit': 1, 'project': 'review', 'source': {
            'channel': 'Me', 'url': 'https://youtu.be/abc'}, 'clips': [
            {'id': 1, 'kind': 'long', 'platforms': ['youtube'], 'file': 'long.mp4', 'duration': 300, 'title': 'Long'},
            {'id': 2, 'platforms': ['instagram'], 'after': {'clip': 1, 'platform': 'youtube'}, 'file': 'teaser.mp4',
             'duration': 30, 'title': 'Teaser', 'text': {'instagram': {'caption': 'Watch: {youtube_link}'}}}]}))
        kit.import_kit(d)
        kit.add_full_video_lines()
        self.assertFalse(any('🎬' in r['body'] for r in db.rows('SELECT body FROM posts')))


FAKE_RUN = """import json, sys, time
args = sys.argv[1:]
if '--apply' in args or '--undo' in args:
    changes = sys.stdin.read() if '--apply' in args else ''
    open('last-changes.json', 'w').write(changes)
    print('STEP saved', flush=True)
    for step in ('cut', 'edit', 'check'):
        print('STEP ' + step, flush=True)
        print('   working on ' + step, flush=True)
    ok = 'bad' not in changes
    print('RESULT ' + json.dumps({'ok': ok, 'clip': int(args[args.index('--clip') + 1])}), flush=True)
    sys.exit(0 if ok else 1)
if '--find' in args or '--lines' in args:
    q = args[args.index('--find') + 1] if '--find' in args else 'between ' + ' '.join(args[args.index('--lines') + 1:][:2])
    print(json.dumps({'lines': [{'s': 30.0, 'e': 31.0, 'words': [{'i': 4, 'w': q, 's': 30.0, 'e': 31.0}]}]}))
    sys.exit(0)
print(json.dumps({'clip': int(args[args.index('--clip') + 1]), 'start': 10.0, 'end': 15.0, 'edges': {'start': [], 'end': []},
                  'captions': [], 'hidden': [], 'framing': 'auto', 'framings': [], 'emoji': [], 'moods': [], 'whooshes': True}))
"""


class TestStudio(Base):
    """0.9: the review studio calls ClipKaro's `run.py studio` (a stand-in here) and follows its render."""

    def clipkaro(self):
        root = Path(self.tmp) / 'Claude_Clipper'
        (root / 'clipper').mkdir(parents=True)
        (root / 'clipper' / 'studio.py').write_text('')
        (root / 'run.py').write_text(FAKE_RUN)
        proj = clipkaro_project(root / 'output')
        return root, kit.import_kit(proj)

    def wait(self, jid):
        for _ in range(200):
            j = studio.job_view(jid)
            if j['state'] != 'running':
                return j
            import time
            time.sleep(0.05)
        self.fail('the job never ended')

    def test_found_only_in_a_clipkaro_folder(self):
        root, bid = self.clipkaro()
        b = db.one('SELECT * FROM batches WHERE id=?', (bid,))
        self.assertEqual(studio.clipkaro_of(b), (root, 'my-video-abc123'))
        other = kit.import_kit(clipkaro_project(Path(self.tmp) / 'elsewhere'))     # not in a ClipKaro output/
        self.assertIsNone(studio.clipkaro_of(db.one('SELECT * FROM batches WHERE id=?', (other,))))
        c = db.one('SELECT id FROM clips WHERE batch_id=?', (other,))
        with self.assertRaises(studio.StudioError):
            studio.info(c['id'])

    def test_info_apply_and_refresh(self):
        root, bid = self.clipkaro()
        c = db.one('SELECT * FROM clips WHERE batch_id=? AND no=1', (bid,))
        info = studio.info(c['id'])
        self.assertEqual((info['clip'], info['no'], info['job']), (1, 1, None))
        self.assertEqual(len(info['posts']), 3)
        j = self.wait(studio.start(c['id'], {'end': 14.0}))
        self.assertEqual(j['state'], 'done')
        self.assertEqual(j['steps'], ['saved', 'cut', 'edit', 'check'])
        bad = self.wait(studio.start(c['id'], {'framing': 'bad'}))
        self.assertEqual(bad['state'], 'failed')
        self.assertTrue(any('working on' in ln for ln in bad['lines']))

    def test_the_hook_first_switch_goes_to_clipkaro_as_is(self):
        root, bid = self.clipkaro()                    # 0.18.1: "Open on the hook" off / on (ClipKaro v2.18)
        c = db.one('SELECT * FROM clips WHERE batch_id=? AND no=1', (bid,))
        for order in ('normal', 'hook'):
            self.assertEqual(self.wait(studio.start(c['id'], {'order': order}))['state'], 'done')
            self.assertEqual(json.loads((root / 'last-changes.json').read_text()), {'order': order})

    def test_the_added_things_switch_goes_to_clipkaro_as_is(self):
        root, bid = self.clipkaro()                    # 0.22.0: ClipKaro's decorated clips, one switch per thing
        c = db.one('SELECT * FROM clips WHERE batch_id=? AND no=1', (bid,))
        for off in ([0, 2], []):
            self.assertEqual(self.wait(studio.start(c['id'], {'decor_off': off}))['state'], 'done')
            self.assertEqual(json.loads((root / 'last-changes.json').read_text()), {'decor_off': off})

    def test_lines_for_add_a_moment(self):
        root, bid = self.clipkaro()
        c = db.one('SELECT * FROM clips WHERE batch_id=? AND no=1', (bid,))
        self.assertEqual(studio.lines(c['id'], text='gonna try')['lines'][0]['words'][0]['w'], 'gonna try')
        self.assertEqual(studio.lines(c['id'], 20, 140)['lines'][0]['words'][0]['w'], 'between 20.0 140.0')

    def test_an_uploaded_post_blocks_the_change(self):
        root, bid = self.clipkaro()
        c = db.one('SELECT * FROM clips WHERE batch_id=? AND no=1', (bid,))
        p = db.one("SELECT id FROM posts WHERE clip_id=? AND platform='youtube'", (c['id'],))
        db.update_post(p['id'], state='waiting')
        with self.assertRaises(studio.StudioError) as e:
            studio.start(c['id'], {'end': 14.0})
        self.assertIn('YouTube', str(e.exception))
        db.update_post(p['id'], state='live')                 # live: allowed, the page says the post stays
        self.assertEqual(studio.blockers(c['id']), '')


class TestNumbers(Base):
    """0.10: live posts' numbers read back at about 1, 3, 7 and 28 days, for ClipKaro's learning."""

    def live_posts(self):
        self.connect_all()
        bid = kit.import_kit(clipkaro_project(self.tmp))
        posts = db.rows("SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.batch_id=? AND p.platform='youtube'", (bid,))
        now = db.now()
        for k, p in enumerate(posts):
            db.update_post(p['id'], state='live', remote_id=f'V{k}', posted_at=db.iso(now - timedelta(days=8 if k == 0 else 0.2)),
                           url=f'https://youtu.be/V{k}')
        return [p['id'] for p in posts], now

    def test_due_at_checkpoints(self):
        ids, now = self.live_posts()
        self.assertEqual([p['id'] for p in stats.due(now)], [ids[0]])             # 8 days old; the other is too young
        self.fakes['youtube'].numbers = {'views': 120, 'likes': 6, 'comments': 1, 'missing': [
            {'what': 'watched %, shares', 'fix': 'enable', 'link': 'https://console.example/enable'}]}
        self.assertEqual(stats.run(), 1)
        self.assertEqual(stats.due(now), [])                                        # read after day 7: nothing due
        self.assertEqual({p['id'] for p in stats.due(now + timedelta(days=21))}, {ids[0], ids[1]})   # day 28; never read
        self.assertEqual([p['id'] for p in stats.due(now + timedelta(days=1))], [ids[1]])     # the young one at day 1

    def test_numbers_and_gaps(self):
        ids, now = self.live_posts()
        self.fakes['youtube'].numbers = {'views': 120, 'likes': 6, 'comments': 1, 'missing': [
            {'what': 'watched %, shares', 'fix': 'enable', 'link': 'https://console.example/enable'}]}
        stats.run()
        row = next(r for r in stats.export() if r['post'] == ids[0])
        self.assertEqual(row['numbers']['reach'], 120)
        self.assertIn('score', row)
        self.assertIn('facts', row)
        self.assertEqual(row['numbers']['likes_per_1k'], 58.33)           # likes + comments per 1,000 until shares
        self.assertIsNone(row['numbers']['shares_per_1k'])
        self.assertEqual(row['clip'], 1)
        self.assertTrue(row['kit'])
        g = stats.gaps()
        self.assertEqual((g[0]['platform'], g[0]['fix'], g[0]['posts']), ('youtube', 'enable', 1))
        week = {'views': 300, 'week': {'engaged_views': 250, 'avg_view_pct': 92.5, 'shares': 5, 'days': 7.0}}
        self.assertEqual(stats.numbers(week), {'reach': 250, 'watched_pct': 92.5, 'shares_per_1k': 20.0,
                                               'likes': None, 'comments': None})
        # 0.14.2: YouTube's 7-day report says 0 while its own counter has views: the counter, never "0 views"
        empty = {'views': 7, 'likes': 1, 'comments': 0, 'week': {'views': 0, 'engaged_views': 0, 'avg_view_pct': 0,
                                                                 'shares': 0, 'likes': 0, 'days': 7.0}}
        self.assertEqual(stats.numbers(empty), {'reach': 7, 'watched_pct': None, 'shares_per_1k': None, 'likes': 1,
                                                'comments': 0, 'likes_per_1k': 142.86})
        nothing = {'views': 0, 'week': {'views': 0, 'avg_view_pct': 0, 'shares': 0, 'days': 2.0}}
        self.assertEqual(stats.numbers(nothing)['reach'], 0)                 # really no views: 0 stays 0

    def test_a_message_only_while_it_lasts(self):
        """0.14.3: an old post's latest reading may be from before the fix; a newer reading of the same login (for
        the YouTube Analytics API: of any channel) that has the numbers means it is fixed."""
        ids, now = self.live_posts()
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        db.run("UPDATE posts SET account='UC1' WHERE id=?", (ids[0],))
        db.run("UPDATE posts SET account='UC2' WHERE id=?", (ids[1],))
        add = lambda pid, d: db.run('INSERT INTO stats (post_id, taken, age_days, data) VALUES (?, ?, ?, ?)',
                                    (pid, db.iso(now), 1, json.dumps(d)))
        gap = lambda fix: {'views': 5, 'missing': [{'what': 'watched %, shares', 'fix': fix}]}
        seen = lambda: [(g['fix'], g['posts']) for g in stats.gaps()]
        add(ids[0], gap('reconnect'))
        add(ids[1], {'views': 9, 'missing': []})
        add(ids[1], {'error': 'Could not reach YouTube'})                  # a failed read proves nothing
        self.assertEqual(seen(), [('reconnect', 1)])                       # another channel's login is no proof
        add(ids[0], gap('enable'))
        self.assertEqual(seen(), [('enable', 1)])
        add(ids[1], {'views': 10, 'missing': []})                          # the API is on for the whole project
        self.assertEqual(seen(), [])
        add(ids[0], gap('reconnect'))
        db.run("UPDATE posts SET account='UC1' WHERE id=?", (ids[1],))
        add(ids[1], {'views': 11, 'missing': []})                          # the same channel, reconnected
        self.assertEqual(seen(), [])

    OLD = {'views': 1041, 'missing': [], 'week': {'views': 13, 'engaged_views': 8, 'days': 7.0}}
    NEW = {'views': 1041, 'missing': [], 'week': {'views': 1040, 'engaged_views': 477, 'days': 7.0, 'from': '2026-11-20T03:00:00Z'}}

    def reading(self, pid, age, data, taken=None):
        db.run('INSERT INTO stats (post_id, taken, age_days, data) VALUES (?, ?, ?, ?)',
               (pid, db.iso(taken or db.now()), age, json.dumps(data)))

    def test_old_7_day_numbers_are_read_once_more(self):
        """0.21.1: numbers read before the fix lost the first hours of many posts: corrected in the background."""
        ids, now = self.live_posts()                                       # 8 days old, and 0.2
        db.update_post(ids[1], posted_at=db.iso(now - timedelta(days=100)))
        due = lambda later=0.0: [p['id'] for p in stats.due(now + timedelta(days=later))]
        self.reading(ids[0], 7.0, self.OLD)
        self.reading(ids[1], 28.0, self.OLD)
        self.assertEqual(due(), [ids[1], ids[0]])                          # also a post older than 35 days
        self.assertEqual(stats.numbers(stats.best(stats.readings(ids[0]))['data'])['reach'], 8)
        self.fakes['youtube'].numbers = self.NEW
        self.assertEqual(stats.run(), 2)
        self.assertEqual(due(), [])                                        # once
        b = stats.best(stats.readings(ids[1]))
        self.assertEqual((stats.numbers(b['data'])['reach'], b['age_days']), (477, 7.0))      # its first 7 days: "day 7"
        self.assertEqual(len(stats.readings(ids[1])), 2)                   # the old reading is kept

    def test_a_correction_waits_behind_and_gives_up(self):
        ids, now = self.live_posts()
        db.update_post(ids[0], posted_at=db.iso(now - timedelta(days=100)))
        db.update_post(ids[1], posted_at=db.iso(now - timedelta(days=3.1)))
        self.reading(ids[0], 28.0, self.OLD)
        self.reading(ids[1], 1.0, self.OLD)
        due = lambda later=0.0: [p['id'] for p in stats.due(now + timedelta(days=later))]
        self.assertEqual(due(), [ids[1], ids[0]])                          # today's reading first, though it is newer
        self.reading(ids[1], 3.1, self.NEW)
        for n in range(3):                                                 # the video is gone: 3 tries, 12 hours apart
            self.assertEqual(due(n), [ids[0]])
            self.reading(ids[0], 100 + n, {'error': 'YouTube no longer has this video'}, now + timedelta(days=n))
            self.assertEqual(due(n + 0.4), [])
        self.assertEqual(due(3.5), [])
        self.assertEqual(stats.numbers(stats.best(stats.readings(ids[0]))['data'])['reach'], 8)   # better than nothing

    def test_no_correction_without_its_login_or_report(self):
        ids, now = self.live_posts()
        self.reading(ids[0], 7.5, self.OLD)
        db.run("UPDATE posts SET account='GONE' WHERE id=?", (ids[0],))
        self.assertEqual(stats.due(now), [])                               # not connected any more: nothing to ask with
        db.run("UPDATE posts SET account=NULL WHERE id=?", (ids[0],))
        self.assertEqual([p['id'] for p in stats.due(now)], [ids[0]])
        db.run('DELETE FROM stats')
        self.reading(ids[0], 7.5, {'views': 5, 'missing': [{'what': 'x', 'fix': 'enable'}]})
        self.assertEqual(stats.due(now), [])                               # it never had the report: nothing to correct

    def test_the_fullest_week_counts(self):
        """YouTube's report is 2 to 3 days late: the day 28 reading of the first 7 days is fuller than the day 7 one."""
        week = lambda age, n, days=7.0: {'age_days': age, 'data': {'views': 900, 'week': {
            'views': n, 'engaged_views': n, 'days': days, 'from': '2026-11-20T03:00:00Z'}}}
        b = stats.best([week(3.0, 200, 3.0), week(7.1, 400), week(28.0, 460), {'age_days': 28.5, 'data': {'error': 'busy'}}])
        self.assertEqual((b['data']['week']['views'], b['age_days']), (460, 7.0))
        self.assertEqual(stats.best([week(3.0, 200, 3.0)])['age_days'], 3.0)
        b = stats.best([week(7.1, 0), week(28.0, 0)])                      # no report: YouTube's counter, at day 7
        self.assertEqual((stats.numbers(b['data'])['reach'], b['age_days']), (900, 7.1))

    def test_a_failed_read_is_kept_but_not_used(self):
        ids, now = self.live_posts()
        stats.run()                                                         # the fake raises: an error reading
        self.assertTrue(stats.readings(ids[0])[0]['data']['error'])
        self.assertIsNone(next(r for r in stats.export() if r['post'] == ids[0])['numbers'])

    def test_facts_kept_for_learning(self):
        proj = Path(clipkaro_project(self.tmp))
        shutil.copy(proj / 'edited' / '01-clip-1.mp4', proj / 'edited' / '01-clip-1-landscape.mp4')
        kit_ = {'postkit': 1, 'project': 'p', 'clips': [{'id': 1, 'file': 'edited/01-clip-1.mp4', 'title': 'T', 'clip_score': 7.5,
                'facts': {'kind': 'gameplay', 'scores': {'hook': 4.3}, 'pieces': 2}}]}
        (proj / 'post.json').write_text(json.dumps(kit_))
        bid = kit.import_kit(proj)
        c = db.one('SELECT * FROM clips WHERE batch_id=?', (bid,))
        self.assertEqual(json.loads(c['facts'])['scores']['hook'], 4.3)
        (proj / 'post.json').unlink()
        folder = kit.from_clipkaro(proj)                                     # no post.json: the folder itself
        self.assertTrue(all(not Path(x['file']).stem.endswith('-landscape') for x in folder['clips']))

    def test_platform_helpers(self):
        from postkaro.platforms import meta, youtube
        self.assertEqual(meta._num({'SHARE': 3, 'COMMENT': 2}), 5)
        self.assertIsNone(meta._num('x'))
        class E(Exception):
            content = b'YouTube Analytics API has not been used in project 804573963168 before ... ' \
                      b'https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=804573963168 then retry'
        p = youtube.analytics_problem(E())
        self.assertEqual(p['fix'], 'enable')
        self.assertTrue(p['link'].endswith('project=804573963168'))
        self.assertEqual(youtube.analytics_problem(Exception('insufficient authentication scopes'))['fix'], 'reconnect')


RETENTION = ['elapsedVideoTimeRatio', 'audienceWatchRatio', 'relativeRetentionPerformance', 'startedWatching',
             'stoppedWatching', 'totalSegmentImpressions']


def retention(rows):
    """YouTube's answer to the retention report, as it looks for real (30 Dec 2026)."""
    r = {'kind': 'youtubeAnalytics#resultTable', 'columnHeaders': [{'name': n} for n in RETENTION]}
    return r if rows is None else {**r, 'rows': rows}


class TestYouTubeCurve(unittest.TestCase):
    """0.21: YouTube's retention report -> the curve PostKaro keeps. No network: the request itself is a stand-in."""
    when = None
    ROWS = [[(i + 1) / 100, 1.31194 - i / 100, 0.6, 1200 if i == 0 else 0, 10, 1500 - 10 * i] for i in range(100)]

    def ask(self, answer):
        """curve() with a made-up answer (or an exception) -> (its result, what it asked YouTube for)."""
        from unittest import mock
        from postkaro.platforms import youtube
        asked = {}

        class Service:
            def reports(self):
                return self

            def query(self, **kw):
                asked.update(kw)
                return self

            def execute(self, num_retries=0):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        post = {'remote_id': 'VID', 'posted_at': '2026-12-20T03:00:00Z', 'when_utc': self.when}
        with mock.patch.object(youtube, '_creds', return_value=None), \
                mock.patch('googleapiclient.discovery.build', return_value=Service()):
            return youtube.YouTube().curve(post, {'account_id': 'UC1'}), asked

    def refused(self, status, reason, message):
        from googleapiclient.errors import HttpError
        body = {'error': {'code': status, 'message': message, 'errors': [{'reason': reason, 'message': message}]}}
        e = HttpError(type('Resp', (dict,), {'status': status, 'reason': message})(), json.dumps(body).encode())
        with self.assertRaises(PlatformError) as err:
            self.ask(e)
        return err.exception

    def test_a_hundred_points(self):
        c, asked = self.ask(retention(list(reversed(self.ROWS))))              # any order: kept from start to end
        self.assertEqual((c['points'], c['plays']), (100, 1200))
        self.assertEqual((c['at'][0], c['at'][-1]), (0.01, 1.0))
        self.assertEqual(c['watching'][0], 1.3119)                             # over 1: people went back
        self.assertEqual((c['relative'][5], c['stopped'][5], c['seen'][99]), (0.6, 10, 510))
        self.assertTrue(all(len(c[k]) == 100 for k in ('at', 'watching', 'relative', 'started', 'stopped', 'seen')))
        self.assertEqual((asked['dimensions'], asked['filters']), ('elapsedVideoTimeRatio', 'video==VID'))
        self.assertEqual(asked['startDate'], '2026-12-19')   # 03:00 UTC is still the 19th at YouTube (US Pacific days)

    def test_from_its_planned_time_when_seen_late(self):
        self.when = '2026-12-16T03:00:00Z'                   # the laptop was off: PostKaro saw it live 4 days later
        self.assertEqual(self.ask(retention([]))[1]['startDate'], '2026-12-15')

    def test_too_few_viewers_is_an_answer(self):
        for rows in ([], None):                                                # an empty list, or no 'rows' at all
            self.assertEqual(self.ask(retention(rows))[0], {'points': 0, 'note': 'not enough viewers yet'})

    def test_refused_in_plain_words(self):
        self.assertIn('Analytics API is off', str(self.refused(
            403, 'accessNotConfigured', 'YouTube Analytics API has not been used in project 1 before or it is disabled.')))
        self.assertIn('Reconnect', str(self.refused(403, 'insufficientPermissions', 'Insufficient Permission')))
        busy = self.refused(500, 'backendError', 'Internal error encountered.')
        self.assertTrue(busy.retry)
        self.assertIn('busy', str(busy))


class TestYouTubeWeek(unittest.TestCase):
    """0.21.1: the first 7 days start when YouTube made the video public, on YouTube's own (US Pacific) days."""

    def ask(self, published, posted):
        from unittest import mock
        from postkaro.platforms import youtube
        asked = {}

        class Service:
            """Stands in for both services: videos().list() and reports().query()."""
            def videos(self):
                return self

            def reports(self):
                return self

            def list(self, **kw):
                self.answer = {'items': [{'statistics': {'viewCount': '1041', 'likeCount': '9', 'commentCount': '1'},
                                          'snippet': {'publishedAt': published} if published else {}}]}
                return self

            def query(self, **kw):
                asked.update(kw)
                self.answer = {'columnHeaders': [{'name': 'views'}, {'name': 'engagedViews'}], 'rows': [[1040, 477]]}
                return self

            def execute(self, num_retries=0):
                return self.answer
        with mock.patch.object(youtube, '_creds', return_value=None), \
                mock.patch('googleapiclient.discovery.build', side_effect=lambda *a, **k: Service()):
            return youtube.YouTube().stats({'remote_id': 'VID', 'posted_at': posted}, {'account_id': 'UC1'}), asked

    def test_the_first_hours_count(self):
        d, asked = self.ask('2026-11-20T03:00:00Z', '2026-11-22T09:30:00Z')     # seen live 2 days late
        self.assertEqual((asked['startDate'], asked['endDate']), ('2026-11-19', '2026-11-26'))   # 7 PM on the 19th there
        self.assertEqual(d['week'], {'views': 1040, 'engaged_views': 477, 'days': 7.0, 'from': '2026-11-20T03:00:00Z'})
        self.assertEqual((d['views'], d['likes'], d['missing']), (1041, 9, []))

    def test_later_in_the_day_and_no_publish_time(self):
        self.assertEqual(self.ask('2026-11-20T16:00:00Z', '2026-11-20T16:00:20Z')[1]['startDate'], '2026-11-20')
        d, asked = self.ask(None, '2026-11-20T16:00:20Z')                       # YouTube didn't say: as PostKaro saw it
        self.assertEqual((asked['startDate'], d['week']['from']), ('2026-11-20', '2026-11-20T16:00:20Z'))

    def test_a_young_video(self):
        t = db.iso(db.now() - timedelta(days=2))
        self.assertEqual(self.ask(t, t)[0]['week']['days'], 2.0)


CURVE = {'points': 3, 'plays': 1500, 'at': [0.33, 0.67, 1.0], 'watching': [1.2, 0.6, 0.3], 'relative': [0.6, 0.5, 0.4],
         'started': [1500, 0, 0], 'stopped': [500, 400, 100], 'seen': [1800, 900, 450]}


class TestCurves(Base):
    """0.21: the curve of who is still watching, kept at 3, 7 and 28 days, only for YouTube videos over 3 minutes."""

    def setUp(self):
        super().setUp()
        self.connect_all()
        self.asked, self.answer = [], CURVE

        def curve(post, account):
            self.asked.append((post['id'], post['remote_id'], account['account_id']))
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer
        self.fakes['youtube'].curves, self.fakes['youtube'].curve = True, curve
        self.fakes['youtube'].numbers = {'views': 50, 'likes': 1, 'comments': 0, 'missing': []}

    def live(self, days, duration=1500.0, platform='youtube'):
        """A live post that went out `days` days ago."""
        n = db.one('SELECT COUNT(*) n FROM posts')['n'] + 1
        bid = db.run('INSERT INTO batches (kit, project, title) VALUES (?, ?, ?)', (f'/kit/{n}', f'video-{n}', 'T'))
        cid = db.run('INSERT INTO clips (batch_id, no, file, duration, title) VALUES (?, 1, ?, ?, ?)', (bid, f'{n}.mp4', duration, 'T'))
        return db.run("INSERT INTO posts (clip_id, platform, state, remote_id, posted_at) VALUES (?, ?, 'live', ?, ?)",
                      (cid, platform, f'V{n}', db.iso(db.now() - timedelta(days=days))))

    def due(self, later=0.0, **kw):
        return [p['id'] for p in stats.curves_due(db.now() + timedelta(days=later), **kw)]

    def test_only_long_youtube_videos_from_day_3(self):
        long_ = self.live(3.1)
        self.live(2.5)                                     # too young: YouTube has nothing yet
        self.live(4, duration=180.0)                       # a Short
        self.live(4, duration=None)                        # its length isn't known
        self.live(4, platform='facebook')                  # no curve there
        self.assertEqual(self.due(), [long_])
        self.assertEqual(self.due(everything=True), [long_])

    def test_days_3_7_and_28(self):
        pid = self.live(3.1)
        self.assertEqual(stats.run_curves(), 1)
        self.assertEqual(self.asked, [(pid, 'V1', 'UC1')])
        self.assertEqual(stats.curves(pid)[0]['data'], CURVE)
        self.assertEqual((self.due(), self.due(3.8), self.due(4)), ([], [], [pid]))        # next: day 7
        stats.read_curve(db.post(pid), db.now() + timedelta(days=4))
        self.assertEqual((self.due(4.1), self.due(20), self.due(25)), ([], [], [pid]))     # then day 28
        stats.read_curve(db.post(pid), db.now() + timedelta(days=25))
        self.assertEqual((self.due(26), self.due(40)), ([], []))                           # and never again

    def test_an_old_video_is_read_once(self):
        pid = self.live(100)
        self.assertEqual(self.due(), [pid])
        self.answer = PlatformError('YouTube is busy (500).', retry=True)
        stats.run_curves()
        self.assertEqual((self.due(), self.due(1)), ([], []))

    def test_too_few_viewers_counts_as_read(self):
        pid = self.live(3.1)
        self.answer = {'points': 0, 'note': 'not enough viewers yet'}
        stats.run_curves()
        self.assertEqual((self.due(1), self.due(4)), ([], [pid]))                          # asked again on day 7

    def test_a_failed_read_is_tried_again(self):
        pid = self.live(7.1)
        self.answer = PlatformError('YouTube is busy (500).', retry=True)
        stats.run_curves()
        self.assertEqual(stats.curves(pid)[0]['data'], {'error': 'YouTube is busy (500).'})
        self.assertEqual((self.due(0.4), self.due(0.6)), ([], [pid]))                      # not at once, but the same day
        self.answer = CURVE
        stats.read_curve(db.post(pid), db.now() + timedelta(days=0.6))
        self.assertEqual(self.due(2), [])

    def test_its_account_is_gone(self):
        pid = self.live(3.1)
        db.run("UPDATE posts SET account='GONE' WHERE id=?", (pid,))
        stats.run_curves()
        self.assertIn('not connected', stats.curves(pid)[0]['data']['error'])
        self.assertEqual(self.asked, [])                                                   # never asked with another login

    def command(self, *args):
        """run.py stats ... -> what it prints."""
        import contextlib
        import io
        from postkaro import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(['stats', *args])
        return out.getvalue()

    def test_handed_to_editkaro(self):
        old, young = self.live(7.1), self.live(1)
        self.answer = {'points': 0, 'note': 'not enough viewers yet'}
        stats.read_curve(db.post(old), db.now() - timedelta(days=4))                       # day 3: too few
        self.answer = CURVE
        said = self.command()                                                              # reads what is due
        self.assertIn('who kept watching: 3 points, from 1500 plays', said)
        self.assertIn('read who kept watching in 1 long video(s)', said)
        posts = {p['post']: p for p in json.loads(self.command('--json', '--curves'))['posts']}
        self.assertEqual([(c['points'], round(c['age_days'])) for c in posts[old]['curves']], [(0, 3), (3, 7)])
        self.assertEqual(posts[old]['curves'][1]['watching'], CURVE['watching'])
        self.assertEqual((posts[old]['project'], posts[old]['kit'], posts[old]['duration']), ('video-1', '/kit/1', 1500.0))
        self.assertEqual(posts[young]['curves'], [])
        plain = json.loads(self.command('--json'))['posts']                                # ClipKaro gets what it always got
        self.assertEqual(plain, [{k: v for k, v in p.items() if k != 'curves'} for p in posts.values()])

    def test_curves_only_with_json(self):
        with self.assertRaises(SystemExit):
            self.assertIn('--json', self.command('--curves'))
        self.assertEqual(self.asked, [])

    def test_a_curve_never_touches_the_numbers(self):
        pid = self.live(3.1)
        self.answer = PlatformError('no')
        self.assertEqual((stats.run(), stats.run_curves()), (1, 1))
        self.assertEqual(stats.numbers(stats.best(stats.readings(pid))['data'])['reach'], 50)
        self.assertEqual(stats.gaps(), [])


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestCatchUp(Base):
    """0.12: the missed posts go out one at a time, a gap apart, whenever the computer is on."""
    NOW = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)

    def missed_posts(self, platform='instagram', n=3):
        """n clips whose posts on `platform` missed their times (oldest first: #1, #2, ...)."""
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp, durations=tuple(5 + i for i in range(n))))
        ids = []
        for i in range(1, n + 1):
            p = db.one('SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.platform=? AND c.no=?',
                       (platform, i))
            db.update_post(p['id'], state='missed', when_utc=db.iso(self.NOW - timedelta(hours=10 - i)))
            ids.append(p['id'])
        return ids

    def tick(self, now):
        for f in self.fakes.values():
            f.now = now
        worker.tick(now)

    def states(self, ids):
        return [db.post(i)['state'] for i in ids]

    def test_one_at_a_time_a_gap_apart_then_off(self):
        ids, t = self.missed_posts(), self.NOW
        catchup.start(60, t)
        self.tick(t)
        self.assertEqual(self.states(ids), ['processing', 'missed', 'missed'])     # #1 first, alone
        self.tick(t + timedelta(seconds=20))
        self.assertEqual(self.states(ids), ['live', 'missed', 'missed'])
        v = catchup.view(t + timedelta(seconds=30))
        self.assertEqual((v['on'], v['left'], v['accounts'][0]['next']['no']), (True, 2, 2))
        self.tick(t + timedelta(minutes=30))
        self.assertEqual(self.states(ids)[1], 'missed')                            # not before the gap
        self.tick(t + timedelta(minutes=60))
        self.assertEqual(self.states(ids)[1], 'processing')
        self.tick(t + timedelta(minutes=60, seconds=20))
        self.tick(t + timedelta(minutes=120))
        self.tick(t + timedelta(minutes=120, seconds=20))
        self.assertEqual(self.states(ids), ['live', 'live', 'live'])
        uploads = [c[1] for c in self.fakes['instagram'].calls if c[0] == 'upload']
        self.assertEqual(uploads, ids)                                             # in their old order
        self.assertTrue(settings.load()['catchup']['on'])                          # the last one counts until done
        self.tick(t + timedelta(minutes=121))
        self.assertFalse(settings.load()['catchup']['on'])                         # caught up: off by itself

    def test_computer_off_then_on_sends_one_not_all(self):
        ids, t = self.missed_posts(), self.NOW
        catchup.start(60, t)
        self.tick(t)
        self.tick(t + timedelta(seconds=20))
        later = t + timedelta(hours=5)                                             # off for 5 hours
        self.tick(later)
        self.assertEqual(self.states(ids), ['live', 'processing', 'missed'])
        self.tick(later + timedelta(seconds=20))
        self.tick(later + timedelta(minutes=30))
        self.assertEqual(self.states(ids)[2], 'missed')                            # the gap counts from #2
        self.tick(later + timedelta(minutes=60))
        self.assertEqual(self.states(ids)[2], 'processing')

    def test_a_retrying_post_does_not_hold_up_the_next(self):
        """0.12.1: #1 keeps failing at Meta and retries on its own times; #2 still goes one gap later."""
        ids, t = self.missed_posts(), self.NOW
        ig, tries = self.fakes['instagram'], []
        plain = ig.upload

        def upload(post, account, progress):                                       # only #1 fails, 4 times
            if post['id'] == ids[0] and len(tries) < 4:
                tries.append(1)
                raise PlatformError("Meta's upload server", retry=True, patient=True)
            return plain(post, account, progress)
        ig.upload = upload
        catchup.start(15, t)
        self.tick(t)
        self.assertEqual(self.states(ids)[:2], ['scheduled', 'missed'])            # #1 tries again in 1 minute
        self.tick(t + timedelta(minutes=1))                                        # fails again (next: 2 minutes)
        self.tick(t + timedelta(minutes=15))                                       # #1 fails a 3rd time and
        self.assertEqual(self.states(ids)[:2], ['scheduled', 'processing'])        # #2 goes on time anyway
        self.assertEqual(db.post(ids[0])['attempts'], 3)
        v = catchup.view(t + timedelta(minutes=15, seconds=5))
        self.assertEqual([p['no'] for p in v['sending']], [1, 2])                  # both shown on the bar
        self.tick(t + timedelta(minutes=20))                                       # #1's 4th try fails too
        self.tick(t + timedelta(minutes=35))                                       # #1 goes through; #3 on time
        self.tick(t + timedelta(minutes=35, seconds=20))
        self.assertEqual(self.states(ids), ['live', 'live', 'live'])

    def test_the_first_goes_at_once_even_while_another_post_goes_out(self):
        ids, t = self.missed_posts(), self.NOW
        db.update_post(ids[2], state='scheduled', when_utc=None, next_try=db.iso(t + timedelta(minutes=30)),
                       error="Meta's upload server")                               # sent with Post now, retrying
        catchup.start(60, t)
        self.tick(t)
        self.assertEqual(self.states(ids)[0], 'processing')

    def test_keeps_the_gap_from_the_owners_own_posts(self):
        ids, t = self.missed_posts(), self.NOW
        db.update_post(ids[2], state='scheduled', when_utc=db.iso(t + timedelta(minutes=20)))   # its own time
        catchup.start(60, t)
        self.assertEqual(catchup.plan(t)[0]['at'], t + timedelta(minutes=80))
        self.tick(t)
        self.assertEqual(self.states(ids)[0], 'missed')
        self.tick(t + timedelta(minutes=80))
        self.assertEqual(self.states(ids)[0], 'processing')

    def test_a_recent_upload_is_published_without_uploading_again(self):
        ids, t = self.missed_posts(n=1), self.NOW
        db.update_post(ids[0], remote_id='R9', remote={'id': 'R9'}, prepared_at=db.iso(t - timedelta(hours=2)))
        catchup.start(60, t)
        self.tick(t)
        self.assertEqual(self.states(ids), ['live'])
        self.assertNotIn('upload', [c[0] for c in self.fakes['instagram'].calls])

    def test_youtube_and_facebook_get_times_at_once(self):
        ids, t = self.missed_posts('youtube', n=2), self.NOW
        catchup.start(60, t)
        a, b = db.post(ids[0]), db.post(ids[1])
        self.assertEqual((a['state'], a['when_utc']), ('scheduled', None))           # now
        self.assertEqual((b['state'], b['when_utc']), ('scheduled', db.iso(t + timedelta(minutes=60))))

    def test_pause_then_skip_all(self):
        ids, t = self.missed_posts(), self.NOW
        catchup.start(60, t)
        self.tick(t)
        catchup.pause()
        self.tick(t + timedelta(hours=2))
        self.assertEqual(self.states(ids), ['live', 'missed', 'missed'])           # #1 finished, no new one
        self.assertEqual(catchup.skip_all(), 2)
        self.assertEqual(self.states(ids), ['live', 'cancelled', 'cancelled'])
        self.assertFalse(settings.load()['catchup']['on'])

    def test_only_the_offered_gaps(self):
        with self.assertRaises(ValueError):
            catchup.start(5)


class TestPlanner(unittest.TestCase):
    def setUp(self):
        reset_db()

    def test_spread_over_even_gaps(self):
        """10 clips in 10 minutes: the first when Schedule is pressed, then one a minute; 100 in a day: 14 min 24 s."""
        now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
        times, gap = planner.spread(list(range(1, 11)), 10, now)
        self.assertEqual(gap, timedelta(minutes=1))
        self.assertIsNone(times[1])
        self.assertEqual([times[k] - now for k in (2, 3, 10)], [timedelta(minutes=m) for m in (1, 2, 9)])
        _, gap = planner.spread(list(range(100)), 24 * 60, now)
        self.assertEqual(gap, timedelta(minutes=14, seconds=24))

    def test_spread_over_too_short(self):
        with self.assertRaises(ValueError) as cm:
            planner.spread(list(range(200)), 10, datetime(2026, 11, 20, tzinfo=UTC))
        self.assertIn('at least 200 minutes', str(cm.exception))
        with self.assertRaises(ValueError):
            planner.spread([], 60, datetime(2026, 11, 20, tzinfo=UTC))

    def test_spread_over_from_a_start_time(self):
        """With a start time, #1 goes at it and the rest follow one gap apart; a start that has passed is refused."""
        now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
        start = now + timedelta(hours=5)
        times, gap = planner.spread([1, 2, 3], 30, now, start)
        self.assertEqual(gap, timedelta(minutes=10))
        self.assertEqual([times[k] for k in (1, 2, 3)], [start, start + timedelta(minutes=10), start + timedelta(minutes=20)])
        with self.assertRaises(ValueError) as cm:
            planner.spread([1, 2], 30, now, now - timedelta(minutes=1))
        self.assertIn('has passed', str(cm.exception))

    def test_one_every(self):
        """0.17 "One every": the gap is picked, not worked out; however many clips there are, they go that far
        apart. Without a start #1 goes when Schedule is pressed; with one, #1 at it. Under a minute is refused."""
        now = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
        times, gap = planner.spread(list(range(1, 6)), 0, now, every=60)
        self.assertEqual(gap, timedelta(hours=1))
        self.assertIsNone(times[1])
        self.assertEqual([times[k] - now for k in (2, 5)], [timedelta(hours=1), timedelta(hours=4)])
        start = now + timedelta(hours=2)
        times, _ = planner.spread([7, 8, 9], 0, now, start, every=90)
        self.assertEqual([times[k] for k in (7, 8, 9)], [start, start + timedelta(minutes=90), start + timedelta(minutes=180)])
        _, gap = planner.spread(list(range(200)), 10, now, every=1)       # "over" minutes are ignored when every is set
        self.assertEqual(gap, timedelta(minutes=1))
        for bad, why in ((0, 'how long to wait'), (-5, 'how long to wait'), (0.5, 'at least 1 minute')):
            with self.assertRaises(ValueError) as cm:
                planner.spread([1, 2], 0, now, every=bad)
            self.assertIn(why, str(cm.exception))

    def test_busiest_day(self):
        t0 = datetime(2026, 11, 20, tzinfo=UTC)
        every = lambda n, gap: [t0 + gap * k for k in range(n)]
        self.assertEqual(planner.busiest_day(every(100, timedelta(minutes=14, seconds=24))), 100)   # 100 in one day: fits
        self.assertEqual(planner.busiest_day(every(150, timedelta(minutes=14, seconds=24))), 101)   # more would pass 100
        self.assertEqual(planner.busiest_day(every(30, timedelta(hours=2))), 13)
        self.assertEqual(planner.busiest_day([]), 0)

    def test_spread_best_first(self):
        s = settings.load()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)       # 15:30 in India
        posts = [{'id': i, 'platform': 'youtube', 'score': sc, 'no': i} for i, sc in ((1, 5.0), (2, 7.0), (3, 6.0))]
        posts += [{'id': 10 + i, 'platform': 'instagram', 'score': 5.0, 'no': i} for i in (1, 2)]
        out = planner.plan(posts, s, now=now)
        ist = timezone(timedelta(hours=5, minutes=30))
        local = {k: v.astimezone(ist).strftime('%d %H:%M') for k, v in out.items()}
        self.assertEqual([local[2], local[3], local[1]], ['11 18:00', '12 18:00', '13 18:00'])
        self.assertEqual([local[11], local[12]], ['11 19:00', '12 19:00'])

    def test_taken_and_per_day(self):
        s = settings.load()
        s['per_day'] = 2
        now = datetime(2026, 11, 11, 13, 0, tzinfo=UTC)       # 18:30 IST: today's 18:00 has passed
        taken = {'youtube': [datetime(2026, 11, 11, 15, 30, tzinfo=UTC)]}     # 21:00 IST today is taken
        out = planner.plan([{'id': 1, 'platform': 'youtube', 'score': 1, 'no': 1},
                            {'id': 2, 'platform': 'youtube', 'score': 1, 'no': 2}], s, now=now, taken=taken)
        ist = timezone(timedelta(hours=5, minutes=30))
        self.assertEqual(sorted(v.astimezone(ist).strftime('%d %H:%M') for v in out.values()),
                         ['12 18:00', '12 21:00'])


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestPostingHours(unittest.TestCase):
    """0.19 posting hours: the clock stops outside them (made-up times, in India's time zone)."""
    IST = __import__('zoneinfo').ZoneInfo('Asia/Kolkata')

    def setUp(self):
        reset_db()
        self.h = planner.hours(self.s('09:00', '21:00'))

    def s(self, a, b, on=True):
        return {'timezone': 'Asia/Kolkata', 'times': {'youtube': ['18:00']}, 'per_day': 1,
                'posting_hours': {'on': on, 'from': a, 'to': b}}

    def at(self, day, hh, mm=0):                       # a time on the local clock, as UTC
        return datetime(2026, 12, day, hh, mm, tzinfo=self.IST).astimezone(UTC)

    def local(self, times):
        return {k: v and v.astimezone(self.IST).strftime('%d %H:%M') for k, v in times.items()}

    def test_the_owners_example(self):
        """His words: 9 AM to 9 PM, 6 clips over 3 days = 36 hours, one every 6 hours, 2 a day, none at night."""
        self.assertEqual((self.h.start, self.h.length, planner.day_minutes(self.h)), (540, 720, 720))
        times, gap = planner.spread(list(range(1, 7)), 3 * planner.day_minutes(self.h), self.at(20, 8),
                                    self.at(20, 9), h=self.h)
        self.assertEqual(gap, timedelta(hours=6))
        self.assertEqual(self.local(times), {1: '20 09:00', 2: '20 15:00', 3: '21 09:00', 4: '21 15:00',
                                             5: '22 09:00', 6: '22 15:00'})

    def test_night_moves_to_the_morning(self):
        """Pressing Schedule at night, or a start time at night: the first goes at the next 9:00, not at once. By
        day without a start, the first still goes when Schedule is pressed."""
        times, _ = planner.spread([1, 2, 3], 0, self.at(20, 23, 30), every=360, h=self.h)
        self.assertEqual(self.local(times), {1: '21 09:00', 2: '21 15:00', 3: '22 09:00'})
        times, _ = planner.spread([1, 2], 0, self.at(20, 12), self.at(20, 22), every=60, h=self.h)
        self.assertEqual(self.local(times), {1: '21 09:00', 2: '21 10:00'})
        times, _ = planner.spread([1, 2, 3], 0, self.at(20, 19), every=60, h=self.h)
        self.assertEqual(self.local(times), {1: None, 2: '20 20:00', 3: '21 09:00'})   # 21:00 is night: next morning

    def test_hours_and_days_count_posting_time(self):
        """One every 1 day = once each posting day, at the same time; hours count only the open hours."""
        now = self.at(20, 11)
        times, _ = planner.spread([1, 2, 3], 0, now, every=planner.day_minutes(self.h), h=self.h)
        self.assertEqual(self.local(times), {1: None, 2: '21 11:00', 3: '22 11:00'})
        times, gap = planner.spread([1, 2, 3, 4], 120, self.at(20, 20), h=self.h)       # 2 hours, 4 clips
        self.assertEqual(gap, timedelta(minutes=30))
        self.assertEqual(self.local(times), {1: None, 2: '20 20:30', 3: '21 09:00', 4: '21 09:30'})

    def test_hours_past_midnight(self):
        """10:00 to 01:00 is 15 hours a day, and 23:00 and 0:00 are inside."""
        h = planner.hours(self.s('10:00', '01:00'))
        self.assertEqual(h.length, 15 * 60)
        times, _ = planner.spread(list(range(1, 6)), 0, self.at(20, 22), every=60, h=h)
        self.assertEqual(self.local(times), {1: None, 2: '20 23:00', 3: '21 00:00', 4: '21 10:00', 5: '21 11:00'})
        times, _ = planner.spread([1], 0, self.at(21, 2), every=60, h=h)               # 2 AM: wait for 10:00
        self.assertEqual(self.local(times), {1: '21 10:00'})

    def test_off_or_wrong_means_every_hour_counts(self):
        """Off, the same start and end, or a time that isn't one: no posting hours, the times as in 0.18."""
        for s in (self.s('09:00', '21:00', on=False), self.s('09:00', '09:00'), self.s('9 AM', '21:00'),
                  {'timezone': 'UTC'}):
            self.assertIsNone(planner.hours(s), s)
        now = self.at(20, 23)
        times, gap = planner.spread([1, 2, 3], 3 * planner.day_minutes(None), now)
        self.assertEqual((gap, times), (timedelta(days=1), {1: None, 2: now + timedelta(days=1), 3: now + timedelta(days=2)}))

    def test_between_is_advance_backwards(self):
        """between() counts the posting time that advance() walks: from Sunday 11:00 to Monday 11:00 is 12 hours,
        a night is nothing, and advance by between lands on the same time."""
        self.assertEqual(planner.between(self.at(20, 11), self.at(21, 11), self.h), timedelta(hours=12))
        self.assertEqual(planner.between(self.at(20, 21), self.at(21, 9), self.h), timedelta(0))
        self.assertEqual(planner.between(self.at(21, 9), self.at(20, 9), self.h), timedelta(0))
        a = self.at(20, 10, 15)
        for b in (self.at(20, 18), self.at(22, 9, 1), self.at(25, 20, 59)):
            self.assertEqual(planner.advance(a, planner.between(a, b, self.h), self.h), b)

    def test_retry_and_resume_stay_inside(self):
        """Retry's One every waits for the morning at night; Resume's Move keeps the posting-time gaps, so posts
        that were 9:00 and 15:00 moved to 18:00 go at 18:00 and 12:00 the next day."""
        from postkaro import hold
        posts = [{'id': 1}, {'id': 2}]
        self.assertEqual(self.local(hold.every_times(posts, 60, None, self.at(20, 22), self.h)),
                         {1: '21 09:00', 2: '21 10:00'})
        self.assertEqual(self.local(hold.every_times(posts, 60, None, self.at(20, 12), self.h)), {1: None, 2: '20 13:00'})
        held = [{'id': 1, 'when_utc': db.iso(self.at(22, 9))}, {'id': 2, 'when_utc': db.iso(self.at(22, 15))}]
        self.assertEqual(self.local(hold.new_times(held, 'move', self.at(20, 18), self.at(20, 12), self.h)),
                         {1: '20 18:00', 2: '21 12:00'})
        self.assertEqual(self.local(hold.new_times(held, 'move', None, self.at(20, 23), self.h)),   # at night: morning
                         {1: '21 09:00', 2: '21 15:00'})
        self.assertEqual(self.local(hold.new_times(held, 'move', self.at(20, 18), self.at(20, 12))),  # off: as before
                         {1: '20 18:00', 2: '21 00:00'})

    def test_plan_for_me_adds_no_time_outside(self):
        """Plan for me's extra times (3 hours after the last) stop at the end; the usual times stay as typed."""
        s = {**self.s('09:00', '21:00'), 'per_day': 3}
        self.assertEqual(planner.day_times('youtube', s), [(18, 0)])                  # 21:00 is the end: not inside
        self.assertEqual(planner.day_times('youtube', {**s, 'times': {'youtube': ['12:00']}}), [(12, 0), (15, 0), (18, 0)])
        self.assertEqual(planner.day_times('youtube', {**s, 'times': {'youtube': ['22:30']}}), [(22, 30)])  # his own time
        off = {**s, 'posting_hours': {'on': False}}
        self.assertEqual(planner.day_times('youtube', off), [(18, 0), (21, 0)])


class TestWorker(Base):
    def schedule(self, platform, when, clip_no=1):
        proj = clipkaro_project(self.tmp) if not db.one('SELECT id FROM batches') else None
        if proj:
            kit.import_kit(proj)
        p = db.one('SELECT p.id FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.platform=? AND c.no=?',
                   (platform, clip_no))
        db.update_post(p['id'], state='scheduled', when_utc=db.iso(when) if when else None)
        return p['id']

    def tick(self, now):
        for f in self.fakes.values():
            f.now = now
        worker.tick(now)

    def test_youtube_like_scheduled(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', now + timedelta(hours=3))
        self.tick(now)
        self.assertEqual(db.post(pid)['state'], 'processing')
        self.assertEqual(self.fakes['youtube'].calls[0][0], 'upload')
        self.assertEqual(self.fakes['youtube'].calls[0][2], now + timedelta(hours=3))   # the time goes along
        self.tick(now + timedelta(minutes=1))
        self.assertEqual(db.post(pid)['state'], 'waiting')
        self.tick(now + timedelta(hours=2))
        self.assertEqual(db.post(pid)['state'], 'waiting')
        self.tick(now + timedelta(hours=3, minutes=1))
        p = db.post(pid)
        self.assertEqual((p['state'], p['url']), ('live', 'https://example/R%d' % pid))

    def test_post_now(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('facebook', None)
        self.tick(now)
        self.tick(now + timedelta(seconds=20))
        self.assertEqual(db.post(pid)['state'], 'live')

    def test_instagram_like_waits_then_publishes(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        when = now + timedelta(hours=30)
        pid = self.schedule('instagram', when)
        self.tick(now)
        self.assertEqual(db.post(pid)['state'], 'scheduled')          # more than 23 h ahead: not yet
        self.assertEqual(self.fakes['instagram'].calls, [])
        self.tick(now + timedelta(hours=8))                           # 22 h before: upload
        self.tick(now + timedelta(hours=8, minutes=1))
        self.assertEqual(db.post(pid)['state'], 'waiting')
        self.tick(when - timedelta(minutes=1))
        self.assertEqual(db.post(pid)['state'], 'waiting')
        self.tick(when + timedelta(seconds=30))
        p = db.post(pid)
        self.assertEqual((p['state'], p['url']), ('live', f'https://example/ig/R{pid}'))
        self.assertIn(('publish', pid), self.fakes['instagram'].calls)

    def test_laptop_off_ask_or_post(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('instagram', now - timedelta(hours=2))
        self.tick(now)
        self.assertEqual(db.post(pid)['state'], 'missed')
        settings.save({'late': 'post'})
        db.update_post(pid, state='scheduled')
        self.tick(now)
        self.tick(now + timedelta(seconds=20))
        self.assertEqual(db.post(pid)['state'], 'live')

    def test_retry_then_fail(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', now + timedelta(hours=5))
        yt = self.fakes['youtube']
        yt.fail_upload = [PlatformError('net down', retry=True) for _ in range(4)]
        t = now
        for n in range(1, 4):
            self.tick(t)
            p = db.post(pid)
            self.assertEqual((p['state'], p['attempts']), ('scheduled', n))
            self.tick(t + timedelta(seconds=30))                     # too early for the next try
            self.assertEqual(db.post(pid)['attempts'], n)
            t = db.parse(p['next_try'])
        self.tick(t)
        p = db.post(pid)
        self.assertEqual(p['state'], 'failed')
        self.assertIn('net down', p['error'])

    def test_picked_account_is_used(self):
        """A post can go to another channel than the default; every step then uses that channel."""
        self.connect_all()
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', now + timedelta(hours=3))
        db.update_post(pid, account='UC2')
        self.tick(now)
        self.tick(now + timedelta(minutes=1))
        self.assertEqual(self.fakes['youtube'].used, [('upload', 'UC2'), ('poll', 'UC2')])

    def test_default_account_is_kept_after_upload(self):
        """No pick: the default at upload time is recorded, and a later change of default does not move it."""
        self.connect_all()
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', now + timedelta(hours=3))
        self.tick(now)
        self.assertEqual(db.post(pid)['account'], 'UC1')
        db.save_account('youtube', 'UC2', 'Second Channel', active=True)     # the default changes
        self.tick(now + timedelta(minutes=1))
        self.assertEqual(self.fakes['youtube'].used, [('upload', 'UC1'), ('poll', 'UC1')])

    def test_picked_account_gone(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', now + timedelta(hours=3))
        db.update_post(pid, account='UC9')
        self.tick(now)
        p = db.post(pid)
        self.assertEqual(p['state'], 'failed')
        self.assertIn('no longer connected', p['error'])
        self.assertEqual(self.fakes['youtube'].used, [])            # never sent to the default instead

    def test_platform_fault_waits_longer_and_says_when(self):
        """A fault on the platform's side (patient) gets more tries, further apart, and the post says when."""
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('instagram', now + timedelta(hours=5))
        self.fakes['instagram'].fail_upload = [PlatformError('Meta error 1363008.', retry=True, patient=True)
                                               for _ in range(len(worker.RETRY_PATIENT) + 1)]
        t = now
        for n in range(1, len(worker.RETRY_PATIENT) + 1):
            self.tick(t)
            p = db.post(pid)
            self.assertEqual((p['state'], p['attempts']), ('scheduled', n))
            self.assertEqual(db.parse(p['next_try']) - t, worker.RETRY_PATIENT[n - 1])
            self.assertIn('PostKaro tries again at', p['error'])
            t = db.parse(p['next_try'])
        self.tick(t)
        self.assertEqual(db.post(pid)['state'], 'failed')

    def test_login_broken(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', None)
        self.fakes['youtube'].login_broken = True
        self.tick(now)
        p = db.post(pid)
        self.assertEqual(p['state'], 'failed')
        self.assertIn('Reconnect', p['error'])
        self.assertEqual(db.active_account('youtube')['status'], 'broken')

    def test_not_connected(self):
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        pid = self.schedule('youtube', None)
        self.tick(now)
        self.assertIn('not connected', db.post(pid)['error'])

    def test_expiry_warning(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        db.run("UPDATE accounts SET expires=?, checked=NULL WHERE platform='instagram'",
               (db.iso(now + timedelta(days=5)),))
        worker.health(now)
        a = db.active_account('instagram')
        self.assertEqual(a['status'], 'warn')
        self.assertIn('reconnect', a['problem'])
        self.assertEqual(a['extra']['warned'], 7)
        self.fakes['instagram'].login_broken = True
        worker.health(now, force=True)
        self.assertEqual(db.active_account('instagram')['status'], 'broken')


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestServer(Base):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient
        from postkaro import server
        self.server = server
        self.port = paths.app_info()['port']
        self.key = paths.app_info()['key']
        self.c = TestClient(server.make_app(), base_url=f'http://127.0.0.1:{self.port}')
        self.h = {'X-PostKaro': self.key}

    def test_access_rules(self):
        r = self.c.get('/api/state')
        self.assertEqual(r.status_code, 401)
        bad = self.c.get('/api/state', headers={'host': 'evil.example:8765'})
        self.assertEqual(bad.status_code, 403)
        r = self.c.get(f'/?k={self.key}', follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertIn('pk=', r.headers['set-cookie'])
        self.assertIn('samesite=strict', r.headers['set-cookie'].lower())
        self.c.cookies.set('pk', self.key)
        self.assertEqual(self.c.get('/api/state').status_code, 200)
        page = self.c.get('/')
        self.assertIn(self.key, page.text)                         # the page carries the key for its calls
        self.assertIn(f'app.js?v={self.server.asset_version()}', page.text)   # a changed file gets a new address
        self.assertEqual(self.c.post('/api/import', json={'path': 'x'}).status_code, 401)    # no header
        r = self.c.post('/api/import', json={'path': 'x'}, headers={**self.h, 'Origin': 'https://evil.example'})
        self.assertEqual(r.status_code, 401)
        r = self.c.post('/api/import', json={'path': 'x'}, headers={**self.h, 'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(r.status_code, 401)

    def test_flow(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        proj = clipkaro_project(self.tmp)
        r = self.c.post('/api/import', json={'path': str(proj)}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        bid = r.json()['id']
        b = self.c.get(f'/api/batch/{bid}').json()
        self.assertEqual(len(b['clips']), 2)
        self.assertFalse(b['own'])
        self.assertTrue(any('Honesty note' in w for w in b['clips'][1]['warnings']))
        ig = b['clips'][0]['posts']['instagram']
        r = self.c.patch(f"/api/post/{ig['id']}", json={'body': '#a #b #c #d #e #f'}, headers=self.h)
        self.assertTrue(any('6 hashtags' in e for e in r.json()['errors']))
        b = self.c.post(f'/api/batch/{bid}/plan', json={}, headers=self.h).json()
        whens = [p['when'] for c in b['clips'] for p in c['posts'].values() if p['enabled']]
        self.assertTrue(all(whens))
        r = self.c.post('/api/schedule', json={'batch': bid}, headers=self.h).json()
        self.assertEqual(r['scheduled'], 4)                       # 5 ticked, the 6-hashtag caption is skipped
        self.assertEqual(r['skipped'][0]['platform'], 'instagram')
        q = self.c.get('/api/queue').json()
        self.assertEqual(len(q), 4)
        yt = b['clips'][0]['posts']['youtube']
        r = self.c.post(f"/api/post/{yt['id']}/cancel", json={}, headers=self.h)
        self.assertEqual(r.json()['state'], 'cancelled')
        r = self.c.post(f"/api/post/{yt['id']}/draft", json={}, headers=self.h)
        self.assertEqual(r.json()['state'], 'draft')
        # media with a Range request (the video player needs it)
        cid = b['clips'][0]['id']
        r = self.c.get(f'/media/clip/{cid}', headers={'Range': 'bytes=0-99'})
        self.assertEqual(r.status_code, 206)
        self.assertEqual(len(r.content), 100)

    def test_posted_counts_cover_every_post(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        ids = [r['id'] for r in db.rows('SELECT id FROM posts ORDER BY id')]
        for pid, st in zip(ids, ('live', 'live', 'failed', 'cancelled')):
            db.update_post(pid, state=st)
        r = self.c.get('/api/posted?limit=1').json()              # one shown, the counts still cover all four
        self.assertEqual(len(r['posts']), 1)
        self.assertEqual(r['counts'], {'live': 2, 'failed': 1, 'cancelled': 1})
        self.assertEqual(r['total'], 4)
        f = self.c.get('/api/posted?show=failed').json()
        self.assertEqual([p['state'] for p in f['posts']], ['failed'])
        self.assertEqual(f['total'], 1)
        self.assertEqual(self.c.get('/api/posted?show=nope').status_code, 400)
        self.assertEqual(self.c.get('/api/posted?limit=x').status_code, 400)

    def test_catchup_endpoints(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        pid = db.one("SELECT id FROM posts WHERE platform='instagram'")['id']
        db.update_post(pid, state='missed', when_utc=db.iso(db.now() - timedelta(hours=3)))
        self.assertEqual(self.c.post('/api/catchup', json={'gap_min': 7}, headers=self.h).status_code, 400)
        v = self.c.post('/api/catchup', json={'gap_min': 30}, headers=self.h).json()
        self.assertEqual((v['on'], v['gap_min'], v['missed']), (True, 30, 1))
        self.assertTrue(self.c.get('/api/state').json()['catchup']['on'])
        self.assertFalse(self.c.post('/api/catchup/pause', json={}, headers=self.h).json()['on'])
        r = self.c.post('/api/catchup/skip', json={}, headers=self.h).json()
        self.assertEqual((r['skipped'], r['missed']), (1, 0))
        self.assertEqual(db.post(pid)['state'], 'cancelled')

    def test_edit_after_upload_reuploads(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        pid = db.one("SELECT id FROM posts WHERE platform='facebook'")['id']
        db.update_post(pid, state='waiting', remote_id='R9', when_utc=db.iso(db.now() + timedelta(days=1)))
        self.fakes['facebook'].updatable = False
        r = self.c.patch(f'/api/post/{pid}', json={'body': 'new words'}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        p = db.post(pid)
        self.assertEqual((p['state'], p['remote_id'], p['body']), ('scheduled', None, 'new words'))
        self.assertIn(('cancel', pid), self.fakes['facebook'].calls)

    def test_spread_over_fills_even_times(self):
        """2 clips over 10 minutes: clip 1 has no time (goes when Schedule is pressed), clip 2 five minutes on,
        on every ticked platform; a clip with all platforms off is left out; nothing is scheduled yet."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        before = db.now()
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 10}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()['clips'], r.json()['gap'], r.json()['warnings']), (2, 300.0, []))
        rows = db.rows('SELECT p.when_utc, p.state, c.no FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.enabled=1')
        self.assertTrue(all(x['state'] == 'draft' for x in rows))
        self.assertTrue(all(x['when_utc'] is None for x in rows if x['no'] == 1))
        self.assertTrue(any(x['no'] == 2 for x in rows))
        for x in (x for x in rows if x['no'] == 2):
            self.assertAlmostEqual((db.parse(x['when_utc']) - before).total_seconds(), 300, delta=5)
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 1}, headers=self.h)
        self.assertEqual(r.status_code, 400)                          # 2 clips need at least 2 minutes

    def test_spread_over_from_a_start_time(self):
        """A start time: #1 at it, #2 one gap later; one that has passed is refused; the page learns the last
        post already on its way (from any video), to start the next spread after it."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        self.assertIsNone(self.c.get(f'/api/batch/{bid}', headers=self.h).json()['last_post'])
        start = settings.to_local(db.now() + timedelta(hours=3))
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 60, 'start': start}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['first'], start)
        first = settings.from_local(start)
        rows = db.rows('SELECT p.when_utc, c.no FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.enabled=1')
        self.assertEqual({x['no'] for x in rows}, {1, 2})
        for x in rows:
            self.assertEqual(db.parse(x['when_utc']), first + timedelta(minutes=30) * (x['no'] - 1))
        past = settings.to_local(db.now() - timedelta(minutes=5))
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 60, 'start': past}, headers=self.h)
        self.assertEqual(r.status_code, 400)
        self.assertIn('has passed', r.json()['error'])
        db.run("UPDATE posts SET state='scheduled' WHERE enabled=1")      # scheduled: now the posts to start after
        lp = self.c.get(f'/api/batch/{bid}', headers=self.h).json()['last_post']
        self.assertEqual((lp['when'], lp['no']), (settings.to_local(first + timedelta(minutes=30)), 2))

    def test_last_post_is_per_youtube_channel(self):
        """0.20.2: "After my last post" goes by the YouTube channel the clips go to: each channel answers its own
        latest YouTube post. Instagram and Facebook posts don't count, nor do drafts, held posts and past times; a
        post with no channel of its own counts for the default one; a channel with nothing scheduled isn't there."""
        self.c.cookies.set('pk', self.key)
        db.save_account('youtube', 'UC_FILMS', 'Film Talk')
        db.save_account('instagram', 'IG1', 'myhandle')
        db.save_account('youtube', 'UC_GAMES', 'Game Talk')                 # the newest one is the default
        kit.import_kit(clipkaro_project(self.tmp, durations=(5, 5, 5)))
        bid = db.one('SELECT id FROM batches')['id']
        view = lambda: self.c.get(f'/api/batch/{bid}', headers=self.h).json()      # noqa: E731
        post = {(r['platform'], r['no']): r['id'] for r in db.rows(
            'SELECT p.id, p.platform, c.no FROM posts p JOIN clips c ON c.id=p.clip_id')}
        self.assertEqual(view()['last_posts'], {})
        at = lambda h: db.now() + timedelta(hours=h)                                # noqa: E731
        db.update_post(post['youtube', 1], account='UC_GAMES', state='scheduled', when_utc=db.iso(at(5)))
        late = at(90)
        db.update_post(post['youtube', 2], account='', state='scheduled', when_utc=db.iso(late))   # the default: Game Talk
        db.update_post(post['instagram', 3], state='scheduled', when_utc=db.iso(at(200)))
        db.update_post(post['youtube', 3], account='UC_FILMS', state='draft', when_utc=db.iso(at(300)))
        r = view()
        self.assertEqual(r['last_posts'], {'UC_GAMES': {'when': settings.to_local(late), 'no': 2, 'video': 'My long video'}})
        self.assertEqual((r['last_post']['platform'], r['last_post']['no']), ('instagram', 3))      # the last anywhere
        soon = at(7)
        db.update_post(post['youtube', 3], state='scheduled', when_utc=db.iso(soon))
        self.assertEqual({k: v['when'] for k, v in view()['last_posts'].items()},
                         {'UC_GAMES': settings.to_local(late), 'UC_FILMS': settings.to_local(soon)})
        db.update_post(post['youtube', 3], state='held')
        db.update_post(post['youtube', 2], when_utc=db.iso(at(-1)))
        self.assertEqual({k: v['no'] for k, v in view()['last_posts'].items()}, {'UC_GAMES': 1})

    def test_one_every_fills_times(self):
        """0.17 "One every": {every: minutes} puts the clips that far apart and answers the first and last time;
        a gap that isn't a number, or under a minute, is refused and changes nothing."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        start = settings.to_local(db.now() + timedelta(hours=2))
        r = self.c.post(f'/api/batch/{bid}/spread', json={'every': 120, 'start': start}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        first = settings.from_local(start)
        self.assertEqual((r.json()['clips'], r.json()['gap'], r.json()['first'], r.json()['last']),
                         (2, 7200.0, start, settings.to_local(first + timedelta(hours=2))))
        rows = db.rows('SELECT p.when_utc, c.no FROM posts p JOIN clips c ON c.id=p.clip_id WHERE p.enabled=1')
        for x in rows:
            self.assertEqual(db.parse(x['when_utc']), first + timedelta(hours=2) * (x['no'] - 1))
        r = self.c.post(f'/api/batch/{bid}/spread', json={'every': 60}, headers=self.h)    # no start: #1 at Schedule
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()['first'])
        self.assertIsNotNone(r.json()['last'])
        kept = db.rows('SELECT id, when_utc FROM posts ORDER BY id')
        for bad in ('soon', 0.5, 0):
            r = self.c.post(f'/api/batch/{bid}/spread', json={'every': bad}, headers=self.h)
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(db.rows('SELECT id, when_utc FROM posts ORDER BY id'), kept)

    def test_spread_days_inside_posting_hours(self):
        """0.19: with posting hours on (Accounts), {days} counts a day as one stretch of them: 2 clips over 1 day
        from 9:00 go at 9:00 and 15:00, one every day goes at 9:00 the next day; the answer names the hours.
        Off, a day is 24 hours again."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        r = self.c.put('/api/settings', json={'posting_hours': {'on': True, 'from': '9:00', 'to': '21:00'}}, headers=self.h)
        self.assertEqual((r.status_code, r.json()['posting_hours']), (200, {'on': True, 'from': '09:00', 'to': '21:00'}))
        day = (db.now().astimezone(settings.tz()) + timedelta(days=1)).date().isoformat()
        nine = settings.from_local(f'{day}T09:00')

        def times():
            return sorted({db.parse(x['when_utc']) - nine for x in db.rows('SELECT when_utc FROM posts WHERE enabled=1')})
        r = self.c.post(f'/api/batch/{bid}/spread', json={'days': 1, 'start': f'{day}T09:00'}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()['gap'], r.json()['first'], r.json()['last'], r.json()['hours']),
                         (6 * 3600.0, f'{day}T09:00', f'{day}T15:00', {'from': '09:00', 'to': '21:00'}))
        self.assertEqual(times(), [timedelta(0), timedelta(hours=6)])
        r = self.c.post(f'/api/batch/{bid}/spread', json={'every_days': 1, 'start': f'{day}T09:00'}, headers=self.h)
        self.assertEqual(times(), [timedelta(0), timedelta(days=1)])
        r = self.c.post(f'/api/batch/{bid}/spread', json={'every_days': 'soon'}, headers=self.h)
        self.assertEqual(r.status_code, 400)
        self.c.put('/api/settings', json={'posting_hours': {'on': False}}, headers=self.h)
        r = self.c.post(f'/api/batch/{bid}/spread', json={'days': 1, 'start': f'{day}T09:00'}, headers=self.h)
        self.assertEqual((r.json()['gap'], r.json()['hours']), (12 * 3600.0, None))
        self.assertEqual(times(), [timedelta(0), timedelta(hours=12)])

    def test_posting_hours_setting_is_checked(self):
        """Times that aren't times, or the same start and end, are refused and nothing is saved; an end before the
        start (past midnight) is fine."""
        self.c.cookies.set('pk', self.key)
        for bad in ({'from': '9 AM', 'to': '21:00'}, {'from': '25:00', 'to': '21:00'}, {'from': '10:00', 'to': '10:00'}):
            r = self.c.put('/api/settings', json={'posting_hours': {'on': True, **bad}}, headers=self.h)
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(settings.load()['posting_hours'], {'on': False, 'from': '09:00', 'to': '21:00'})
        r = self.c.put('/api/settings', json={'posting_hours': {'on': True, 'from': '10:00', 'to': '01:00'}}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(planner.hours(settings.load()).length, 15 * 60)

    def test_youtube_categories_setting_is_checked(self):
        """0.20: a category for each YouTube channel: digits are kept, '' means the default, anything else is
        dropped; a channel left out of a later save keeps its category; a default that is not a category is refused."""
        self.c.cookies.set('pk', self.key)
        r = self.c.put('/api/settings', json={'youtube_categories': {'UC1': '20', 'UC2': '', 'UC3': 'Gaming',
                                                                     'UC4': True, 'UC5': None, 'UC6': 27}}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['youtube_categories'], {'UC1': '20', 'UC2': '', 'UC6': '27'})
        r = self.c.put('/api/settings', json={'youtube_categories': {'UC2': '23'}}, headers=self.h)
        self.assertEqual(settings.load()['youtube_categories'], {'UC1': '20', 'UC2': '23', 'UC6': '27'})
        r = self.c.put('/api/settings', json={'youtube_categories': 'Gaming'}, headers=self.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(settings.load()['youtube_categories'], {'UC1': '20', 'UC2': '23', 'UC6': '27'})
        r = self.c.put('/api/settings', json={'youtube_category': 'Gaming'}, headers=self.h)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(settings.load()['youtube_category'], '24')

    def test_spread_counts_instagram_posts_of_other_videos(self):
        """Instagram's 100 a day counts the posts already on their way to the same account, from other videos too;
        posts to another account don't count."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        for k in range(100):                                           # another video: 100 Instagram posts today
            db.run("INSERT INTO posts (clip_id, platform, state, when_utc) VALUES (?, 'instagram', 'scheduled', ?)",
                   (9000 + k, db.iso(db.now() + timedelta(minutes=10 * (k + 1)))))
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 60}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        warn = [w for w in r.json()['warnings'] if 'Instagram' in w]
        self.assertEqual(len(warn), 1, r.json()['warnings'])
        self.assertIn('on myhandle', warn[0])
        self.assertIn('already scheduled', warn[0])
        db.save_account('instagram', 'IG2', 'other', extra={'meta_user': 'U1'}, active=False)
        db.run("UPDATE posts SET account='IG2' WHERE clip_id >= 9000")
        r = self.c.post(f'/api/batch/{bid}/spread', json={'minutes': 60}, headers=self.h)
        self.assertEqual([w for w in r.json()['warnings'] if 'Instagram' in w], [])

    def test_platform_switch_for_every_clip(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        done = db.one("SELECT id FROM posts WHERE platform='facebook'")['id']
        db.update_post(done, state='scheduled')                       # already scheduled: left alone
        r = self.c.post(f'/api/batch/{bid}/platform', json={'platform': 'facebook', 'enabled': False}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        fb = db.rows("SELECT id, enabled FROM posts WHERE platform='facebook'")
        self.assertEqual({x['id']: x['enabled'] for x in fb if x['id'] != done}, {x['id']: 0 for x in fb if x['id'] != done})
        self.assertEqual(db.post(done)['enabled'], 1)
        self.assertTrue(all(x['enabled'] == 1 for x in db.rows("SELECT enabled FROM posts WHERE platform='youtube'")))
        self.c.post(f'/api/batch/{bid}/platform', json={'platform': 'facebook', 'enabled': True}, headers=self.h)
        self.assertTrue(all(x['enabled'] == 1 for x in db.rows("SELECT enabled FROM posts WHERE platform='facebook'")))
        self.assertEqual(self.c.post(f'/api/batch/{bid}/platform', json={'platform': 'tiktok', 'enabled': True},
                                     headers=self.h).status_code, 400)

    def test_account_for_every_clip(self):
        """0.13: one account for one platform on every draft clip; scheduled posts and removed clips are left as
        they are; the default account is saved as '' (it follows the default)."""
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        kit.import_kit(clipkaro_project(self.tmp))
        bid = db.one('SELECT id FROM batches')['id']
        c1, c2 = [c['id'] for c in db.rows('SELECT id FROM clips ORDER BY no')]
        sched = db.one("SELECT id FROM posts WHERE platform='youtube' AND clip_id=?", (c1,))['id']
        db.update_post(sched, state='scheduled')                      # already scheduled: left alone
        r = self.c.post(f'/api/batch/{bid}/account', json={'platform': 'youtube', 'account': 'UC2'}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['clips'][1]['posts']['youtube']['account'], 'UC2')
        self.assertIsNone(db.post(sched)['account'])
        self.assertTrue(all(not p['account'] for p in db.rows("SELECT account FROM posts WHERE platform!='youtube'")))
        db.run('UPDATE clips SET removed=1 WHERE id=?', (c2,))           # a removed clip keeps its account
        self.c.post(f'/api/batch/{bid}/account', json={'platform': 'youtube', 'account': 'UC1'}, headers=self.h)
        self.assertEqual(db.one("SELECT account FROM posts WHERE platform='youtube' AND clip_id=?", (c2,))['account'], 'UC2')
        db.run('UPDATE clips SET removed=0 WHERE id=?', (c2,))
        self.c.post(f'/api/batch/{bid}/account', json={'platform': 'youtube', 'account': 'UC1'}, headers=self.h)
        self.assertIsNone(db.one("SELECT account FROM posts WHERE platform='youtube' AND clip_id=?", (c2,))['account'])
        for body, code in (({'platform': 'youtube', 'account': 'UC9'}, 400), ({'platform': 'youtube', 'account': ''}, 400),
                           ({'platform': 'tiktok', 'account': 'UC1'}, 400)):
            self.assertEqual(self.c.post(f'/api/batch/{bid}/account', json=body, headers=self.h).status_code, code, body)
        self.assertEqual(self.c.post('/api/batch/999/account', json={'platform': 'youtube', 'account': 'UC1'},
                                     headers=self.h).status_code, 404)
        self.assertEqual(self.c.get(f'/api/batch/{bid}', headers=self.h).json()['auto'],
                         {'by': 'channel', 'word': 'Some Podcast', 'youtube': None, 'instagram': None, 'facebook': None})

    def test_post_now_ignores_the_set_time(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        yt = db.one("SELECT id FROM posts WHERE platform='youtube'")['id']
        fb = db.one("SELECT id FROM posts WHERE platform='facebook'")['id']
        db.update_post(yt, when_utc=db.iso(db.now() + timedelta(hours=5)))
        db.update_post(fb, enabled=0)                                   # not ticked: stays a draft
        r = self.c.post('/api/schedule', json={'ids': [yt, fb], 'now': True}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()['scheduled'], r.json()['now']), (1, 1))
        p = db.post(yt)
        self.assertEqual((p['state'], p['when_utc']), ('scheduled', None))
        self.assertEqual(db.post(fb)['state'], 'draft')

    def test_pick_account_for_a_post(self):
        self.c.cookies.set('pk', self.key)
        self.connect_all()
        db.save_account('youtube', 'UC2', 'Second Channel', active=False)
        kit.import_kit(clipkaro_project(self.tmp))
        pid = db.one("SELECT id FROM posts WHERE platform='youtube'")['id']
        r = self.c.patch(f'/api/post/{pid}', json={'account': 'UC9'}, headers=self.h)
        self.assertEqual(r.status_code, 400)                          # not a connected account
        r = self.c.patch(f'/api/post/{pid}', json={'account': 'UC2'}, headers=self.h)
        self.assertEqual((r.status_code, r.json()['account']), (200, 'UC2'))
        r = self.c.patch(f'/api/post/{pid}', json={'account': ''}, headers=self.h)
        self.assertEqual(r.json()['account'], '')                      # back to following the default
        db.update_post(pid, state='scheduled')
        r = self.c.patch(f'/api/post/{pid}', json={'account': 'UC2'}, headers=self.h)
        self.assertEqual(r.status_code, 400)                          # only while it is a draft

    def test_settings_and_apps(self):
        self.c.cookies.set('pk', self.key)
        r = self.c.put('/api/settings', json={'timezone': 'Not/AZone'}, headers=self.h)
        self.assertEqual(r.status_code, 400)
        settings.save({'timezone': 'Asia/Kolkata'})
        r = self.c.post('/api/apps/google', json={'client': '{"web": {"client_id": "a", "client_secret": "b"}}'},
                        headers=self.h)
        self.assertIn('Desktop app', r.json()['error'])
        r = self.c.post('/api/apps/google', json={'client': {'installed': {'client_id': 'a', 'client_secret': 'b'}}},
                        headers=self.h)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(vault.get('app:google')['client_id'], 'a')
        self.assertTrue(self.c.get('/api/state').json()['apps']['google'])
        self.assertNotIn('"b"', self.c.get('/api/state').text)    # secrets never go to the page

    def test_full_video_switches(self):
        """0.14: one "Full video" switch per platform, saved from the Accounts page."""
        self.c.cookies.set('pk', self.key)
        s = self.c.put('/api/settings', json={'facebook_full_video_line': False}, headers=self.h).json()
        self.assertEqual((s['facebook_full_video_line'], s['youtube_full_video_line'], s['instagram_full_video_line']),
                         (False, True, True))


def make_png(path):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=90x160', '-frames:v', '1', str(path)],
                   check=True)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
class TestCovers(Base):
    def setUp(self):
        super().setUp()
        self.bid = kit.import_kit(clipkaro_project(self.tmp))
        self.cid = db.one('SELECT id FROM clips WHERE no=1')['id']

    def clip(self):
        return db.one('SELECT * FROM clips WHERE id=?', (self.cid,))

    def test_frame_and_image(self):
        covers.from_frame(self.cid, 2.5)
        c = self.clip()
        self.assertEqual((c['cover_kind'], c['cover_ms']), ('frame', 2500))
        self.assertTrue(Path(c['cover']).exists())
        self.assertIn('YouTube, Instagram and Facebook', covers.describe(c))
        old = c['cover']
        png = Path(self.tmp) / 'cover.png'
        make_png(png)
        covers.from_image(self.cid, png.read_bytes())
        c = self.clip()
        self.assertEqual((c['cover_kind'], c['cover_ms']), ('image', None))
        self.assertFalse(Path(old).exists())                       # the old file is gone
        self.assertTrue(Path(c['cover']).read_bytes().startswith(b'\xff\xd8\xff'))   # stored as JPEG
        self.assertIn('Instagram can only use a frame', covers.describe(c))
        with self.assertRaises(covers.CoverError):
            covers.from_image(self.cid, b'not an image at all')
        covers.remove(self.cid)
        self.assertIsNone(self.clip()['cover'])

    def test_worker_sets_cover_once_and_again_after_a_change(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        covers.from_frame(self.cid, 1)
        pid = db.one("SELECT id FROM posts WHERE clip_id=? AND platform='youtube'", (self.cid,))['id']
        db.update_post(pid, state='scheduled', when_utc=db.iso(now + timedelta(hours=5)))
        yt = self.fakes['youtube']
        for t in (now, now + timedelta(minutes=1), now + timedelta(minutes=2)):
            yt.now = t
            worker.tick(t)
        self.assertEqual(db.post(pid)['state'], 'waiting')
        self.assertEqual(sum(1 for c in yt.calls if c[0] == 'cover'), 1)  # set once, not every round
        covers.from_frame(self.cid, 3)                                    # changed before it went live
        yt.now = now + timedelta(minutes=3)
        worker.tick(yt.now)
        self.assertEqual(sum(1 for c in yt.calls if c[0] == 'cover'), 2)

    def test_cover_problem_is_a_note_never_a_failure(self):
        self.connect_all()
        now = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)
        covers.from_frame(self.cid, 1)
        pid = db.one("SELECT id FROM posts WHERE clip_id=? AND platform='facebook'", (self.cid,))['id']
        db.update_post(pid, state='scheduled', when_utc=None)
        fb = self.fakes['facebook']
        fb.cover_result = 'boom'
        for t in (now, now + timedelta(seconds=20)):
            fb.now = t
            worker.tick(t)
        p = db.post(pid)
        self.assertEqual(p['state'], 'live')
        self.assertIn('thumbnail bug', p['note'])

    def test_instagram_gets_the_frame(self):
        from postkaro.platforms import meta
        sent = {}
        saved = (meta._call, meta._user, meta._rupload_pieces)
        meta._call = lambda method, url, **kw: sent.update(kw.get('data') or {}) or {'id': 'C1', 'uri': 'https://x'}
        meta._user = lambda account: {'token': 't'}
        meta._rupload_pieces = lambda *a: {'success': True}
        try:
            post = {'body': 'cap', 'clip': {'file': 'x.mp4', 'cover_kind': 'frame', 'cover_ms': 2500}}
            r = meta.Instagram().upload(post, {'account_id': 'IG1'}, lambda f: None)
            self.assertEqual(sent.get('thumb_offset'), '2500')
            self.assertIsNone(r['note'])
            sent.clear()
            post['clip'] = {'file': 'x.mp4', 'cover_kind': 'image', 'cover_ms': None}
            r = meta.Instagram().upload(post, {'account_id': 'IG1'}, lambda f: None)
            self.assertNotIn('thumb_offset', sent)
            self.assertIn('only use a frame', r['note'])
        finally:
            meta._call, meta._user, meta._rupload_pieces = saved

    def test_server_cover_actions(self):
        from starlette.testclient import TestClient
        from postkaro import server
        key, port = paths.app_info()['key'], paths.app_info()['port']
        c = TestClient(server.make_app(), base_url=f'http://127.0.0.1:{port}')
        c.cookies.set('pk', key)
        h = {'X-PostKaro': key}
        r = c.post(f'/api/clip/{self.cid}/cover-frame', json={'t': 1.2}, headers=h)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()['thumb'].startswith(f'/media/cover/{self.cid}?v='))
        self.assertEqual(c.get(r.json()['thumb']).headers['content-type'], 'image/jpeg')
        png = Path(self.tmp) / 'cover.png'
        make_png(png)
        r = c.put(f'/api/clip/{self.cid}/cover', content=png.read_bytes(), headers={**h, 'Content-Type': 'image/png'})
        self.assertEqual((r.status_code, r.json()['cover_kind']), (200, 'image'))
        r = c.put(f'/api/clip/{self.cid}/cover', content=b'hello', headers=h)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(c.put(f'/api/clip/{self.cid}/cover', content=png.read_bytes()).status_code, 401)   # no key header
        # an Instagram upload waiting for its time goes again with the new cover
        ig = db.one("SELECT id FROM posts WHERE clip_id=? AND platform='instagram'", (self.cid,))['id']
        db.update_post(ig, state='waiting', remote_id='C1', remote={'id': 'C1'})
        r = c.delete(f'/api/clip/{self.cid}/cover', headers=h)
        self.assertEqual((r.status_code, r.json()['cover']), (200, None))
        self.assertEqual((db.post(ig)['state'], db.post(ig)['remote_id']), ('scheduled', None))


class TestVault(unittest.TestCase):
    def test_roundtrip_and_encrypted(self):
        vault.put('x', {'token': 'secret-123'})
        self.assertEqual(vault.get('x'), {'token': 'secret-123'})
        self.assertNotIn(b'secret-123', (Path(HOME) / 'logins.enc').read_bytes())
        vault.delete('x')
        self.assertIsNone(vault.get('x'))


class TestMetaUploadErrors(unittest.TestCase):
    """Meta's video upload server (rupload) answers in its own shape; PostKaro must read it (no network)."""

    def fake(self, answers):
        class Answer:
            def __init__(self, status, body):
                self.status_code, self.body = status, body

            def json(self):
                return self.body

        class Requests:
            RequestException = Exception

            def __init__(self):
                self.calls = []

            def request(self, method, url, **kw):
                self.calls.append((method, url))
                return Answer(*answers.pop(0))
        return Requests()

    def run_with(self, answers, fn):
        from postkaro.platforms import meta
        old, req = meta._http, self.fake(answers)
        meta._http = lambda: req
        try:
            with self.assertRaises(PlatformError) as cm:
                fn(meta)
        finally:
            meta._http = old
        return cm.exception

    def test_network_failure_in_plain_words(self):
        from postkaro.platforms.base import network_reason

        class ConnectionError(Exception):                       # named like requests' own, as the helper reads names
            pass

        class ReadTimeout(Exception):
            pass
        raw = "HTTPSConnectionPool(host='graph.facebook.com', port=443): Max retries exceeded with url: /v21.0/x"
        self.assertEqual(network_reason(ConnectionError(raw)), 'no connection; check the internet')
        self.assertIn('in time', network_reason(ReadTimeout()))
        self.assertEqual(network_reason(ValueError('first line\nsecond')), 'first line')

    def test_instagram_uploads_in_pieces(self):
        """0.12.1: 4 MB pieces with their offsets; Meta answers 206 until the last piece."""
        vault.put('meta-user:U1', {'token': 't'})
        folder = Path(tempfile.mkdtemp(prefix='pk-ig-'))
        clip = folder / 'clip.mp4'
        piece = 4 * 1024 * 1024
        clip.write_bytes(b'\1' * (2 * piece + 1000))
        partial = (206, {'debug_info': {'retriable': True, 'type': 'PartialRequestError',
                                        'message': 'Partial request (did not match length of file)'}})
        answers = [(200, {'id': 'C1', 'uri': 'https://rupload.facebook.com/ig-api-upload/v27.0/C1'}), partial, partial,
                   (200, {'success': True, 'message': 'Upload Successful.'})]
        sent = []
        from postkaro.platforms import meta
        req = self.fake(answers)
        plain = req.request

        def request(method, url, **kw):
            if 'rupload' in url:
                sent.append((kw['headers']['offset'], kw['headers']['file_size'], len(kw['data'])))
            return plain(method, url, **kw)
        req.request = request
        old, meta._http = meta._http, lambda: req
        try:
            r = meta.Instagram().upload({'body': 'caption', 'clip': {'file': str(clip)}},
                                        {'account_id': 'IG1', 'extra': {'meta_user': 'U1'}}, lambda f: None)
        finally:
            meta._http = old
            shutil.rmtree(folder, ignore_errors=True)
        size = str(2 * piece + 1000)
        self.assertEqual(sent, [('0', size, piece), (str(piece), size, piece), (str(2 * piece), size, 1000)])
        self.assertEqual(r['id'], 'C1')

    def test_a_last_piece_still_partial_is_a_failure(self):
        folder = Path(tempfile.mkdtemp(prefix='pk-ig-'))
        clip = folder / 'clip.mp4'
        clip.write_bytes(b'\1' * 100)
        e = self.run_with([(206, {'debug_info': {'retriable': True, 'type': 'PartialRequestError',
                                                 'message': 'Partial request'}})],
                          lambda meta: meta._rupload_pieces('https://rupload.facebook.com/x', 't', str(clip), lambda f: None))
        shutil.rmtree(folder, ignore_errors=True)
        self.assertTrue(e.retry)
        self.assertIn('Partial request', str(e))

    def test_upload_server_answer_is_read(self):
        e = self.run_with([(400, {'debug_info': {'retriable': False, 'type': 'ProcessingFailedError',
                                                 'message': 'Request processing failed'}})],
                          lambda meta: meta._call('POST', 'https://rupload.facebook.com/ig-api-upload/v27.0/1'))
        self.assertTrue(e.retry)
        self.assertIn('Request processing failed', str(e))
        self.assertNotIn('Meta said 400', str(e))

    def test_instagram_upload_fault_names_meta_error(self):
        vault.put('meta-user:U1', {'token': 't'})
        clip = Path(tempfile.mkdtemp(prefix='pk-ig-')) / 'clip.mp4'
        clip.write_bytes(b'\0' * 1000)
        answers = [(200, {'id': 'C1', 'uri': 'https://rupload.facebook.com/ig-api-upload/v27.0/C1'}),
                   (400, {'debug_info': {'retriable': False, 'type': 'ProcessingFailedError',
                                         'message': 'Request processing failed'}}),
                   (200, {'video_status': {'uploading_phase': {'status': 'error', 'errors': [
                       {'code': 1363008, 'message': 'OIL Error[FILE_NOT_FOUND: 6]: File not found.'}]}}})]
        account = {'account_id': 'IG1', 'extra': {'meta_user': 'U1'}}
        post = {'body': 'caption', 'clip': {'file': str(clip)}}
        e = self.run_with(answers, lambda meta: meta.Instagram().upload(post, account, lambda f: None))
        self.assertTrue(e.retry and e.patient)
        self.assertIn('1363008', str(e))
        shutil.rmtree(clip.parent, ignore_errors=True)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
class TestInstagramCopy(unittest.TestCase):
    """0.12.1: a clip over 20 MB goes to Instagram as a lighter copy (igcopy.py)."""

    def setUp(self):
        reset_db()
        self.tmp = Path(tempfile.mkdtemp(prefix='pk-copy-'))
        self.src = self.tmp / 'big.mp4'                   # 3 s of busy 1080x1920 at 20 Mbit/s: about 7 MB
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=1080x1920:rate=30',
                        '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '3', '-c:v', 'libx264', '-preset', 'ultrafast',
                        '-b:v', '20M', '-c:a', 'aac', '-shortest', str(self.src)], check=True)
        self.old = igcopy.LIGHT_OVER
        igcopy.LIGHT_OVER = 1_000_000                     # so this small test clip counts as big

    def tearDown(self):
        igcopy.LIGHT_OVER = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_big_clip_gets_a_lighter_copy_then_it_is_removed(self):
        clip = {'id': 7, 'file': str(self.src), 'duration': 3}
        path, note = igcopy.file_for(clip)
        self.assertNotEqual(path, str(self.src))
        self.assertLess(os.path.getsize(path), os.path.getsize(self.src))
        self.assertIn('lighter copy', note)
        self.assertEqual(igcopy.file_for(clip)[0], path)          # made once, then reused
        igcopy.done(clip)
        self.assertFalse(os.path.exists(path))

    def test_small_clips_and_the_switch_keep_the_original(self):
        igcopy.LIGHT_OVER = self.old
        self.assertEqual(igcopy.file_for({'id': 7, 'file': str(self.src)}), (str(self.src), None))
        igcopy.LIGHT_OVER = 1_000_000
        settings.save({'ig_light': False})
        self.assertEqual(igcopy.file_for({'id': 7, 'file': str(self.src)}), (str(self.src), None))

    def test_bitrate_stays_between_the_bounds(self):
        self.assertEqual(igcopy.video_kbps(16_000_000, 52), igcopy.MIN_KBPS)   # a long clip: no lower than this
        self.assertEqual(igcopy.video_kbps(16_000_000, 10), igcopy.MAX_KBPS)   # a short one: no higher than this
        self.assertTrue(igcopy.MIN_KBPS < igcopy.video_kbps(16_000_000, 28) < igcopy.MAX_KBPS)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg')
class TestPostNow(Base):
    """ClipKaro's live clipping: run.py post-now adds a project and posts every clip everywhere at once."""

    def run_cli(self, path, dry=False):
        import io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from unittest import mock
        from postkaro import cli, service
        out = io.StringIO()
        with mock.patch.object(service, 'start_background', lambda: True), redirect_stdout(out):
            cli.cmd_post_now(Namespace(path=str(path), dry=dry))
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def test_dry_then_post_now(self):
        self.connect_all()
        proj = clipkaro_project(self.tmp, durations=(20, 30))
        res = self.run_cli(proj, dry=True)
        self.assertTrue(res['dry'])
        self.assertEqual(len(res['would_post']), 6)                    # 2 clips x 3 platforms
        self.assertFalse(db.rows("SELECT id FROM posts"))                # a test leaves nothing behind
        res = self.run_cli(proj)
        self.assertEqual(res['scheduled'], 6, res)
        rows = db.rows("SELECT state, when_utc FROM posts")
        self.assertTrue(all(r['state'] == 'scheduled' and r['when_utc'] is None for r in rows))

    def test_platform_not_connected_is_skipped(self):
        db.save_account('youtube', 'UC1', 'My Channel')                # only YouTube
        proj = clipkaro_project(self.tmp, durations=(20, 30))
        res = self.run_cli(proj)
        self.assertEqual(res['scheduled'], 2)
        self.assertEqual({s['platform'] for s in res['skipped']}, {'facebook', 'instagram'})


class TestWindowsAndMac(unittest.TestCase):
    """Install check for Windows and macOS: what this Linux laptop can still check."""

    def test_mac_finds_homebrews_ffmpeg(self):
        from unittest import mock
        import run
        full = '/opt/homebrew/opt/ffmpeg-full/bin'
        # p.replace: the test also runs on Windows, where os.path.join puts a backslash before "ffmpeg"
        with mock.patch.object(sys, 'platform', 'darwin'), \
                mock.patch('os.path.isfile', lambda p: p.replace('\\', '/') == full + '/ffmpeg'), \
                mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
            run.find_ffmpeg()
            self.assertTrue(os.environ['PATH'].startswith(full + os.pathsep))
        with mock.patch.object(sys, 'platform', 'darwin'), mock.patch('shutil.which', lambda n: None), \
                mock.patch('os.path.isfile', lambda p: p.replace('\\', '/') == '/opt/homebrew/bin/ffmpeg'), \
                mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}):
            run.find_ffmpeg()                    # a login item doesn't see Homebrew's folder
            self.assertTrue(os.environ['PATH'].endswith(os.pathsep + '/opt/homebrew/bin'))

    def test_utf8_for_hindi_titles(self):
        from unittest import mock
        import run
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PYTHONUTF8', None)
            run.utf8_output()
            self.assertEqual(os.environ['PYTHONUTF8'], '1')

    def test_login_start_on_each_system(self):
        from postkaro import service
        cmd = service.command(windowless=True)
        self.assertTrue(cmd[0].endswith(('python', 'pythonw.exe')))
        self.assertEqual(cmd[-2:], [str(paths.ROOT / 'run.py'), 'serve'])
        self.assertEqual(service._plist_path().name, 'com.postkaro.helper.plist')


if __name__ == '__main__':
    unittest.main()


class TestLongVideoAndTeaser(Base):
    """0.11 (EditKaro): a long video to YouTube and the Facebook Page as normal videos; an Instagram-only teaser that
    goes out after the YouTube video, with its link."""

    def kit(self):
        d = Path(self.tmp)
        (d / 'long.mp4').write_bytes(b'0' * 100)
        (d / 'teaser.mp4').write_bytes(b'0' * 50)
        (d / 'post.json').write_text(json.dumps({'postkit': 1, 'made_by': 'EditKaro 0.13', 'project': 'review', 'clips': [
            {'id': 1, 'kind': 'long', 'platforms': ['youtube', 'facebook'], 'file': 'long.mp4', 'duration': 300,
             'title': 'Long review', 'text': {'youtube': {'title': 'Long review', 'description': 'd\n\n0:00 Start',
                                                          'tags': ['ramayana', 'review']},
                                              'facebook': {'caption': 'fb text'}}},
            {'id': 2, 'platforms': ['instagram'], 'after': {'clip': 1, 'platform': 'youtube'}, 'file': 'teaser.mp4',
             'duration': 30, 'title': 'Teaser',
             'text': {'instagram': {'caption': 'Watch it all. Full video on YouTube: {youtube_link}'}}}]}))
        return kit.import_kit(d)

    def posts(self, no):
        return {r['platform']: r for r in db.rows('SELECT p.* FROM posts p JOIN clips c ON c.id=p.clip_id WHERE c.no=?',
                                                   (no,))}

    def test_the_kit(self):
        self.kit()
        long, teaser = self.posts(1), self.posts(2)
        self.assertEqual(sorted(long), ['facebook', 'youtube'])                 # no Instagram post for the long video
        self.assertTrue(long['facebook']['enabled'])                              # 5 min: fine as a Page video
        self.assertEqual(sorted(teaser), ['instagram'])
        self.assertEqual(teaser['instagram']['after_post'], long['youtube']['id'])
        self.assertIn('after the YouTube video', teaser['instagram']['note'])
        c = db.one('SELECT * FROM clips WHERE no=1')
        self.assertEqual(c['kind'], 'long')
        self.assertEqual(json.loads(c['facts'])['youtube_tags'], ['ramayana', 'review'])
        self.kit()                                                                # adding it again changes nothing
        self.assertEqual(len(db.rows('SELECT id FROM posts')), 3)

    def test_rules_for_a_long_video(self):
        self.assertEqual(rules.media_problems('facebook', {'duration': 300, 'kind': 'long'}), [])
        self.assertTrue(rules.media_problems('facebook', {'duration': 300}))      # as a Reel: too long
        self.assertTrue(rules.media_problems('facebook', {'duration': 5 * 3600, 'kind': 'long'}))
        self.assertIn('teaser', rules.media_problems('instagram', {'duration': 300, 'kind': 'long'})[0])
        _, warn = rules.check('youtube', 'T', 'd', {'duration': 300, 'kind': 'long'})
        self.assertFalse(any('Short' in w for w in warn))

    def test_the_teaser_waits_for_the_youtube_link(self):
        self.connect_all()
        self.kit()
        now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
        yt, ig = self.posts(1)['youtube']['id'], self.posts(2)['instagram']['id']
        db.update_post(ig, state='scheduled', when_utc=db.iso(now + timedelta(hours=1)))    # earlier than the video
        worker.tick(now)
        self.assertIn('schedule it first', db.post(ig)['note'])                  # the video is still a draft
        self.assertEqual(self.fakes['instagram'].calls, [])
        db.update_post(yt, state='scheduled', when_utc=db.iso(now + timedelta(hours=3)))
        worker.tick(now + timedelta(minutes=2))                                    # the video uploads ...
        worker.tick(now + timedelta(minutes=4))                                    # ... then the teaser gets its link
        p = db.post(ig)
        self.assertIn(f'https://youtu.be/R{yt}', p['body'])
        self.assertNotIn('{youtube_link}', p['body'])
        self.assertEqual(db.parse(p['when_utc']), now + timedelta(hours=3, minutes=15))   # after the video
        self.assertEqual(p['state'], 'processing')
        self.assertEqual(self.fakes['instagram'].calls[0][0], 'upload')

    def test_the_teaser_fails_when_its_video_does(self):
        self.connect_all()
        self.kit()
        now = datetime(2026, 11, 26, 10, 0, tzinfo=UTC)
        yt, ig = self.posts(1)['youtube']['id'], self.posts(2)['instagram']['id']
        db.update_post(yt, state='failed')
        db.update_post(ig, state='scheduled', when_utc=None)
        worker.tick(now)
        p = db.post(ig)
        self.assertEqual(p['state'], 'failed')
        self.assertIn('is not going out', p['error'])


class TestLongVideoPlatforms(unittest.TestCase):
    def test_youtube_link_for_a_long_video(self):
        from postkaro.platforms import youtube
        self.assertTrue(youtube._long({'clip': {'kind': 'long'}}))
        self.assertTrue(youtube._long({'clip': {'duration': 600}}))
        self.assertFalse(youtube._long({'clip': {'duration': 40}}))
        self.assertEqual(youtube._facts({'clip': {'facts': '{"youtube_tags": ["a"]}'}}), {'youtube_tags': ['a']})

    def test_facebook_page_video_upload(self):
        """A long video: Facebook's chunked upload to /{page}/videos, the pieces it asks for, then finish with the
        title, text and (scheduled) publish time."""
        from unittest import mock
        from postkaro.platforms import meta
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'long.mp4'
            f.write_bytes(bytes(range(25)))
            calls, got = [], bytearray()

            def fake_call(method, url, **kw):
                data = kw.get('data') or {}
                calls.append((url, data.get('upload_phase')))
                if data.get('upload_phase') == 'start':
                    self.assertEqual(data['file_size'], '25')
                    return {'video_id': 'V1', 'upload_session_id': 'S1', 'start_offset': '0', 'end_offset': '10'}
                if data.get('upload_phase') == 'transfer':
                    got.extend(kw['files']['video_file_chunk'][1])
                    a = int(data['start_offset']) + len(kw['files']['video_file_chunk'][1])
                    return {'start_offset': str(a), 'end_offset': str(min(25, a + 10))}
                self.assertEqual(data['published'], 'false')
                self.assertEqual(data['scheduled_publish_time'], str(int(when.timestamp())))
                self.assertEqual(data['title'], 'Long review')
                return {'success': True}
            when = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
            post = {'clip': {'kind': 'long', 'file': str(f), 'title': 'Long review'}, 'body': 'text', 'when': when}
            with mock.patch.object(meta, '_call', side_effect=fake_call), \
                    mock.patch.object(meta, '_page_token', return_value='T'):
                r = meta.Facebook().upload(post, {'account_id': 'P1'}, lambda x: None)
            self.assertEqual(r['id'], 'V1')
            self.assertEqual(bytes(got), bytes(range(25)))                          # every byte, in order
            self.assertTrue(all(u.startswith(meta.GRAPH_VIDEO + '/P1/videos') for u, _ in calls))
            self.assertEqual([p for _, p in calls], ['start', 'transfer', 'transfer', 'transfer', 'finish'])


class TestHold(Base):
    """0.15: Hold stops scheduled posts from going out, also on YouTube and Facebook (which post by themselves);
    Resume sends them on: at their times, moved to a new start with the gaps kept, or back to drafts."""
    NOW = datetime(2026, 11, 11, 10, 0, tzinfo=UTC)

    def setUp(self):
        super().setUp()
        from postkaro import hold
        self.hold = hold
        self.connect_all()
        kit.import_kit(clipkaro_project(self.tmp))
        self.ids = {(r['platform'], r['no']): r['id'] for r in
                    db.rows('SELECT p.id, p.platform, c.no FROM posts p JOIN clips c ON c.id=p.clip_id')}

    def tick(self, now):
        for f in self.fakes.values():
            f.now = now
        worker.tick(now)

    def sched(self, platform, no, when):
        pid = self.ids[(platform, no)]
        db.update_post(pid, state='scheduled', when_utc=db.iso(when) if when else None)
        return pid

    def uploaded(self, hours=3):
        """#1 on all three platforms, uploaded and waiting for its time (hours from NOW)."""
        when = self.NOW + timedelta(hours=hours)
        ids = [self.sched(p, 1, when) for p in ('youtube', 'facebook', 'instagram')]
        self.tick(self.NOW)
        self.tick(self.NOW + timedelta(seconds=20))
        self.assertEqual([db.post(i)['state'] for i in ids], ['waiting'] * 3)
        return ids, when

    def calls(self, platform, kind):
        return [c for c in self.fakes[platform].calls if c[0] == kind]

    def test_nothing_goes_out_while_held(self):
        (yt, fb, ig), when = self.uploaded()
        r = self.hold.hold([yt, fb, ig])
        self.assertEqual((r['held'], r['removed'], r['failed']), (3, 2, []))
        for pid in (yt, fb):                                  # posts by itself: taken off the platform
            p = db.post(pid)
            self.assertEqual((p['state'], p['remote_id']), ('held', None))
        self.assertEqual(len(self.calls('youtube', 'cancel')), 1)
        self.assertEqual(len(self.calls('facebook', 'cancel')), 1)
        p = db.post(ig)                                       # Instagram: PostKaro publishes, so the upload stays
        self.assertEqual((p['state'], p['remote_id'], p['remote']['held_from']), ('held', f'R{ig}', 'waiting'))
        self.assertEqual(self.calls('instagram', 'cancel'), [])
        self.tick(when + timedelta(minutes=1))                # its time comes and goes
        self.assertEqual([db.post(i)['state'] for i in (yt, fb, ig)], ['held'] * 3)
        self.assertEqual(self.calls('instagram', 'publish'), [])

    def test_resume_keep_their_times(self):
        (yt, fb, ig), when = self.uploaded()
        self.hold.hold([yt, fb, ig])
        r = self.hold.resume([yt, fb, ig], 'keep', now=self.NOW + timedelta(hours=1))
        self.assertEqual((r['resumed'], r['failed']), (3, []))
        for pid in (yt, fb):                                  # uploaded again, at the same time
            self.assertEqual((db.post(pid)['state'], db.post(pid)['when_utc']), ('scheduled', db.iso(when)))
        p = db.post(ig)
        self.assertEqual((p['state'], p['remote_id'], p['when_utc']), ('waiting', f'R{ig}', db.iso(when)))
        self.assertNotIn('held_from', p['remote'])
        self.tick(self.NOW + timedelta(hours=1))
        self.tick(self.NOW + timedelta(hours=1, seconds=20))
        self.tick(when + timedelta(seconds=30))
        self.assertEqual([db.post(i)['state'] for i in (yt, fb, ig)], ['live'] * 3)
        self.assertEqual(len(self.calls('youtube', 'upload')), 2)
        self.assertEqual(len(self.calls('instagram', 'upload')), 1)    # the kept upload is published

    def test_keep_refused_when_a_time_has_passed(self):
        (yt, fb, ig), when = self.uploaded()
        self.hold.hold([yt, fb, ig])
        with self.assertRaises(ValueError):
            self.hold.resume([yt, fb, ig], 'keep', now=when + timedelta(minutes=5))
        self.assertEqual([db.post(i)['state'] for i in (yt, fb, ig)], ['held'] * 3)    # nothing changed

    def test_move_keeps_the_gaps(self):
        a = self.sched('youtube', 1, self.NOW + timedelta(hours=3))
        b = self.sched('youtube', 2, self.NOW + timedelta(hours=5))
        self.hold.hold([a, b])
        start = self.NOW + timedelta(days=1)
        self.hold.resume([a, b], 'move', start, now=self.NOW)
        self.assertEqual([db.post(i)['when_utc'] for i in (a, b)],
                         [db.iso(start), db.iso(start + timedelta(hours=2))])
        self.assertEqual([db.post(i)['state'] for i in (a, b)], ['scheduled'] * 2)

    def test_move_with_no_start_goes_now(self):
        a = self.sched('facebook', 1, self.NOW - timedelta(hours=1))
        b = self.sched('facebook', 2, self.NOW)
        self.hold.hold([a, b])
        self.hold.resume([a, b], 'move', None, now=self.NOW + timedelta(hours=8))
        self.assertEqual([db.post(i)['when_utc'] for i in (a, b)],
                         [None, db.iso(self.NOW + timedelta(hours=9))])
        self.hold.hold([a, b])
        with self.assertRaises(ValueError):                   # a start in the past
            self.hold.resume([a, b], 'move', self.NOW, now=self.NOW + timedelta(hours=8))
        self.assertEqual([db.post(i)['state'] for i in (a, b)], ['held'] * 2)

    def test_back_to_drafts(self):
        (yt, fb, ig), _ = self.uploaded()
        self.hold.hold([yt, fb, ig])
        self.hold.resume([yt, fb, ig], 'drafts', now=self.NOW)
        for pid in (yt, fb, ig):
            p = db.post(pid)
            self.assertEqual((p['state'], p['remote_id'], p['remote']), ('draft', None, {}))

    def test_a_missed_post_can_be_held(self):
        pid = self.sched('instagram', 1, self.NOW - timedelta(hours=2))
        self.tick(self.NOW)
        self.assertEqual(db.post(pid)['state'], 'missed')
        self.hold.hold([pid])
        self.assertEqual(db.post(pid)['state'], 'held')
        self.assertEqual(catchup.plan(self.NOW), [])          # out of catch-up

    def test_youtube_keeps_the_private_upload(self):
        """The real YouTube keeps the video (private, no time): a resume only sets its time again."""
        yt = self.fakes['youtube']
        yt.hold = lambda post, account: (yt.calls.append(('hold', post['id'])), True)[1]
        (a, _, _), when = self.uploaded()
        self.hold.hold([a])
        p = db.post(a)
        self.assertEqual((p['state'], p['remote_id'], p['remote']['held_from']), ('held', f'R{a}', 'waiting'))
        self.hold.resume([a], 'move', when + timedelta(hours=2), now=self.NOW)
        p = db.post(a)
        self.assertEqual((p['state'], p['remote_id']), ('waiting', f'R{a}'))
        self.assertEqual(len(self.calls('youtube', 'update')), 1)
        yt.updatable = False                                   # YouTube won't take the time: upload again
        self.hold.hold([a])
        self.hold.resume([a], 'move', when + timedelta(hours=3), now=self.NOW)
        self.assertEqual((db.post(a)['state'], db.post(a)['remote_id']), ('scheduled', None))

    def test_a_platform_refusal_is_reported_and_the_rest_held(self):
        yt = self.fakes['youtube']

        def refuse(post, account):
            raise PlatformError('It is already public on YouTube, so it can no longer be held.')
        yt.hold = refuse
        (a, b, c), _ = self.uploaded()
        r = self.hold.hold([a, b, c])
        self.assertEqual((r['held'], [f['id'] for f in r['failed']]), (2, [a]))
        self.assertIn('already public', r['failed'][0]['why'])
        self.assertEqual(db.post(a)['state'], 'waiting')

    def test_a_post_being_uploaded_is_waited_for(self):
        import threading
        a = self.sched('youtube', 1, self.NOW + timedelta(hours=3))
        lk = worker.lock(a)
        lk.acquire()                                           # the worker is sending it
        db.update_post(a, state='uploading')

        def finish():
            db.update_post(a, state='processing', remote_id=f'R{a}', remote={'id': f'R{a}'})
            lk.release()
        threading.Timer(0.3, finish).start()
        r = self.hold.hold([a])
        self.assertEqual(r['held'], 1)
        self.assertEqual(self.calls('youtube', 'cancel'), [('cancel', a)])
        old, self.hold.WAIT_BUSY = self.hold.WAIT_BUSY, 0.2
        try:
            b = self.sched('youtube', 2, self.NOW + timedelta(hours=3))
            lb = worker.lock(b)
            lb.acquire()
            r = self.hold.hold([b])
            lb.release()
            self.assertEqual((r['held'], r['failed'][0]['id']), (0, b))
            self.assertIn('Press Hold again', r['failed'][0]['why'])
        finally:
            self.hold.WAIT_BUSY = old

    def test_ids_for_one_video_or_all(self):
        a = self.sched('youtube', 1, self.NOW + timedelta(hours=3))
        b = self.sched('instagram', 2, self.NOW + timedelta(hours=1))
        self.assertEqual(self.hold.ids_for(), [b, a])                         # soonest first
        bid = db.one('SELECT id FROM batches')['id']
        self.assertEqual(self.hold.ids_for(bid), [b, a])
        self.assertEqual(self.hold.ids_for(bid + 1), [])
        self.hold.hold([a])
        self.assertEqual((self.hold.ids_for(), self.hold.ids_for(held=True)), ([b], [a]))


class TestYouTubeHold(unittest.TestCase):
    """YouTube.hold against a stand-in for the YouTube API: the time is taken off and read back to be sure."""

    class API:
        def __init__(self, status, keeps_time=False, gone=False, lag=0):
            self.st, self.keeps_time, self.gone, self.sent = dict(status), keeps_time, gone, []
            self.lag, self.old = lag, None            # lag: reads after the change that still show the old status

        def videos(self):
            return self

        def list(self, part, id):
            if self.old is not None and self.lag > 0:
                self.lag -= 1
                return self._x({'items': [{'status': dict(self.old)}]})
            return self._x({'items': [] if self.gone else [{'status': dict(self.st)}]})

        def update(self, part, body):
            self.sent.append(body['status'])
            self.old = dict(self.st)
            self.st['privacyStatus'] = body['status']['privacyStatus']
            if not self.keeps_time:
                self.st.pop('publishAt', None)
            return self._x({})

        def delete(self, id):
            self.sent.append('delete')
            self.gone = True
            return self._x(None)

        @staticmethod
        def _x(v):
            from types import SimpleNamespace
            return SimpleNamespace(execute=lambda: v)

    def run_hold(self, api):
        from unittest import mock
        from postkaro.platforms import youtube
        with mock.patch.object(youtube, '_build', return_value=api), mock.patch.object(youtube, '_creds'), \
                mock.patch.object(youtube, 'READ_BACK_GAP', 0):
            return youtube.YouTube().hold({'remote_id': 'V1'}, {'account_id': 'UC1'})

    def test_a_moment_of_old_status_is_waited_out(self):
        """0.18: right after the change YouTube can still show the old time; reading again keeps the video instead of
        deleting it. Only a time still there after every read means delete."""
        api = self.API({'privacyStatus': 'private', 'publishAt': '2026-11-11T13:00:00Z'}, lag=2)
        self.assertTrue(self.run_hold(api))
        self.assertNotIn('delete', api.sent)
        from postkaro.platforms import youtube
        api = self.API({'privacyStatus': 'private', 'publishAt': '2026-11-11T13:00:00Z'}, lag=youtube.READ_BACK_TRIES)
        self.assertFalse(self.run_hold(api))
        self.assertEqual(api.sent[-1], 'delete')

    def test_time_taken_off_and_settings_kept(self):
        api = self.API({'privacyStatus': 'private', 'publishAt': '2026-11-11T13:00:00Z', 'embeddable': True,
                        'license': 'creativeCommon', 'publicStatsViewable': True, 'madeForKids': False})
        self.assertTrue(self.run_hold(api))
        self.assertEqual(api.sent, [{'privacyStatus': 'private', 'embeddable': True, 'license': 'creativeCommon',
                                     'publicStatsViewable': True}])        # no publishAt, the rest as they were

    def test_time_kept_by_youtube_means_delete(self):
        api = self.API({'privacyStatus': 'private', 'publishAt': '2026-11-11T13:00:00Z'}, keeps_time=True)
        self.assertFalse(self.run_hold(api))
        self.assertEqual(api.sent[-1], 'delete')

    def test_already_public_or_gone(self):
        with self.assertRaises(PlatformError):
            self.run_hold(self.API({'privacyStatus': 'public'}))
        self.assertFalse(self.run_hold(self.API({}, gone=True)))
        api = self.API({'privacyStatus': 'private'})                      # private, no time: nothing to change
        self.assertTrue(self.run_hold(api))
        self.assertEqual(api.sent, [])


class TestYouTubeCategory(unittest.TestCase):
    """0.20: each YouTube channel can have its own category; the others get the default."""

    class API:
        def __init__(self):
            self.bodies = []

        def videos(self):
            return self

        def insert(self, part, body, notifySubscribers, media_body):
            from types import SimpleNamespace
            self.bodies.append(body)
            return SimpleNamespace(next_chunk=lambda num_retries=0: (None, {'id': 'V1'}))

    def setUp(self):
        reset_db()

    def upload(self, channel):
        from unittest import mock
        from postkaro.platforms import youtube
        api = self.API()
        with mock.patch.object(youtube, '_build', return_value=api), mock.patch.object(youtube, '_creds'), \
                mock.patch('googleapiclient.http.MediaFileUpload'):
            youtube.YouTube().upload({'title': 'A clip', 'body': 'Words', 'when': None, 'clip': {'file': 'x.mp4'}},
                                     {'account_id': channel}, lambda f: None)
        return api.bodies[0]['snippet']['categoryId']

    def test_each_channel_gets_its_own_category(self):
        self.assertEqual(self.upload('UC-GAME'), '24')                     # nothing set: Entertainment, as before
        settings.save({'youtube_categories': {'UC-GAME': '20', 'UC-FUN': ''}})
        self.assertEqual(self.upload('UC-GAME'), '20')                     # its own: Gaming
        self.assertEqual(self.upload('UC-FUN'), '24')                      # "Same as default"
        self.assertEqual(self.upload('UC-OTHER'), '24')                    # not in the list: the default
        settings.save({'youtube_category': '22'})
        self.assertEqual((self.upload('UC-GAME'), self.upload('UC-FUN'), self.upload('UC-OTHER')), ('20', '22', '22'))
        self.assertEqual(settings.youtube_category({}), '24')


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestHoldServer(Base):
    """0.15: /api/hold and /api/resume, and a held post on the other calls."""

    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient
        from postkaro import server
        key = paths.app_info()['key']
        self.c = TestClient(server.make_app(), base_url=f"http://127.0.0.1:{paths.app_info()['port']}")
        self.c.cookies.set('pk', key)
        self.h = {'X-PostKaro': key}
        self.connect_all()
        self.bid = kit.import_kit(clipkaro_project(self.tmp))
        self.ids = {(r['platform'], r['no']): r['id'] for r in
                    db.rows('SELECT p.id, p.platform, c.no FROM posts p JOIN clips c ON c.id=p.clip_id')}

    def post(self, path, body):
        return self.c.post('/api' + path, json=body, headers=self.h)

    def test_hold_then_resume_a_video(self):
        now = db.now().replace(second=0, microsecond=0)
        a, b = self.ids[('youtube', 1)], self.ids[('instagram', 2)]
        db.update_post(a, state='scheduled', when_utc=db.iso(now - timedelta(hours=1)))   # its time has passed
        db.update_post(b, state='scheduled', when_utc=db.iso(now + timedelta(hours=1)))
        r = self.post('/hold', {'batch': self.bid})
        self.assertEqual((r.status_code, r.json()['held']), (200, 2), r.text)
        row = next(x for x in self.c.get('/api/batches').json() if x['id'] == self.bid)
        self.assertEqual(row['held'], 2)
        self.assertEqual({p['state'] for p in self.c.get('/api/queue').json()}, {'held'})
        r = self.post('/resume', {'batch': self.bid, 'mode': 'keep'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('passed', r.json()['error'])
        start = now + timedelta(days=1)
        r = self.post('/resume', {'batch': self.bid, 'mode': 'move', 'start': settings.to_local(start)})
        self.assertEqual((r.status_code, r.json()['resumed']), (200, 2), r.text)
        self.assertEqual([db.post(i)['when_utc'] for i in (a, b)], [db.iso(start), db.iso(start + timedelta(hours=2))])
        r = self.post('/resume', {'all': True, 'mode': 'keep'})
        self.assertEqual(r.json()['resumed'], 0)                  # nothing on hold any more

    def test_changed_text_of_a_held_instagram_post_is_uploaded_again(self):
        ig = self.ids[('instagram', 1)]
        db.update_post(ig, state='held', remote_id='R1', remote={'id': 'R1', 'held_from': 'waiting'},
                       prepared_at=db.iso(db.now()))
        r = self.c.patch(f'/api/post/{ig}', json={'body': 'new words #a'}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        p = db.post(ig)
        self.assertEqual((p['state'], p['remote_id'], p['body']), ('held', None, 'new words #a'))

    def test_cancel_a_held_post(self):
        yt = self.ids[('youtube', 1)]
        db.update_post(yt, state='held', remote_id='R1', remote={'id': 'R1', 'held_from': 'waiting'})
        r = self.post(f'/post/{yt}/cancel', {})
        self.assertEqual(r.json()['state'], 'cancelled')
        self.assertIn(('cancel', yt), self.fakes['youtube'].calls)    # the private video comes off YouTube too


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestPages(Base):
    """0.16: long lists come in pages. Posted is read one page at a time from the server; the Queue sends every post."""

    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient
        from postkaro import server
        key = paths.app_info()['key']
        self.c = TestClient(server.make_app(), base_url=f"http://127.0.0.1:{paths.app_info()['port']}")
        self.c.cookies.set('pk', key)
        self.h = {'X-PostKaro': key}
        self.connect_all()
        self.bid = kit.import_kit(clipkaro_project(self.tmp))

    def many(self, n, state):
        """n more clips of the video, each with a YouTube, Instagram and Facebook post in this state (3n posts)."""
        t = db.now()
        for no in range(100, 100 + n):
            cid = db.run('INSERT INTO clips (batch_id, no, file, duration, size, title) VALUES (?,?,?,?,?,?)',
                         (self.bid, no, 'x.mp4', 30, 1000, f'Clip {no}'))
            for k, plat in enumerate(('youtube', 'instagram', 'facebook')):
                db.run('INSERT INTO posts (clip_id, platform, state, when_utc, posted_at, updated) VALUES (?,?,?,?,?,?)',
                       (cid, plat, state, db.iso(t + timedelta(minutes=no)), db.iso(t), db.iso(t)))   # equal times

    def test_posted_pages_do_not_overlap_or_skip(self):
        self.many(9, 'live')                                       # 27 live posts, all with the same time
        seen = []
        for offset in (0, 10, 20):
            r = self.c.get(f'/api/posted?show=live&limit=10&offset={offset}').json()
            self.assertEqual(r['total'], 27)
            seen += [p['id'] for p in r['posts']]
        self.assertEqual(len(seen), 27)
        self.assertEqual(len(set(seen)), 27)                        # the id keeps equal times in one order
        self.assertEqual(self.c.get('/api/posted?offset=x').status_code, 400)

    def test_the_queue_is_not_cut_at_300(self):
        self.many(110, 'scheduled')                                # 330 waiting posts
        self.assertEqual(len(self.c.get('/api/queue').json()), 330)


@unittest.skipUnless(HAS_FFMPEG, 'needs ffmpeg to make test videos')
class TestLimits(Base):
    """0.18: an account's limit (YouTube's daily uploads, Meta's guard against posting too often) makes its posts
    wait instead of fail; a clip file that is gone fails in plain words; "Retry failed" sends failed posts again."""
    NOW = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)

    def setUp(self):
        super().setUp()
        self.connect_all()
        self.bid = kit.import_kit(clipkaro_project(self.tmp))
        self.ids = {(r['platform'], r['no']): r['id'] for r in
                    db.rows('SELECT p.id, p.platform, c.no FROM posts p JOIN clips c ON c.id=p.clip_id')}
        from unittest import mock
        self.sent = []
        patcher = mock.patch.object(worker.notify, 'send', side_effect=lambda text, **k: self.sent.append(text))
        patcher.start()
        self.addCleanup(patcher.stop)

    def sched(self, plat, no, when):
        db.update_post(self.ids[(plat, no)], state='scheduled', when_utc=db.iso(when) if when else None)
        return self.ids[(plat, no)]

    def tick(self, now):
        for f in self.fakes.values():
            f.now = now
        worker.tick(now)

    def limit(self):
        return PlatformError("Your channel reached YouTube's daily upload limit.", wait=timedelta(hours=3))

    def test_daily_limit_makes_the_account_wait(self):
        """The first upload hits the limit: it and the channel's next post wait 3 hours without another try (each
        refused upload costs quota), one notification; then both go up and the limit is forgotten."""
        yt = self.fakes['youtube']
        a, b = self.sched('youtube', 1, self.NOW + timedelta(hours=5)), self.sched('youtube', 2, self.NOW + timedelta(hours=6))
        yt.fail_upload = [self.limit()]
        self.tick(self.NOW)
        self.assertEqual(len([c for c in yt.calls if c[0] == 'upload']), 1)
        for pid in (a, b):
            p = db.post(pid)
            self.assertEqual(p['state'], 'scheduled')
            self.assertTrue(p['error'].startswith(worker.WAIT_TAG), p['error'])
            self.assertIn('tries again at', p['error'])
            self.assertEqual(db.parse(p['next_try']), self.NOW + timedelta(hours=3))
            self.assertEqual(p['attempts'], 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn('daily upload limit', self.sent[0])
        self.tick(self.NOW + timedelta(hours=1))                     # still waiting: no try at all
        self.assertEqual(len([c for c in yt.calls if c[0] == 'upload']), 1)
        self.tick(self.NOW + timedelta(hours=3, minutes=1))
        self.assertEqual({db.post(a)['state'], db.post(b)['state']}, {'processing'})
        self.assertIsNone(db.post(b)['error'])
        acc = db.post_account(db.post(a))
        self.assertFalse(any(k.startswith('limit_') for k in acc['extra']))
        other = self.sched('facebook', 1, None)                        # another account never waited
        self.tick(self.NOW + timedelta(hours=3, minutes=2))
        self.assertEqual(db.post(other)['state'], 'processing')

    def test_a_limit_hit_again_notifies_once(self):
        yt = self.fakes['youtube']
        self.sched('youtube', 1, self.NOW + timedelta(days=1))
        yt.fail_upload = [self.limit(), self.limit()]
        self.tick(self.NOW)
        self.tick(self.NOW + timedelta(hours=3, minutes=1))           # tried again: still at the limit
        self.assertEqual(len([c for c in yt.calls if c[0] == 'upload']), 2)
        self.assertEqual(len(self.sent), 1)

    def test_kept_back_past_its_time_is_missed_with_the_reason(self):
        self.fakes['youtube'].fail_upload = [self.limit()]
        pid = self.sched('youtube', 1, self.NOW + timedelta(hours=1))
        self.tick(self.NOW)
        self.tick(self.NOW + timedelta(hours=3, minutes=1))           # its time passed while it waited
        self.assertEqual(db.post(pid)['state'], 'missed')
        log = ' '.join(r['text'] for r in db.rows('SELECT text FROM events WHERE post_id=?', (pid,)))
        self.assertIn('a limit on the account kept it back', log)
        self.assertIn('daily limit', self.sent[-1])
        self.assertNotIn('laptop was off', self.sent[-1])

    def test_instagram_waits_at_publish_too(self):
        ig = self.fakes['instagram']
        pid = self.sched('instagram', 1, self.NOW + timedelta(hours=1))
        self.tick(self.NOW)
        self.tick(self.NOW + timedelta(minutes=1))
        self.assertEqual(db.post(pid)['state'], 'waiting')
        ig.publish = lambda post, account: (_ for _ in ()).throw(
            PlatformError('This Instagram account reached its limit of posts in 24 hours.', wait=timedelta(hours=2)))
        self.tick(self.NOW + timedelta(hours=1, seconds=10))
        p = db.post(pid)
        self.assertEqual((p['state'], db.parse(p['next_try'])), ('waiting', self.NOW + timedelta(hours=3, seconds=10)))

    def test_clip_file_gone_fails_plainly(self):
        pid = self.sched('youtube', 1, None)
        Path(db.post_full(pid)['clip']['file']).unlink()
        self.tick(self.NOW)
        p = db.post(pid)
        self.assertEqual(p['state'], 'failed')
        self.assertIn("video file is gone", p['error'])
        self.assertNotIn('Unexpected', p['error'])
        self.assertEqual(self.fakes['youtube'].calls, [])              # no upload tried, no retries

    def test_platform_errors_that_are_limits(self):
        from postkaro.platforms import meta, youtube
        spam = meta._err({'code': 368, 'message': 'We limit how often you can post, comment or do other things'})
        self.assertEqual((spam.wait, spam.retry), (meta.SPAM_LIMIT_WAIT, False))
        self.assertEqual(meta._err({'code': 9, 'error_subcode': 2207042, 'message': 'x'}).wait, meta.IG_LIMIT_WAIT)
        busy = meta._err({'code': 4, 'message': 'Application request limit reached'})
        self.assertEqual((busy.wait, busy.retry), (None, True))       # an API call limit: the quick retries, as before
        from googleapiclient.errors import HttpError
        from types import SimpleNamespace

        def http(reason):
            return HttpError(SimpleNamespace(status=403, reason='Forbidden'),
                             json.dumps({'error': {'errors': [{'reason': reason}]}}).encode())
        self.assertEqual(youtube._err(http('uploadLimitExceeded')).wait, youtube.UPLOAD_LIMIT_WAIT)
        q = youtube._err(http('quotaExceeded')).wait
        self.assertTrue(timedelta(0) < q <= timedelta(hours=24, minutes=5))
        self.assertIsNone(youtube._err(http('forbidden')).wait)

    def test_retry_failed_posts(self):
        """Keep (refused when a time passed), one every N minutes (the first at the start; uploads start again), back
        to drafts; a post whose clip file is gone is left failed with the reason."""
        from postkaro import hold
        now = db.now().replace(second=0, microsecond=0)
        a, b = self.ids[('youtube', 1)], self.ids[('youtube', 2)]
        db.update_post(a, state='failed', error='x', remote_id='R1', when_utc=db.iso(now - timedelta(hours=1)))
        db.update_post(b, state='failed', error='y', when_utc=db.iso(now + timedelta(minutes=30)))
        self.assertEqual(hold.ids_for(self.bid, state='failed'), [a, b])
        with self.assertRaises(ValueError):
            hold.retry([a, b], 'keep', now=now)
        self.assertEqual(db.post(a)['state'], 'failed')                # nothing changed
        start = now + timedelta(hours=2)
        r = hold.retry([a, b], 'every', start, now=now, every=90)
        self.assertEqual((r['retried'], r['failed']), (2, []))
        pa, pb = db.post(a), db.post(b)
        self.assertEqual((pa['state'], pa['remote_id'], pa['error']), ('scheduled', None, None))
        self.assertEqual((db.parse(pa['when_utc']), db.parse(pb['when_utc'])), (start, start + timedelta(minutes=90)))
        db.update_post(a, state='failed')
        Path(db.post_full(b)['clip']['file']).unlink()
        db.update_post(b, state='failed')
        r = hold.retry([a, b], 'every', None, now=now, every=30)
        self.assertEqual(r['retried'], 1)
        self.assertEqual([(f['id'], f['why']) for f in r['failed']], [(b, 'Its video file is gone (deleted or moved).')])
        self.assertEqual((db.post(a)['state'], db.post(a)['when_utc'], db.post(b)['state']), ('scheduled', None, 'failed'))
        r = hold.retry([b], 'drafts', now=now)                          # drafts: always possible
        self.assertEqual((r['retried'], db.post(b)['state']), (1, 'draft'))

    def test_retry_api_and_live_connection_knock(self):
        from starlette.testclient import TestClient
        from postkaro import server
        key = paths.app_info()['key']
        c = TestClient(server.make_app(), base_url=f"http://127.0.0.1:{paths.app_info()['port']}")
        c.cookies.set('pk', key)
        a = self.ids[('facebook', 1)]
        db.update_post(a, state='failed', error='x')
        r = c.post('/api/retry', json={'batch': self.bid, 'mode': 'every', 'every': 30, 'start': None}, headers={'X-PostKaro': key})
        self.assertEqual((r.status_code, r.json()['retried']), (200, 1), r.text)
        self.assertEqual(db.post(a)['state'], 'scheduled')
        b = self.ids[('facebook', 2)]                                    # 0.19: one every 1 day = one posting day
        for pid in (a, b):
            db.update_post(pid, state='failed', error='x')
        settings.save({'posting_hours': {'on': True, 'from': '00:00', 'to': '12:00'}})
        start = settings.to_local(db.now() + timedelta(days=2)).split('T')[0] + 'T01:00'
        r = c.post('/api/retry', json={'ids': [a, b], 'mode': 'every', 'every_days': 1, 'start': start}, headers={'X-PostKaro': key})
        self.assertEqual((r.status_code, r.json()['retried']), (200, 2), r.text)
        self.assertEqual([db.post(i)['when_utc'] for i in (a, b)],
                         [db.iso(settings.from_local(start)), db.iso(settings.from_local(start) + timedelta(days=1))])
        r = c.post('/api/retry', json={'all': True, 'mode': 'sideways'}, headers={'X-PostKaro': key})
        self.assertEqual(r.json()['retried'], 0)                         # nothing failed any more
        r = c.get('/', headers={'Upgrade': 'websocket', 'Connection': 'Upgrade', 'Origin': 'chrome-extension://abc'})
        self.assertEqual(r.status_code, 400)                              # said no at once, quietly
        self.assertTrue(server.QuietUpgrades().filter(type('R', (), {'getMessage': lambda s: 'Unsupported upgrade request.'})()) is False)

    def test_one_every_needs_a_gap_and_a_start_ahead(self):
        from postkaro import hold
        now = db.now().replace(second=0, microsecond=0)
        posts = [{'id': 1}, {'id': 2}, {'id': 3}]
        self.assertEqual(hold.every_times(posts, 45, None, now), {1: None, 2: now + timedelta(minutes=45),
                                                                  3: now + timedelta(minutes=90)})
        for bad in (0, None):
            with self.assertRaisesRegex(ValueError, 'at least 1 minute'):
                hold.every_times(posts, bad, None, now)
        with self.assertRaisesRegex(ValueError, 'has not passed'):
            hold.every_times(posts, 30, now - timedelta(hours=1), now)

    def test_posted_sorted_by_views(self):
        """?sort=views: most views first (each post's best reading), posts without numbers after, pages kept apart."""
        from starlette.testclient import TestClient
        from postkaro import server
        key = paths.app_info()['key']
        c = TestClient(server.make_app(), base_url=f"http://127.0.0.1:{paths.app_info()['port']}")
        c.cookies.set('pk', key)
        a, b, d = self.ids[('youtube', 1)], self.ids[('youtube', 2)], self.ids[('facebook', 1)]
        for pid in (a, b, d):
            db.update_post(pid, state='live', remote_id=f'R{pid}', posted_at=db.iso(db.now()))
        add = lambda pid, age, views: db.run('INSERT INTO stats (post_id, taken, age_days, data) VALUES (?, ?, ?, ?)',
                                             (pid, db.iso(db.now()), age, json.dumps({'views': views})))
        add(a, 1, 900)
        add(a, 7, 50)                                                   # the day-7 reading is the one that counts
        add(b, 7, 300)
        get = lambda q: c.get(f'/api/posted?show=live&{q}', headers={'X-PostKaro': key}).json()['posts']
        self.assertEqual([p['id'] for p in get('sort=views&limit=5')][:3], [b, a, d])
        self.assertEqual([p['id'] for p in get('sort=views&limit=1&offset=1')], [a])
        self.assertEqual(get('sort=views&limit=1')[0]['numbers']['reach'], 300)
