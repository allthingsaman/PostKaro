"""The review studio (PostKaro 0.9, ClipKaro v2.10): fix a finished clip by clicking, then post it.

The Studio page changes one clip (its start or end, a caption word, the framing, an emoji or a sound) and
renders only that clip again. PostKaro does no video work itself: it calls ClipKaro's own command in the
ClipKaro folder the video came from (`python run.py studio <project> --clip N ...`), which writes the same
clips.json fields Claude writes and runs cut, edit and the quality check for that clip. No Claude usage.

A video can be fixed here when it came from a ClipKaro project folder (…/output/<project>) of a ClipKaro
that has the studio (v2.10 or newer). One render runs at a time per clip; the page follows its steps.

Posts and a changed clip:
  - a draft or a post still waiting for its time (not uploaded yet) simply sends the new file;
  - a post already uploaded but not live yet (or being uploaded) blocks the change: cancel it first, or the
    platform would keep the old copy;
  - a live post stays as it was (the page says so); the fixed clip can be posted again.
"""
import json
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import db, kit

UPLOADED = ('uploading', 'processing', 'waiting', 'publishing')
NAMES = {'youtube': 'YouTube', 'instagram': 'Instagram', 'facebook': 'Facebook'}
JOBS = {}                     # job id -> {'clip', 'state': running | done | failed, 'lines', 'result', 'started'}
RUNNING = {}                  # clip id -> job id
LOCK = threading.Lock()
INFO_TIMEOUT = 120
JOB_TIMEOUT = 1800


class StudioError(ValueError):
    pass


def clipkaro_of(batch):
    """(the ClipKaro folder, the project's name) of a batch, or None when it isn't a ClipKaro project folder."""
    p = Path(batch['kit'])
    folder = p if p.is_dir() else p.parent
    root = folder.parent.parent
    if folder.parent.name != 'output' or not (root / 'run.py').exists() or not (root / 'clipper').is_dir():
        return None
    if not (root / 'clipper' / 'studio.py').exists():
        return None                              # an older ClipKaro: `git pull` there brings the studio
    return root, folder.name


def clip_and_batch(cid):
    c = db.one('SELECT * FROM clips WHERE id=?', (cid,))
    if not c:
        raise StudioError('No such clip.')
    b = db.one('SELECT * FROM batches WHERE id=?', (c['batch_id'],))
    where = clipkaro_of(b) if b else None
    if not where:
        raise StudioError('This video did not come from a ClipKaro project folder with the studio (ClipKaro v2.10 '
                          'or newer): it can only be posted as it is.')
    return c, b, where


def command(where, clip_no, *extra):
    root, project = where
    return [sys.executable, str(root / 'run.py'), 'studio', project, '--clip', str(clip_no), *extra]


def info(cid):
    """What the page shows for one clip: ClipKaro's facts plus the posts' states."""
    c, b, where = clip_and_batch(cid)
    r = subprocess.run(command(where, c['no']), cwd=where[0], capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=INFO_TIMEOUT)
    if r.returncode != 0:
        tail = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()][-3:]
        raise StudioError('ClipKaro could not read this clip: ' + (' '.join(tail) or f'exit {r.returncode}'))
    out = json.loads(r.stdout.strip().splitlines()[-1])
    jid = RUNNING.get(cid)
    out.update(clip_id=cid, batch_id=b['id'], no=c['no'], video_title=b['title'] or b['project'],
               posts=post_states(cid), job=jid if JOBS.get(jid, {}).get('state') == 'running' else None)
    return out


