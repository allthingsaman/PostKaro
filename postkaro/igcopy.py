"""0.12.1: a lighter copy of a big clip, made for Instagram only.

Meta error 1363008 ("OIL Error[FILE_NOT_FOUND]") means Instagram's upload server did not finish storing the video
within about 32 seconds of the request that completes the upload. Storing takes longer the bigger the file, and
much longer at Meta's busy hours. Measured on this account (Nov 2026): of 171 Instagram uploads, all 24 under 20 MB
went through first time, against 3 of 16 over 60 MB; YouTube took the same files 241 times without one failure.
Tests on 2026-11-28 sent one 56 MB clip, and copies of it at 24, 17 and 9 MB, both whole and in 4 MB pieces: every
failed request ended at 32.4-33.4 s, and the copies under 17 MB went through when Meta was not at its slowest.

So a clip over LIGHT_OVER goes to Instagram as a copy of about TARGET bytes: the same picture size and frame rate,
H.264 at MIN_KBPS to MAX_KBPS (Instagram re-encodes every Reel to less than that anyway), AAC audio. YouTube and
Facebook always get the original. Settings "ig_light" (on by default) turns it off. The copies live in the data
folder (instagram/), are made once per version of a clip and are removed once Instagram has the upload.
"""
import os
import shutil
import subprocess
import time

from . import paths, settings

LIGHT_OVER = 20_000_000          # bytes: a clip bigger than this goes to Instagram as a lighter copy
TARGET = 16_000_000              # bytes the copy aims for
MIN_KBPS, MAX_KBPS, AUDIO_KBPS = 2500, 5000, 128
KEEP = 3 * 24 * 3600             # seconds a copy left over from an unfinished upload is kept


def _dir():
    d = paths.data_dir() / 'instagram'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _seconds(path, known=None):
    if known:
        return float(known)
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                       capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


def video_kbps(size_target, seconds):
    """The video bitrate that brings a copy near size_target bytes, kept between MIN_KBPS and MAX_KBPS."""
    total = size_target * 8 / max(seconds, 1) / 1000 * 0.97          # a little room for the MP4 container
    return int(max(MIN_KBPS, min(MAX_KBPS, total - AUDIO_KBPS)))


def file_for(clip):
    """-> (path to send to Instagram, a note for the post or None). The original when it is small enough, when
    the owner switched copies off, or when no copy can be made (no ffmpeg, an error): then it goes as it is."""
    src = clip['file']
    try:
        size, mtime = os.path.getsize(src), int(os.path.getmtime(src))
    except OSError:
        return src, None
    if size <= LIGHT_OVER or not settings.load().get('ig_light', True) or not shutil.which('ffmpeg'):
        return src, None
    prune()
    dest = _dir() / f"{clip.get('id') or 'clip'}-{size}-{mtime}.mp4"
    if not dest.exists():
        tmp = dest.with_suffix('.part.mp4')
        try:
            kbps = video_kbps(TARGET, _seconds(src, clip.get('duration')))
            r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-map', '0:v:0', '-map', '0:a:0?',
                                '-c:v', 'libx264', '-preset', 'medium', '-b:v', f'{kbps}k',
                                '-maxrate', f'{kbps * 3 // 2}k', '-bufsize', f'{kbps * 2}k', '-pix_fmt', 'yuv420p',
                                '-vf', "scale='min(1080,iw)':-2", '-c:a', 'aac', '-b:a', f'{AUDIO_KBPS}k',
                                '-movflags', '+faststart', str(tmp)], capture_output=True, text=True, timeout=900)
            if r.returncode or not tmp.exists() or tmp.stat().st_size >= size:
                tmp.unlink(missing_ok=True)
                return src, None
            os.replace(tmp, dest)
        except (OSError, ValueError, subprocess.SubprocessError):
            tmp.unlink(missing_ok=True)
            return src, None
    return str(dest), (f'Instagram got a lighter copy ({dest.stat().st_size / 1e6:.0f} MB instead of '
                       f'{size / 1e6:.0f} MB): its upload server often drops big files.')


def done(clip):
    """Instagram has the upload: the copies of this clip are not needed any more."""
    if clip.get('id'):
        for f in _dir().glob(f"{clip['id']}-*.mp4"):
            f.unlink(missing_ok=True)


def prune():
    """Copies left over from uploads that never finished, older than KEEP."""
    cutoff = time.time() - KEEP
    for f in _dir().glob('*.mp4'):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass
