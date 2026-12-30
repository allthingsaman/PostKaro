# How PostKaro works (for anyone changing the code)

## The parts

```
run.py / install.py      entry points (run.py always re-runs itself inside .venv)
postkaro/
  cli.py                 the commands: serve, open, link, status, check, service
  server.py              the local web server: the page, its API, video files and stills, login returns
  worker.py              the background loop: moves each post along, checks logins, sends notifications
  kit.py                 reads post.json or a ClipKaro project folder into drafts
  studio.py              the Studio: asks ClipKaro to change one clip and make it again, follows the job
  stats.py               how live posts did: reads their numbers at 1, 3, 7, 28 days (a background thread), and who
                         kept watching the long YouTube videos (0.21)
  planner.py             "Plan for me", "Spread over" and "One every" (spread, with every= since 0.17);
                         posting hours (0.19: hours, advance, between, series)
  rules.py               each platform's limits (errors block, warnings only show)
  db.py                  SQLite: batches, clips, posts, accounts, events (no secrets)
  vault.py               logins and app secrets: an encrypted file, its key in the OS password store
  settings.py            the user's defaults (settings.json), local time helpers
  paths.py               data and config folders, app.json (port + page key)
  service.py             start at login (systemd user service / Windows Run key / macOS LaunchAgent)
  catchup.py             catch up: the missed posts one by one, a gap apart, while the computer is on (0.12)
  hold.py                hold scheduled posts so nothing goes out, and resume them later (0.15)
  igcopy.py              a lighter copy of a big clip for Instagram (0.12.1)
  notify.py              desktop notifications without extra packages
  platforms/
    base.py              what a platform plug-in does: check, upload, poll, publish, update, cancel
    youtube.py           YouTube Data API v3 (Google login with PKCE, own Desktop client)
    meta.py              Instagram Reels + Facebook Page Reels (Graph API v27.0, own Meta app)
web/                     the page: index.html, app.js, style.css (no build step)
tests/                   unittest; fake platforms, no real accounts
```

## A post's life

One post = one clip on one platform. Its states are in `db.py`:

```
draft → scheduled → uploading → processing → waiting → (publishing) → live
                                                    ↘ failed / missed / cancelled
            any of scheduled … waiting, or missed → held → (resume) scheduled / waiting / processing / draft
```

The worker wakes every 20 seconds, and at once after the page schedules something. It handles one post
at a time, so two big uploads never run together.

- **YouTube** (`remote_schedule`): uploads at once as private with `publishAt`. YouTube makes it public
  at the time. The worker then checks that it is public and saves the Shorts link.
- **Facebook** (`remote_schedule`, at most 29 days ahead, at least 12 minutes): `video_reels` start →
  upload → finish with `SCHEDULED`. Facebook publishes it.
- **Instagram** (no remote scheduling):
  - It uploads into a "container" up to 23 hours before the time (a container lives 24 hours).
  - At the time, the worker calls `media_publish`.
  - If the laptop was off at the time, the post becomes `missed`, or goes out at once if the "late"
    setting says so.
  - **Uploads go in 4 MB pieces** (`_rupload_pieces`, 0.12.1): Meta answers 206 for each piece and stores the
    video when the last one arrives; only that storing has to fit in Meta's ~32 s limit (error 1363008 when it
    doesn't). Clips over 20 MB go as a lighter copy of about 16 MB (`igcopy.py`, settings `ig_light`).
  - **Catch up** (`catchup.py`, 0.12): with catch up on, the worker sends the missed posts at the start of each
    round, oldest first: on each Instagram account the first at once, then each next one a gap after the last one
    started (0.12.1: also while an earlier one is still retrying; it keeps retrying on its own times), never
    inside the gap of the owner's own scheduled posts on that account, and under 100 posts in 24 hours. A missed
    post whose upload is under 23 hours old is published without a new upload. YouTube and Facebook missed posts
    get real times one gap apart at once. Its state is `settings.json` → `catchup`; settings are written whole
    and swapped in, so the page and the worker never read half a file.

**Hold** (`hold.py`, 0.15): `held` is not in `db.ACTIVE`, so the worker and catch up leave a held post alone.
- `hold(ids)` takes each post's lock (the worker's, `worker.lock`), waiting up to `WAIT_BUSY` (120 s) for an upload
  in progress; still busy → reported in `failed`, the post goes out. Scheduled and missed posts (not uploaded)
  only change state.
- An uploaded post (processing / waiting) calls `Platform.hold(post, account)`: True = kept uploaded, False =
  removed. Base: not `remote_schedule` (Instagram) → True, nothing remote to undo (the worker publishes it, and skips
  a held post); `remote_schedule` → `cancel()` → False (Facebook: a scheduled reel can't be unscheduled).
  `YouTube.hold` reads the status: public → PlatformError (can't hold); private with `publishAt` → `videos.update`
  part status with `privacyStatus` private and no `publishAt` (copying `embeddable`, `license`,
  `publicStatsViewable`, which an update would reset), then reads it back; still a time or not private → deleted,
  False. The docs don't say an update without `publishAt` clears it, so the read-back decides. 0.18: the read-back
  tries `READ_BACK_TRIES` (4) times, `READ_BACK_GAP` (2 s) apart, because YouTube can show the old status for a
  moment after an update; every outcome is written in the post's log (kept, refused, or still showing the time).
- Kept uploads store `remote.held_from` (processing / waiting). Removed ones lose `remote_id`, `remote`,
  `prepared_at`, so a resume uploads them again.
- `resume(ids, mode, start)`: `keep` (refused, nothing changed, when a time is under 2 minutes ahead), `move` (first
  at `start` or now, the rest keep their gaps; a time within a minute of now = post at once), `drafts` (a kept
  YouTube upload is deleted). A kept upload on a `remote_schedule` platform gets its time again with `update()`
  (False → `scheduled`, uploaded again); Instagram goes back to `held_from` and the worker's 23-hour rule uploads
  an old container again.
- Changing a held Instagram post's title or text clears its upload (the container has the old text). Cancel of a
  held post with a kept upload removes it on the platform.
- API: `POST /api/hold {batch | all | ids}` → `{held, removed, failed}`; `POST /api/resume {batch | all | ids,
  mode, start}` → `{resumed, failed}` (400 with the reason for keep with a passed time or a past start).

**Pages** (`web/app.js`, 0.16): `pagerHTML(list, kind, total, label)` draws the bar (nothing at 20 or fewer),
`pageItems` takes a page's rows, `pageAt[list]` holds the page while the app is open and `localStorage`
`pk-page-size-<kind>` the size (20, 50, 100). One listener on `#main` turns pages for every list; `pagerDraw[list]`
says what to redraw and where its first row is (keyboard use moves focus there). Posted asks the server for one page
(`/api/posted?limit=&offset=`, ordered `updated DESC, id DESC` so pages never overlap); the Queue gets every post
(no 300 cap since 0.16) and pages them itself; the videos and Studio page their lists in the page. A video's clips
are all drawn and the ones off the page are `hidden`, because Schedule's window, Spread, the batch bar, the Schedule
count and Preview read every clip from the page.

**When** (`web/app.js`, 0.17): the video page's "All clips of this video" panel has a When row (`whenRow`,
`wireWhen`) and a Where row (the per-platform switches and accounts). When is a segmented choice: Spread over
(`POST /api/batch/{id}/spread {minutes, start}`: the time divided by the clips), One every (`{every, start}`: the gap
itself, at least 1 minute) and Plan for me (`POST /api/batch/{id}/plan`). Both spread forms answer `{clips, gap,
first, last, instagram, warnings}`. `whenSays()` writes what Fill in times will do from the page as it is (the
ticked drafts, the gap, the start), since 0.20.2 as a few labelled facts (`whenFacts()`: first, last, between clips,
posting hours); the choice and its numbers are kept in `localStorage` `pk-when`, the start is
not (a time passes). The pinned header keeps only the title, Hold and Schedule.

**After my last post** (0.20.2) goes by the YouTube channel. `GET /api/batch/{id}` answers `last_posts`: for each
YouTube channel id, its latest YouTube post still on its way, from any video (`server.last_posts()`; a post without
its own channel counts for the default one; a channel with nothing scheduled is left out). `lastPost()` in `app.js`
picks from it by the channels of the video's YouTube drafts as they are on the page (the ticked ones first; clips on
several channels: the latest of those). `followLast()` draws the line and hides it when there is none, and moves a
Starting that was filled in with the button; it runs on every change of a switch, a channel, the gap or the way.
Instagram and Facebook never decide it. `last_post` (the latest post anywhere) is used only when no YouTube channel is
connected.

**A clip's times** (0.20.3): a draft clip shows one box, Time for all platforms, while its platforms share a time.
`refreshHints()` puts the class `one-time` on such a clip, which hides the platforms' own boxes (they stay in the page
and keep their values: Schedule's window and the saves read them). **Different times** opens them, and they show by
themselves when the times differ. The rule for the whole card: say a thing once, and a note only when it needs a look.
So the counters show on focus or when over, a platform's box has a hint only for no time, a passed time or one outside
the posting hours, and a posted clip shows no "fix this first" messages.

**Posting hours** (0.19, settings `posting_hours: {on, from, to}`): the hours of the day PostKaro may put posts in.
`planner.hours(s)` gives them as `Hours(start minute, length, zone)` or None when off. `planner.advance(t, gap, h)`
moves a time on by `gap` of posting time (outside the hours it first moves to the next start; the clock stops while
they are closed; the start is inside and the end is not), and `planner.between(a, b, h)` counts the posting time
from a to b. Both work on the local clock of the owner's zone. `planner.series()` gives a row of times from these
(the first is None, "go at Schedule", only when now is inside the hours), used by `spread()` and by
`hold.every_times()` (Retry). `hold.new_times()` (Resume's Move) keeps the posting-time gaps. `day_times()` (Plan for
me) adds no extra time outside the hours. The spread and retry APIs take `{days}` / `{every_days}` as well: a day is
one stretch of posting hours (`planner.day_minutes`), 24 hours without them; spread answers `hours: {from, to}` or
None. The page does the same arithmetic in `app.js` (`postingHours`, `advMin`, `advanceLocal`, `betweenLocal`) for
the facts under the When choices, After my last post, and the Resume and Retry window. `PUT /api/settings` refuses
posting hours that are not two different times of day. A time typed by hand is never moved: the page only warns
(0.19.1, `offHours()`): under a clip's time boxes (once, under the main box, when every platform shares the time),
in Pick a new time, and in the Schedule window (one notice, and the times marked). On the Accounts page (0.20.1),
`hoursNote()` writes the hours in words under the boxes as they change (`clock12()`: 12:00 noon and 12:00 midnight
said in words), with the hours a day; under 8 hours it is marked, and a To of 12:00 adds the noon hint. Saving
changed hours shows that line again in the toast, with how to move posts already scheduled (Hold, then Resume, Move).

**YouTube category** (0.20): `youtube_category` is the default, and `youtube_categories` maps a channel's
`account_id` (its YouTube channel id, which stays the same on a reconnect) to its own category id; '' or a missing
channel means the default. `settings.youtube_category(s, account_id)` gives the category, and `youtube.upload()`
sends it as `categoryId` for the post's channel. `update()` keeps the category a video already has. `PUT
/api/settings` keeps only digits or '' in the map, and refuses a default that is not a category id. The Accounts
page (`catRow()`) shows one box per channel once two or more are connected (or one has its own); "Same as default"
names the default and follows it when the default changes. YouTube's categories for India (`videoCategories.list`,
regionCode IN, checked 19 Dec 2026) have no combined one; the game's name has no field in the API.

**Errors** come back from the plug-ins as `PlatformError`:
- `retry=True`: tried again after 1, 5 and 15 minutes, then the post fails.
- `login=True`: the account is marked broken and the post fails with "reconnect".
- `wait=timedelta` (0.18): an account-wide limit. See **Limits** below.
- anything else: the post fails at once with the plain-word message.

**Limits** (`worker.py`, 0.18): a `PlatformError` with `wait` doesn't fail the post. `hit_limit()` saves
`limit_until`, `limit_why` and `limit_since` in the account's `extra`, moves the post one step back (an upload to
`scheduled`, a publish to `waiting`) and sends one notification per limit (a new one only after the limit was
cleared). Before each upload or publish, `wait_limit()` checks the account: while `limit_until` is ahead, the post
gets `next_try` = that time and an error starting with `WAIT_TAG` ("Waiting: …, PostKaro tries again at …"); the page
shows such posts as "Waiting for a limit". A successful upload or publish on that account clears the limit
(`clear_limit`). A post kept back past its own time becomes `missed` with the reason. The waits:
- YouTube `uploadLimitExceeded` (the channel's daily upload limit): 3 hours (`UPLOAD_LIMIT_WAIT`).
- YouTube `quotaExceeded` (the Google project's 100 `videos.insert` a day): until 00:05 US Pacific time.
- Meta code 9 / subcode 2207042 (Instagram's posts in 24 hours): 2 hours.
- Meta code 368 or "We limit how often" (Meta's spam guard): 1 hour.

**A clip file that is gone** (0.18): `missing_file()` checks before each upload and fails the post at once with
plain words (no retries). `listing()` sends no thumbnail for such a clip, so the page draws an empty box instead of
a broken picture.

**Retry failed** (`hold.retry`, 0.18): `POST /api/retry {batch | all | ids, mode, start, every}` → `{retried,
failed}`. Modes: `keep` (as resume), `every` (`every_times`: in their order, `every` minutes apart, the first at
`start` or now; failed posts can be weeks apart, so their old gaps mean nothing), `drafts`. Each post is cleared
(`remote_id`, `remote`, `prepared_at`, `attempts`, `next_try`, `error`) so it is uploaded again from the start. With
keep or every, a post whose clip file is gone stays failed and is listed in `failed`.

**Posted sorted by views** (`server.by_views`, 0.18): `/api/posted?sort=views` orders the posts by the reach of each
one's best reading (as the page shows it), posts without readings last, newest first among equals, then takes the
page's slice. The page keeps the choice in `localStorage` `pk-posted-sort`.

**Changing a post that is already uploaded:**
- YouTube changes it in place (`videos.update`).
- Instagram and Facebook remove it and upload it again (`update()` returns False).

## Watching a clip big (`web/app.js`, `previewClip`)
- **Preview**, under each clip's video, plays it large in the middle of the screen.
- **Previous / Next** (or the left and right arrow keys) go through the video's clips; Esc or a click
  on the dark area closes it.
- **Use this frame as thumbnail** works there too: pause on the frame you want, then press it.

## Custom thumbnails (`covers.py`)
- **One per clip.** A frame (ffmpeg grabs it at the chosen second) or an uploaded JPG/PNG/WebP (turned into
  a JPEG, longest side at most 1920 px). Kept in the data folder (`covers/`), with a version number.
- **YouTube:** `thumbnails.set` once the video has finished processing (Shorts too); 50 quota units.
  The channel must have custom thumbnails switched on (a phone-verified channel).
- **Facebook:** `POST /{video-id}/thumbnails` with `is_preferred=true`. It needs the
  `pages_manage_engagement` and `pages_read_user_content` permissions (added in 0.3: press Reconnect once).
- **Instagram:** only a frame, sent as `thumb_offset` with the upload. Changing the thumbnail of an upload
  that is waiting for its time makes it upload again.
- `worker.touch_cover` sets it when the video is ready, and again if the thumbnail changes before the post
  goes live. A problem never stops a post: it becomes a note on the post (shown in amber).

## Starting at login, shutdowns and restarts (`service.py`)

PostKaro is one background program (`run.py serve`: the web server, plus the worker and stats threads that
`server.lifespan` starts). It is set up once and then starts at every login; it does not run across a shutdown.

**Set up once:** `install.py` ends with `run.py service on` (`service.install()`), unless `--no-service`.
- **Linux:** writes `~/.config/systemd/user/postkaro.service` (`ExecStart=.venv/bin/python run.py serve`,
  `Restart=on-failure`, `RestartSec=10`, `After=`/`PartOf=`/`WantedBy=graphical-session.target`, or
  `default.target` when no graphical session is active), then `daemon-reload` and `enable --now`. It starts with
  the desktop session, after the keyring is unlocked. No lingering, so it doesn't run at the login screen.
  Logs: `journalctl --user -u postkaro`.
- **macOS:** writes the LaunchAgent `~/Library/LaunchAgents/com.postkaro.helper.plist` (`RunAtLoad`,
  `KeepAlive` `{SuccessfulExit: false}`: it starts again after a crash) and `launchctl bootstrap`s it. Logs:
  `~/Library/Logs/postkaro/`.
- **Windows:** a `PostKaro` value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
  (`.venv\Scripts\pythonw.exe run.py serve`: no console window, no admin rights), and `start_background()` starts
  it at once. Nothing restarts it after a crash; `run.py open` does.

**`run.py open`** (`service.start_background()`): if `/health` doesn't answer, it starts PostKaro (Linux
`systemctl --user start`, macOS `launchctl kickstart`, otherwise a detached process logging to `postkaro.log` in
the data folder), then opens the page link with the key. The page itself never starts PostKaro; the browser only
talks to the running program at `127.0.0.1:<port>`.

**`run.py service off`** (`service.uninstall()`): Linux `disable --now` (stops it) and removes the unit; macOS
`launchctl bootout` (stops it) and removes the plist; Windows removes the Run value only (the running process
goes on until logout). So `service off` then `service on` restarts it on Linux and macOS.

**Across a shutdown nothing is lost,** because everything lives on disk: the database (queue, history, states),
`settings.json` (including catch up's state) and the logins (`vault.py`). At the next start the worker carries on:
- a post left in `uploading` by the shutdown goes back to `scheduled` and uploads again;
- a scheduled post whose time passed while the computer was off becomes `missed` (or goes out at once if the
  "late" setting says so), and catch up, if it is on, sends it in its turn.

**Updates:** files under `web/` reach the page on a normal reload (`server.asset_version()` puts the files'
modification time in their `?v=`). Python changes need a restart: `service off` then `service on`, or on Linux
`systemctl --user restart postkaro`. Restart when the Queue page shows nothing Uploading or Processing; an upload
cut off by the restart just starts again.

## Logins

**Where they are kept** (`vault.py`): one Fernet-encrypted file in the data folder. Its key sits in the OS
password store through `keyring`.
- Only a short key goes into the password store, because Windows can't hold big entries.
- Every call to the password store has a 30-second limit, so a locked keyring can't freeze the app.
- With no password store at all, the key goes into a user-only file, and the Accounts page says so.

**YouTube:**
- The user's own Google project and "Desktop app" client.
- Google's login page returns to `http://127.0.0.1:<port>/`.
- Uses PKCE and offline access, with the `youtube` scope (upload, change and delete).