def lines(cid, start=None, end=None, text=None):
    """Transcript lines for "Add a moment" (0.9.1): between two seconds, or the ones that say `text`."""
    c, b, where = clip_and_batch(cid)
    extra = ['--find', text] if text else ['--lines', str(float(start)), str(float(end))]
    r = subprocess.run(command(where, c['no'], *extra), cwd=where[0], capture_output=True, text=True,
                       encoding='utf-8', errors='replace', timeout=INFO_TIMEOUT)
    if r.returncode != 0:
        raise StudioError('ClipKaro could not read the transcript: ' + (r.stdout + r.stderr).strip()[-200:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def post_states(cid):
    return [{'platform': p['platform'], 'state': p['state'], 'url': p['url']}
            for p in db.rows('SELECT platform, state, url FROM posts WHERE clip_id=?', (cid,))]


def blockers(cid):
    """Why the clip can't change now (a post already uploaded, or being uploaded), or ''."""
    busy = [p for p in post_states(cid) if p['state'] in UPLOADED]
    if not busy:
        return ''
    names = ', '.join(sorted({NAMES.get(p['platform'], p['platform']) for p in busy}))
    return (f'This clip is already uploaded to {names} (not live yet). Remove that post first (Queue: Stop upload or Remove from platform), '
            f'fix the clip, '
            f'then schedule it again; otherwise {names} keeps the old copy.')


def start(cid, changes=None, undo=False):
    """Start a render job for one clip; returns its id."""
    c, b, where = clip_and_batch(cid)
    why = blockers(cid)
    if why:
        raise StudioError(why)
    with LOCK:
        if cid in RUNNING and JOBS.get(RUNNING[cid], {}).get('state') == 'running':
            raise StudioError('This clip is being rendered already.')
        jid = uuid.uuid4().hex[:12]
        JOBS[jid] = {'clip': cid, 'state': 'running', 'lines': [], 'steps': [], 'result': None,
                     'started': time.time(), 'undo': undo}
        RUNNING[cid] = jid
    args = ['--undo'] if undo else ['--apply', '-']
    threading.Thread(target=_run, args=(jid, cid, command(where, c['no'], *args), where[0],
                                        None if undo else json.dumps(changes or {})), daemon=True).start()
    return jid


def _run(jid, cid, cmd, cwd, stdin):
    job = JOBS[jid]
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding='utf-8', errors='replace')
        if stdin is not None:
            p.stdin.write(stdin)
        p.stdin.close()
        with p.stdout:                        # each line as it comes: the page shows the steps live
            for line in p.stdout:
                line = line.rstrip()
                if line.startswith('RESULT '):
                    try:
                        job['result'] = json.loads(line[7:])
                    except ValueError:
                        pass
                elif line.startswith('STEP '):
                    job['steps'].append(line[5:])
                elif line.strip():
                    job['lines'].append(line)
                    del job['lines'][:-60]
        p.wait(timeout=JOB_TIMEOUT)
        ok = p.returncode == 0 and bool((job['result'] or {}).get('ok'))
        if ok:
            refresh(cid, job['result'])
        job['state'] = 'done' if ok else 'failed'
    except Exception as e:                    # never leave the page waiting
        job['lines'].append(f'PostKaro: {type(e).__name__}: {e}')
        job['state'] = 'failed'
    finally:
        job['ended'] = time.time()


def refresh(cid, res):
    """The clip changed on disk: its length, size, and a frame thumbnail taken from the new video."""
    from . import covers
    c = db.one('SELECT * FROM clips WHERE id=?', (cid,))
    f = Path((res or {}).get('file') or c['file'])
    if not f.exists():
        return
    db.run('UPDATE clips SET file=?, duration=?, size=? WHERE id=?',
           (str(f), kit.probe_duration(f) or c['duration'], f.stat().st_size, cid))
    if c.get('cover_kind') == 'frame' and c.get('cover_ms') is not None:
        try:
            covers.from_frame(cid, c['cover_ms'] / 1000)
        except covers.CoverError:
            pass


def job_view(jid):
    j = JOBS.get(jid)
    if not j:
        raise StudioError('No such job (PostKaro was restarted?). Open the clip again.')
    return {'id': jid, 'clip': j['clip'], 'state': j['state'], 'steps': j['steps'], 'lines': j['lines'][-12:],
            'result': j['result'],
            'seconds': round((j.get('ended') or time.time()) - j['started'])}