**Meta:**
- The user's own app, with Facebook Login: in Development mode while connecting (Meta allows the `http://localhost`
  address there), then Live, because Facebook shows a Development app's Reels only to the app's own people.
- Meta's login page returns to `http://localhost:<port>/oauth/meta`.
- After login: a long-lived user key (about 60 days) for Instagram, and a Page key (no end date) for
  Facebook.
- `debug_token` gives the end dates, and the Accounts page warns 7 days and 1 day before.

**Health check:** every 6 hours, and with "Check now", each plug-in's `check()` asks the platform "who
am I?".

## The page's safety

- **Listens on 127.0.0.1 only**, and checks the Host header (127.0.0.1 or localhost with the right
  port).
- **A key in `app.json`.** The link carries it once (`?k=`). Then a cookie keeps it (HttpOnly,
  SameSite=Strict).
- **Every change also needs:**
  - the key in an `X-PostKaro` header;
  - no foreign `Origin`;
  - `Sec-Fetch-Site: same-origin`.
- **Login returns are checked by their one-time `state` value.** The cookie isn't sent on a return from
  another site, so it can't do that job.
- **Secrets never go to the page.** The page only sees "connected".
- **No live connections** (0.18, `NoLiveConnection`): PostKaro has no WebSocket. A request asking for one gets a 400
  at once, and the terminal or journal shows one line a day with its origin and path, so the program that keeps
  asking can be found. The `QuietUpgrades` log filter drops uvicorn's own line for each such request.

## ClipKaro ↔ PostKaro

- **What ClipKaro hands over:** `output/<project>/post.json` ([post-kit.md](post-kit.md)).
- **How ClipKaro finds PostKaro:** through `app.json` in PostKaro's config folder:

  | OS | Folder |
  |---|---|
  | Linux | `~/.config/postkaro` |
  | macOS | `~/Library/Application Support/postkaro` |
  | Windows | `%LOCALAPPDATA%\postkaro` |

- **The link:** ClipKaro runs `python run.py link <project folder>` inside PostKaro, and prints the link
  it gets back.
- **Which account gets the clips (0.13, `kit.auto_accounts`):** when a video is added, its new posts get the
  account named like its brand (ClipKaro's `output/<project>/kit.json`, `"brand"`, ClipKaro 2.16), or, with no
  brand, like the channel of the YouTube video it came from (`source.url` on YouTube; a Twitch or Kick stream's
  channel never counts). Names are compared without case, spaces or dots: the same name (or Instagram
  username) first, else the one account whose name holds the word (4 letters or more). Two possible accounts,
  or none: no pick, the post follows the default (`account` NULL). A brand that matches nothing never falls
  back to the channel. Posts already there keep their account on a re-import. The batch page gets `auto`
  (`by`, `word`, the matched account per platform) and shows it in the top bar.
- **The warnings (0.13.1, `web/app.js`):** the top bar (`batchTo`) puts an ink warning under a platform when an
  account named like the brand / channel is connected but some drafts go to another one, with their clip
  numbers. Schedule's window (`schedConfirmHTML`, read from the ticked draft boxes on the page, so it shows unsaved
  picks too) lists when (now / first / last / gap / how soon), where (per platform: count, accounts, Mixed), the
  warnings (brand mismatch, brand with no account, Mixed, passed times, a gone account) and every post by time.
  "Post now" on one clip keeps its short question.
- **One account for every clip** (0.13): `POST /api/batch/{id}/account {platform, account}` sets it on every
  draft of the video's clips that aren't removed; the default account is saved as NULL (follows the default),
  as a pick in one clip's box is. Scheduled and live posts keep theirs.

## The Studio (`studio.py`, 0.9)
A batch whose kit is a ClipKaro project folder (`<ClipKaro>/output/<project>`, with `clipper/studio.py` there)
can be fixed on the Studio page. PostKaro does no video work: `GET /api/studio/clip/{id}` runs
`python <ClipKaro>/run.py studio <project> --clip N` (JSON: start/end and the words around them, the captions,
framing, emojis, sounds); `POST .../apply {changes}` and `.../undo` start a job in a thread that runs
`studio --apply -` (changes on stdin) or `--undo` and reads its `STEP` / `RESULT` lines; `GET /api/studio/job/{id}`
is what the page polls; `GET /api/studio/clip/{id}/lines?from=&to=` or `?q=` gives transcript lines for "Add a
moment" (0.9.1; `studio --lines` / `--find`, at most 15 minutes at a time). A clip's b-roll pieces (ClipKaro v2.14)
come in the clip's `broll` list and are switched off with `broll_off` (0.10.1). What ClipKaro added to a gaming
clip (a meme, a large face, a grey moment ...) comes in `decor` and is switched off with `decor_off` (0.22.0); an
older ClipKaro sends no `decor`, so the panel isn't there. A clip that opens on a hook said
later (ClipKaro v2.18) comes with `order` (`move`, `twice`, `reorder`; `plain` otherwise), `order_label` and
`can_hook_order`; the "Open on the hook" switch sends `{"order": "normal"}` or `{"order": "hook"}` (0.18.1). One job per clip at a time (ClipKaro also locks the video). A change is refused while
a post of the clip is uploading, processing, waiting or publishing (the platform has the old copy: cancel
first); live posts are only mentioned. After a job: the clip's length and size are read again and a "frame"
thumbnail is made again from the new video; the clip's media and still URLs carry the file's time (`?v=`), so
the browser never shows the old video.

## How posts did (`stats.py`, 0.10)
A second background thread (`StatsWorker`, every 10 minutes, at most 25 posts a round, so posting is never held
up and the APIs stay calm) reads each live post at about 1, 3, 7 and 28 days (`CHECKPOINTS`; a post never read
before is read once, older ones too). Each platform's `stats()` returns basic counts always and the rest when
the login allows it, with `missing: [{what, fix: enable | reconnect | later, link}]` otherwise:
- YouTube: `videos.list` statistics (views, likes, comments); the YouTube Analytics API over the first 7 days
  (`engagedViews`, `averageViewPercentage`, `averageViewDuration`, `shares`, `subscribersGained`), which needs
  the API enabled in the Google project and the `yt-analytics.readonly` permission (asked at Connect since 0.10;
  an older login keeps working with its own permissions: it is refreshed with them, never with the new list).
- Instagram (the published reel's `media_id`): `like_count`, `comments_count`; insights `views`, `reach`,
  `shares`, `saved`, `ig_reels_avg_watch_time`, `reels_skip_rate` with `instagram_manage_insights`.
- Facebook (the reel's video id, Page token): likes and comments summaries; `video_insights`
  `fb_reels_total_plays`, `blue_reels_play_count`, `post_video_avg_time_watched`, `post_video_social_actions`
  (comments and shares together), `post_video_followers` with `read_insights`. (`post_impressions_unique` no
  longer exists for reels: checked 23 November 2026.) An unknown metric is skipped, not fatal.
Readings go into the `stats` table (post, time, age in days, JSON). `stats.numbers()` turns the reading closest to
day 7 into the three numbers ClipKaro learns from (reach, watched %, shares per 1,000 views; likes and comments
per 1,000 stand in until shares can be read); `run.py stats --json` hands every live post's best reading to
ClipKaro; `stats.gaps()` says once per platform what is missing and how to unlock it (Posted shows it).
**YouTube's first 7 days (0.21.1)** start at the video's `publishedAt` (kept as `week.from`), on US Pacific dates, which
is how YouTube Analytics files its days (`_pacific_day()`). Before, they started at the UTC date of `posted_at`, the
moment PostKaro *saw* the post live, and lost the first hours of many posts. `best()` takes the latest reading with such
a week, because the report is 2 to 3 days late and the day 28 reading of the same 7 days is fuller; its `age_days` is
then the days the report covers (7 at most). `lost_hours()` finds posts whose weeks were all read the old way (no
`from`), and `due()` puts them behind the normal readings: once each, 3 tries 12 hours apart when no week comes back.
Old readings stay in the table.
When YouTube's 7-day report has no views but `videos.list` counts some (a Short with very few views, or a
reading before the report is ready), `numbers()` uses the counter's views, likes and comments, with no watched %
or shares, instead of a wrong 0 (0.14.2).
`gaps()` (0.14.3) shows a gap only while it lasts: an old post is read again only at its next checkpoint, so its
latest reading can predate the fix. A gap is left out once a newer good reading of the same login has those numbers
(`login_of`: the YouTube Analytics API is per Google project, so any channel's reading counts; a Reconnect is per
YouTube channel or per Meta login; a post with no recorded account counts for the whole platform).
**Who kept watching (0.21, for EditKaro).** After the numbers, the same thread reads the curve of each live YouTube
video over 3 minutes (`CURVE_OVER`) at 3, 7 and 28 days (`CURVE_DAYS`; YouTube's data is 2 to 3 days late, so day 1
has none). `YouTube.curve()` makes one request to the YouTube Analytics API: dimension `elapsedVideoTimeRatio`, one
video, from a day before it went live (its planned time, when PostKaro saw it live later) until today. So each curve holds everything
since the upload, and a later one replaces an earlier one. The table `curves` (post, time, age in days, JSON) holds:
- `points`: 100, or 0 with a `note` when there are not enough viewers. That is an answer, not an error.
- `plays`: how many plays it is based on: the sum of `started`, within 1% of YouTube's `engagedViews`. Plays, not
  people: someone who comes back counts again.
- lists of 100: `at` (0.01 to 1.0, the END of each hundredth of the video), `watching` (the share still watching; over
  1 where people go back), `relative` (0 to 1 against YouTube videos of about this length, 0.5 = the middle),
  `started`, `stopped`, `seen` (plays that began, ended or passed there).
- `error` when it couldn't be read. That doesn't use up the day: `curves_due()` asks again after 12 hours
  (`AGAIN`) until the video is 35 days old. A video older than that gets one try.

`run.py stats --json --curves` adds `curves` (oldest first, an empty list where there is none) to each post; without
`--curves` the answer is the one ClipKaro always got. A platform says it has curves with `curves = True`.
Checked with real requests (30 December 2026): the five metrics go in one request, but views can't be asked with
them (error 400); YouTube answers 500 at times, so the request is repeated twice; Shorts with up to about 900 engaged
plays had no curve, those from about 1,100 had one.
Measured on the owner's 392 live posts (23 November): YouTube views, likes and comments and Instagram / Facebook
likes and comments read with the existing logins; the rest waits for the API switch and a Reconnect.

## The "Full video" line (0.14, `kit.py`)

- **The line (`kit.full_video_line`):** only when the batch's `source_url` is one YouTube video
  (`kit.youtube_video`: youtu.be, watch, live, shorts; never a channel page, a Twitch or Kick link, or a file).
  YouTube and Facebook get `🎬 Full video at <channel> channel: <link>`; on YouTube the channel is left out when
  the Short goes to the full video's own channel (`kit.same_channel`: the channel id in `channel_url`, else the
  account's name). Instagram gets `🎬 Full video at <channel> channel on YouTube: "<title>"` (the title before
  "|", 80 characters at most): Instagram makes no link tappable outside the bio. Settings
  `youtube_full_video_line`, `instagram_full_video_line`, `facebook_full_video_line` (all on).
- **Where (`kit.add_line`):** on its own line, above the hashtags at the end of the text (`TAIL_TAGS`), so they
  stay last. `kit.with_full_video` skips a text that has the line (`🎬 Full video` or the link in it) and one
  the line would push over the platform's limit (`rules.LIMITS`).
- **New posts:** `import_kit` adds it to each new post after the kit's own text (ClipKaro's `post.json` always
  has a YouTube description, so the 0.13 line, added only without one, rarely showed). Not for a `kind: long`
  video or a clip with `after`. Posts already there keep their text on a re-import.
- **Posts added before (`kit.add_full_video_lines`, `run.py full-video [--dry]`):** every post in draft,
  scheduled or failed, or missed without an upload (a missed Instagram post with an upload under 23 hours old is
  published as uploaded, so its caption can't change). One `UPDATE ... WHERE state=? AND body IS ?` per post, so
  a text the page or the worker changed meanwhile is left alone. Safe to repeat.
- **No Related video:** a Short's "Related video" (Studio) is not in the YouTube Data API (`videos` has no such
  property), so PostKaro can't set it. A list of Shorts to set by hand was tried in 0.14 and left out at the
  owner's wish.

## Tests

`.venv/bin/python -m unittest discover -s tests`.
- They use a throwaway folder (`POSTKARO_HOME`), a key file instead of the keyring
  (`POSTKARO_VAULT=file`), no notifications, and fake platforms.
- They need ffmpeg to make tiny test videos.

The real platform calls can only be tested with real accounts (docs/connect-accounts.md, Part C).

## The page's look
- **Schedule's window (0.14.1, `schedConfirmHTML`, `fitSched`):** at most one scroll bar. The dialog is a flex
  column no taller than the screen; the list of posts takes the room left and scrolls. When the rest doesn't fit
  (a short screen, many warnings), `fitSched` adds `.sched-tall` on opening and on resize: the window's middle
  scrolls and the list doesn't. `.sched-list` is `position: relative` so its hidden screen-reader names stay inside
  it: before, they were placed against the dialog and stretched it far below its buttons (the empty scroll).
- **Since 0.4 the page looks like a classic ledger** (made with the Hallmark design skill, theme "Loom",
  in its darker "oat" colours): beige paper, dark ink, thin lines, deep indigo, and rounded switches.
  Big headings and numbers use the Libre Caslon serif; everything else uses Hanken Grotesk. The Queue
  is a departures board on an indigo band: each post's time in big figures, one block per day.
- **Three files** in `web/`, loaded in this order:
  - `tokens.css`: the colours, sizes and spacing, all in one place;
  - `base.css`: the basics every page shares (focus ring, text, links);
  - `style.css`: the pieces (buttons, fields, switches, badges, lists, dialogs, toasts), then each page.
- **What each colour means:**
  - indigo: the main button on a page, the default account, anything live, and the Queue board;
  - light buttons with a dark border: every other button;
  - ochre: something that needs you soon (a login running out, the Queue count when posts were missed, the
    Start catch-up button); a light row on the Queue board: a missed post;
  - a dark bar with an ochre sign: a warning to read, such as "this video is not from your channel"; the
    catch-up bar on the Queue is one too;
  - red: failed.
  - YouTube, Instagram and Facebook each keep their own colour, only in their small square marks.
- **Assets are kept in the repo**, so the page never loads anything from the internet:
  - the Libre Caslon Display and Hanken Grotesk fonts: `web/fonts`, SIL Open Font License;
  - the line icons: `web/icons.js`, a few icons from Lucide, ISC licence;
  - the mascot: `web/img`. Since 0.4 only the browser tab icon (`favicon.png`) uses it. `logo.png`,
    `mascot.png` and the old Inter font are no longer used by the page.

## EditKaro ↔ PostKaro: a long video and its teaser (0.11)
EditKaro (the editing app) writes a `post.json` with two clips (see [post-kit.md](post-kit.md)):
- the finished long video, `kind: "long"`, for YouTube and Facebook only: a normal YouTube video (tags, chapters in
  the description, a `watch?v=` link) and a normal Facebook Page video (`graph-video.facebook.com/{page}/videos`,
  Facebook's chunked upload: start, the pieces Facebook asks for, finish with the title, text and publish time);
- the vertical teaser (made by ClipKaro from the finished video), for Instagram only, with `after` pointing at the
  long video's YouTube post. The worker holds the teaser until that video is uploaded (YouTube uploads at once, so
  its id is known early), writes `https://youtu.be/<id>` where the caption says `{youtube_link}`, and moves the
  teaser's time to at least 15 minutes after the video's. If the video fails or is removed, the teaser fails with a
  plain-words reason instead of posting a dead link.
