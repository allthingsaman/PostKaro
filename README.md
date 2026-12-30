<p align="center">
  <img src="https://res.cloudinary.com/amanupadhyay1211/image/upload/f_auto,q_auto,w_600/v1794369701/png_style_sticker_illustration_no_background_tr_ihlxsr.png" alt="PostKaro mascot: the ClipKaro bluebird as a postman in a yellow cap, with a yellow bag full of video cards, sending a film-strip paper plane past three check marks" width="260">
</p>

# PostKaro 📮

**Post your clips to YouTube Shorts, Instagram Reels and your Facebook Page, from your own laptop.**
ClipKaro makes the clips. PostKaro posts them. It also works with any ClipKaro project folder.

> 💡 **Use it smartly:** [BE-SMART-USER.md](BE-SMART-USER.md) shows the right times for each situation, the
> platforms' daily limits, and the fixes you can make here without using any of your Claude plan.

<p align="center">
  <a href="https://youtu.be/Dlq4z26w1QM"><img src="https://img.youtube.com/vi/Dlq4z26w1QM/maxresdefault.jpg" alt="Watch the video guide on YouTube: I Built an AI That Clips Your GTA 6 Stream While You're Live (Windows Setup + Installation)" width="640"></a>
</p>
<p align="center"><b>▶ <a href="https://youtu.be/Dlq4z26w1QM">Watch the video guide</a></b> (16 min): how to install ClipKaro and
PostKaro on Windows and use them yourself.</p>

## What it does

- **One page in your browser.** Every clip already has its title and caption for each platform. You
  check them, change what you like, and press **Schedule**.
- **You choose the time.** Post right away, type a time, let PostKaro pick good times, spread all
  the clips evenly over a few hours or days, or post one every hour (or any gap you pick).
- **You choose where.** Turn a platform on or off for one clip or for all clips. With more than one
  channel, account or Page, pick which one gets each post, or one for all the clips of a video. PostKaro
  picks it for you when a name matches: your ClipKaro brand, or the YouTube channel the video came from.
- **It tells you what happened.** Every post ends as a link to the live post, or as a plain-words
  error with a **Retry** button. A desktop notification tells you either way.
- **Fix a clip by clicking.** The **Studio** (with ClipKaro v2.10 or newer) moves a clip's start or end,
  cuts a part out, adds a moment, fixes a caption word, changes the framing, adds or switches off emojis and
  sounds, and makes only that clip again. No commands, no Claude.
- **Long videos too (0.11, with EditKaro).** A finished long video goes to YouTube as a normal video (with its
  chapters and tags) and to your Facebook Page as a normal Page video. Instagram gets a short vertical **teaser**
  instead, with "full video on YouTube" and the link: PostKaro fills in the link and posts the teaser only after the
  YouTube video is public.
- **It warns, it never blocks.** It warns before a login runs out, and when a clip comes from someone
  else's video (copyright). You decide.
- **Everything stays on your laptop.** There's no PostKaro server and no outside posting service. Your
  logins are locked on your laptop, and the key sits in your computer's password store.

## Set up (once)

Works on **Windows, Mac and Linux**. You need Python 3.11 or newer (the same one you use for
ClipKaro). Put the PostKaro folder **next to** the ClipKaro folder, not inside it.

**Easiest way:** in Claude Code, inside the ClipKaro folder, say **"install PostKaro too"**.

**By hand:**

Windows (PowerShell):
```powershell
git clone https://github.com/allthingsaman/PostKaro.git
cd PostKaro
python install.py
python run.py open
```

Mac:
```bash
git clone https://github.com/allthingsaman/PostKaro.git
cd PostKaro
python3.13 install.py
python3 run.py open
```

Linux: the same as Mac, with `python3` instead of `python3.13`.

**What `install.py` does:**
- It makes a private Python environment for PostKaro (the `.venv` folder).
- It makes PostKaro start by itself when you log in to your computer. That keeps the page link
  working, and lets Instagram posts go out at their time. Add `--no-service` if you don't want that.
- Your logins go into your computer's own password store: Windows Credential Manager, the Mac
  Keychain, or the Linux keyring. On a Mac, if it asks whether Python may use the "postkaro" item,
  choose **Always Allow**.
- Thumbnails use ffmpeg, the same one ClipKaro uses. PostKaro finds it by itself.

### How PostKaro keeps running (start at login, shutdown, restart)

You set it up **once**. After that PostKaro **starts by itself every time you log in** to your computer, and it
runs in the background whether the page is open or not. `install.py` registers it with your system's own
"start at login" feature (it runs `python3 run.py service on` for you; on Windows the commands here start with `python`):

| System | What gets registered | At login | If it crashes |
|---|---|---|---|
| **Linux** | A user service: `~/.config/systemd/user/postkaro.service` | Starts with your desktop session | Starts again after 10 seconds |
| **Mac** | A launch agent: `~/Library/LaunchAgents/com.postkaro.helper.plist` (macOS shows "Background Items Added") | Starts at login | Starts again by itself |
| **Windows** | A "PostKaro" entry for your user in Windows' start-at-login list (no window, no admin rights) | Starts at login | Not by itself: `python run.py open` starts it again |

**Shutting down loses nothing.** PostKaro stops with the computer and starts fresh at your next login. What
carries over is saved on disk: the queue and history (its database), your settings, and your logins (in your
computer's password store). At login it reads them and carries on:
- A post whose time passed while the computer was off shows as **Missed**, or **catch-up** sends it in its turn.
- An upload cut off by the shutdown goes back to **Scheduled** and uploads again.

**The page link doesn't start PostKaro.** The page at `http://127.0.0.1:8765` comes from PostKaro running in the
background since you logged in; the browser only shows it. Close the browser and PostKaro keeps posting. The plain
link works because your first visit, with the key in the link, left a cookie that lasts a year. If you ever see
"Open PostKaro with its link", run `python3 run.py open` once.

**What it can't do:**
- **Run while the computer is off, asleep, or at the login screen.** It runs only while you're logged in.
  YouTube and Facebook posts that are already uploaded still go live at their time, because those platforms
  publish them. Instagram needs PostKaro running at the moment of posting (see *Catch up on missed posts*).
- **Pick up an update by itself.** After `git pull`, restart it: `python3 run.py service off`, then
  `python3 run.py service on` (Linux and Mac; on Windows, log out and back in). Then reload the page.

To check it any time: `python3 run.py status` shows "starts at login: yes" and whether it's running.

**Then connect your accounts** on the **Accounts** page. Follow
**[docs/connect-accounts.md](docs/connect-accounts.md)** step by step. It takes about 30–45 minutes,
and you only do it once.

## Post your clips, step by step

**1. Open the video in PostKaro.** Use any one of these:
- When ClipKaro finishes, it ends with a **"Post them"** link. Click it.
- On PostKaro's **Post** page, paste a ClipKaro project folder into **Add a video**.
- In a terminal: `python3 run.py open /path/to/Claude_Clipper/output/<project>`

**2. Check the words.** Each clip has one box per platform, with its own title and caption. Change
anything you like. A counter shows while you type, and turns red when a text is too long for that platform.

**The "Full video" line (0.14).** When the full video is on YouTube, every post gets one line about it, on its
own, just above the hashtags. Only the text changes; the clip itself stays as it was edited.

| Platform | Where | The line |
|---|---|---|
| YouTube | the description (the title stays as it is) | `🎬 Full video: link` when the Short goes to the full video's own channel, else `🎬 Full video at My Channel channel: link` |
| Facebook | the caption | `🎬 Full video at My Channel channel: link` |
| Instagram | the caption | `🎬 Full video at My Channel channel on YouTube: "the video's title"`: no link, because links can't be tapped on Instagram (only in the bio) |

- Clips of a Twitch stream get no line: Twitch deletes past streams after a few weeks.
- A long video (EditKaro) and its teaser get none either: they carry their own link.
- A text that already has the line, or would be too long with it, is left as it is.
- Switch it off per platform on the Accounts page.
- Videos added before 0.14 get it with one command (it never touches a post already uploaded or live):
  `python3 run.py full-video --dry` counts, `python3 run.py full-video` adds it.
- **To check:** open the video on the Post page. YouTube: open **Description** in a clip's box; the line is at
  the bottom, above the hashtags. Instagram and Facebook: it is in the **Caption** box.
- YouTube doesn't make links in a Short's description clickable. A link viewers can tap is the Short's
  **Related video**, which only you can set, by hand in YouTube Studio, and only to a video of the Short's own
  channel: YouTube gives apps no way to set it, so PostKaro doesn't.

**3. Choose where each clip goes.**
- Each box has an on/off switch for its platform.
- **All clips of this video**, at the top of the page, has one switch per platform. Turn Facebook off
  there, and it goes off on every clip that isn't scheduled yet. Each clip's own switch still works.
  A half-filled switch with "N of M" means it's on for only some clips.
- If you connected more than one YouTube channel, Instagram account or Facebook Page, each box has a
  **"to …"** list. Pick another one for just this post.
- The top bar has a **"to …"** list per platform too (0.13). Pick a channel there, and every clip of the
  video that isn't scheduled yet goes to it. It says **Mixed** when the clips go to different ones.
- **PostKaro picks the channel by itself (0.13)** when a video is added, by name:
  - **Your brand first.** If ClipKaro made the clips with a brand ("Brand: mychannel"), each platform gets
    the account named like it: "mychannel" finds "My Channel", "my.channel" or "My Channel Official".
  - **Else the video's channel.** With no brand, the YouTube channel the video came from: clips of your
    own "My Channel" video go to your "My Channel". A Twitch or Kick stream, or a file, picks nothing here.
  - **Nothing matches:** the default account, as before. If the brand matches nothing on a platform,
    the top bar says so ("No Instagram account named like the brand … is connected"): connect it on the
    Accounts page, or pick one in the list. It never falls back to the video's channel.
  - **Only an account you connected** can be picked: connect a channel first (Accounts page). Two
    accounts that could both be meant pick nothing. Clips already in PostKaro keep what they have.
  - **A warning when they don't match (0.13.1).** If an account named like the brand (or the video's
    channel) is connected but some clips go to another one, the top bar says so on the ink warning
    banner, and names the clips: "my.channel matches the brand mychannel, but #2 goes to otherhandle".
    This happens when you connect an account after the video was added: its clips keep the old one.

**4. Pick the times.** See the next section. Under every time, PostKaro shows roughly when it goes
live, like "under 1 hour" or "about 3 days". It turns red if the time has already passed.

**5. Press Schedule.** The blue button says how many posts it will schedule. Press it **once**.
A window shows what is about to happen before anything goes out (0.13.1). It fits the screen (0.14.1): only
the list of posts scrolls and the buttons stay in view; on a small screen the whole window scrolls instead.
- **When:** which posts go out right away, the first and last time, the gap between them, and how
  soon the first one goes live.
- **Where:** each platform with its number of posts and the account they go to. **Mixed** (highlighted)
  when the clips of one platform go to different accounts.
- **Warnings** on the ink banner: an account named like the brand that some clips miss (and which
  ones), a brand with no account on a platform, a time that has passed, an account no longer connected.
- **Every post**, by time: the clip, and the account on each platform; one that differs from the
  brand's account is highlighted.

**Go back** changes nothing. **Schedule N posts** schedules them. "Post now" on one clip keeps its own
short question.

**6. Watch it go.** The **Queue** page shows what's waiting. The **Posted** page shows the links to
your live posts, newest first. Its All, Live, Failed and Cancelled counts cover every post.

**Long lists come in pages (0.16).** The Posted and Queue pages, the list of videos, a video's clips and Studio show
20 rows at a time. Under the list: how many there are ("Posts 21-40 of 610"), **Per page** (20, 50 or 100, kept for
each list in this browser), **Previous**, the page number (pick any page) and **Next**. A list of 20 or fewer has
no page bar. On a video with many clips the bar is above the clips too ("Clips #21-#40 of 97"). Schedule, Fill in
times, the "All clips of this video" panel and Preview still work on every clip of the video, not only the page
you see.

## Picking the times

| What you want | What to do |
|---|---|
| Post as soon as possible | Leave the time empty, then press **Schedule**. |
| Post one clip right now | Press **Post now** at the top of that clip. |
| One time for all platforms of a clip | Type it in **Time for all platforms**, above the clip's boxes. |
| A different time on one platform | Press **Different times** beside the clip's time, then type a time in that platform's own box. |
| Let PostKaro choose | Under **When**, pick **Plan for me**, then press **Fill in times**. |
| Even gaps over a few hours or days | Under **When**, pick **Spread over**. |
| A fixed gap, like one clip every hour | Under **When**, pick **One every**. |
| Start right after the videos you already scheduled on the same YouTube channel | Pick **Spread over** or **One every**, then press **After my last post**. |
| Nothing at night | Switch on **Posting hours** on the Accounts page (for example 9:00 to 21:00). |

The times for all clips of a video are set in the **All clips of this video** panel, above the clips. It has
two rows:
- **When:** how the times are filled in. Pick **Spread over**, **One every** or **Plan for me**, then press
  **Fill in times**. The facts under the choices tell you what will happen before you press it: when the
  first and the last clip go, the time between two clips, and your posting hours. PostKaro remembers your
  last choice in this browser.
- **Where:** each platform on or off for every clip, and the channel, account or Page they go to. A line
  under a platform means something to look at: it is on for only some clips, or the clips go to another
  account than the one named like the video.

**Empty time:** PostKaro starts uploading as soon as you press Schedule. The clip goes live once the
platform has finished processing it, usually in a few minutes. Keep the laptop on until the Queue
shows **Live**.

**Post now:** it posts that one clip on its ticked platforms straight away, even if a time is typed in.
How long the upload takes depends on your internet.

**Plan for me:** it fills in times for you. The best clips go first, at your usual time on each
platform, a few clips a day. You set the usual times and "Clips per day" on the Accounts page.

**Spread over:** type a number, pick **minutes**, **hours** or **days**, and press **Fill in times**.
PostKaro divides that time evenly between the clips, starting with clip #1:
- 10 clips over 10 minutes: one clip every minute.
- 100 clips over 1 day: one clip every 14 minutes 24 seconds.

**One every (0.17):** you pick the gap between two clips instead of the total time. Type a number, pick
**minutes**, **hours** or **days**, and press **Fill in times**. Clip #1 goes first, the next one that
long after, and so on, however many clips there are:
- 1 hour, 10 clips: from the first to the last takes 9 hours.
- 2 hours, 35 clips: about 2 days and 20 hours.

The gap must be at least 1 minute.

All platforms of a clip get the same time. **Fill in times** only fills in the times. Check them, then
press **Schedule**.

**When the first clip goes out** (Spread over and One every):
- **Starting left empty:** clip #1 goes when you press Schedule, and the other times count from the
  moment you pressed Fill in times. So press **Schedule** straight away.
- **A time in Starting:** clip #1 goes at that time, and the others follow it. Example: 160 clips over
  2 days, starting Sunday 10:13, puts #1 at 10:13, #2 at 10:31, #3 at 10:49, and so on.
- **After my last post:** fills in Starting for you. PostKaro finds the last post you already
  scheduled, from any video, **on the YouTube channel picked under Where** (0.20.2), and starts one gap
  after it. Your new video then carries on right where the last one ends, at the same pace. The channel
  and the time stand beside the button, for example "Last on My Channel: Mon, Dec 28 16:20".
  - Another channel's posts don't count: a film clip never waits for your gaming channel. Pick another
    YouTube channel, and the line changes with it.
  - Only YouTube decides. The Instagram and Facebook accounts don't change it.
  - Nothing scheduled on that channel: the button and the line are not there.

PostKaro warns you if the plan goes over a daily limit (see [Daily limits](#daily-limits)). For
Instagram, it also counts the posts you already scheduled from other videos on the same account.

> **Tip for many clips:** over 1 day, more than 100 clips go over Instagram's 100 posts a day. Spread
> them over 2 days or more, or pick One every 15 minutes or more.

**Posting hours (0.19): nothing at night.** On the Accounts page, switch on **Posting hours** and pick the hours
your viewers are awake, for example 9:00 to 21:00. Then the night does not count when PostKaro works out times:
- **Spread over 3 days** means three days of 12 hours, so 36 hours, not 72. 6 clips go 6 hours apart: 9:00 and
  15:00 on each of the three days.
- **One every 1 day** means once each day, at the same time. Hours count only the open hours: one every 2 hours
  from 20:00 gives 20:00, then 9:00 and 11:00 the next day.
- A start time at night, or pressing Schedule at night, moves clip #1 to the next morning's start.
- 21:00 itself counts as night: a clip due at exactly 21:00 goes at 9:00 the next day.
- The hours may run past midnight, for example 10:00 to 01:00.

Retry's **One every** and Resume's **Move them** stay inside the posting hours too, and **Plan for me** adds no
extra time outside them. Times you type yourself, and your usual times, stay as you typed them. The facts
under the choices always show the real first and last times before you press anything.

A time you pick yourself outside the posting hours (in a clip's time box, or in **Pick a new time** for a missed
post) keeps its time: you chose it, so it goes then. PostKaro only warns you: under the box it says "Outside your
posting hours (9:00 to 21:00), but it goes at this time", and the Schedule window names those clips and marks
their times. **Catch up** on the Queue, Post now, and posts with no time go at once, at any hour (0.19.1).

Under the From and To boxes, a line says the hours in words, with how many hours a day that is, and changes as you
change the boxes: "Posts go only from 8:00 AM to 12:00 midnight: 16 hours a day. Nothing goes from 12:00 midnight to
8:00 AM." A day shorter than 8 hours is marked, and a To of 12:00 PM adds "If you meant midnight, set To to 12:00 AM
(12:00 PM is noon)". Saving new hours says them once more, and that posts already scheduled keep their times: to
move those into the new hours, press **Hold**, then **Resume** and pick **Move them** (0.20.1).

## Looking at a clip

- **Preview** opens the clip on a big screen. Use the arrow keys (or the buttons) for the previous and
  next clip, and **Esc** to close it. **Use this frame as thumbnail** works there too.
- **Thumbnail:** pause the video on the frame you like and press **Use this frame**, or press **Upload
  image**. YouTube and Facebook take either. Instagram takes only a frame from the video.
- **Don't want a clip?** Press the bin icon to remove it. Removed clips wait under **Removed clips** at
  the bottom of the page. Press **Restore** to bring one back.

## Fix a clip: the Studio

Press **Fix** at the top of a clip (or open the **Studio** tab and pick a clip). It works for videos that came
from a ClipKaro project folder (ClipKaro v2.10 or newer): PostKaro asks ClipKaro to make the clip again.

- **Start and end:** click the word the clip should start on, and the last word it should keep. Grey words are
  outside the clip now.
- **Captions:** click a word, type the right one (or switch its caption off). The sound never changes.
- **Framing** (podcasts and interviews): automatic, the left or right person, both people, or the whole picture.
- **Emojis and sounds:** switch an emoji, a sound effect or the whooshes off, or back on.
- **Your own cuts** (0.9.1, ClipKaro v2.10.1): under **Words**, click a word for its menu: fix it, put your own emoji
  or a sound on it, or **Cut out from here** and then click the last word to cut out. **Add a moment** finds words
  said anywhere in the video (or shows the 2 minutes before or after the clip): click the first and last word,
  then **Add**; it plays in its place in time.
- **B-roll** (0.10.1, ClipKaro v2.14): a clip with pictures or trailer pieces over the speaker lists them; switch
  one off to show the speaker there again (for example after a copyright claim on a trailer piece).
- **Added things** (0.22.0, a newer ClipKaro): a gaming clip with a meme, your face large, a frozen or grey
  moment or a drawn joke lists them; switch one off to leave it out.
- **Hook first** (0.18.1, ClipKaro v2.18): a clip that opens on a line said later, then goes back, has an **Open on
  the hook** switch under Start and End. Switch it off to play the clip in the order it was said; on again puts
  the hook back.

Press **Make the clip again**: only that clip is cut and edited again (about a minute; the page shows each
step). **Undo last change** puts the clip back. A post already uploaded but not live yet keeps the old copy, so
cancel it first (Queue); a live post stays as it is.

## How your posts did

Every live post shows its numbers on **Posted** (views, how much of it people watched, shares, likes), read
back about 1, 3, 7 and 28 days after it went live. ClipKaro uses them to learn which clips do well on your
channels (`python run.py learn` in ClipKaro). The first reading comes about 12 hours after a post goes live. A
post 7 or more days old shows its day 7 reading ("day 7" at the end), so clips are compared at the same age;
today's total is in YouTube Studio or the app. "Watched 45%" means each view watched 45% of the clip on average.

**YouTube numbers corrected (0.21.1):** YouTube's numbers of the first 7 days used to miss the first hours of many
posts: those that went live before about 1:30 PM in India, or while the computer was off. PostKaro now counts from the
moment YouTube made the video public, and reads your older posts once more by itself: 25 every 10 minutes, so a few
hours for some hundred posts, while it runs. Most numbers go up. A few small ones go down: they were YouTube's plain
view count, and now they are real plays like the rest.

What PostKaro can read depends on your logins. Likes and comments always work. For the rest, one step each
(the Posted page tells you when it's needed, and stops telling you once a newer reading has the numbers):
- **YouTube:** switch on the **YouTube Analytics API** in your Google project (the notice has the link), then
  press **Reconnect** on YouTube once.
- **Instagram and Facebook:** press **Reconnect** once and allow everything (two read-only permissions).

**Who kept watching (0.21):** of your YouTube videos over 3 minutes, PostKaro also reads how many people are still
watching at each of 100 points, 3, 7 and 28 days after the upload. EditKaro uses it to see which moments kept your
viewers and where they left. You don't have to do anything: it needs the same two YouTube steps as above.
- **YouTube gives this only to videos with enough viewers.** We measured about 1,000 real plays (YouTube names no
  number). Below that PostKaro notes "not enough viewers yet" and asks again at the next of the three days.
- If YouTube is busy or a login needs fixing, it tries again 12 hours later.
- Nothing about it is on the page. `python3 run.py stats --json --curves` shows it.

**Most views first (0.18):** the list on Posted can be sorted by views (the menu above the list). PostKaro
remembers your choice. Posts with no numbers yet come last.

## The Queue: what the words mean

| Word | What it means |
|---|---|
| **Scheduled** | Waiting its turn to upload. |
| **Uploading 40%** | Sending the video now. |
| **Processing** | The platform is preparing the video. |
| **Uploaded, live at 18:00** | YouTube or Facebook has it, and makes it live at that time by itself. |
| **Ready, publishes 18:00** | Instagram has it, and PostKaro publishes it at that time. Keep the laptop on. |
| **Publishing** | Going live now. |
| **Live** | Done. Press **Open** to see the post. |
| **Failed** | Something went wrong. The reason is written under it. |
| **Missed** | The laptop was off at its time. |
| **Cancelled** | You cancelled it. |
| **On hold** | You held it (0.15). It goes nowhere until you resume it, also with the laptop off. |
| **Waiting for a limit** | The account hit a daily limit (0.18). PostKaro waits and tries again by itself; the line under it says why and when. See *Daily limits*. |

**The buttons:**
- **Cancel:** stops a post. If it was already uploaded, PostKaro removes it from the platform.
- **Retry:** tries a failed post again.
- **Retry failed… (0.18):** many failed posts at once: on a video's Post page (the red bar above its clips) or
  on **Posted** (**Retry N failed…**). A window shows how many failed on each platform, then asks how to send
  them: **Keep their times** (only when none has passed), **One every** (for example one every 30 minutes, the
  first at the time you pick) or **Back to drafts**. Each is uploaded again from the start. A post whose clip file
  is gone stays failed, because it would only fail again.
- **Back to drafts:** puts a failed or cancelled post back on the Post page. There you can change its
  text, time or channel, and schedule it again.
- **Post now / New time / Skip:** for a missed post. Post it at once, give it a new time, or let it go.
- **Catch up (0.12):** for many missed posts at once. See *Catch up on missed posts* below.
- **Hold / Resume (0.15):** stop scheduled posts for a while, and send them on later. See *Hold your
  scheduled posts* below.

The Queue shows each post as **"#N Short title"**. The same #N on YouTube, Instagram and Facebook means
it's the same clip. Under that you see the posted title or caption, and where it goes ("to …").

## How each platform goes live

| Platform | Goes live at its time by itself? | Laptop needed at that time? |
|---|---|---|
| YouTube | **Yes.** PostKaro uploads it right away as private, and YouTube makes it public at its time. | No |
| Facebook Page | **Yes.** PostKaro uploads it right away, and Facebook publishes it at its time (10 minutes to 29 days ahead). | No |
| Instagram | **No.** Instagram can't schedule. PostKaro uploads it up to a day before, then publishes it at its time. | **Yes** |

**A long video and its teaser (0.11):** the long video uploads to YouTube right away (private until its time), so
its link is known at once; the Instagram teaser waits for that upload, puts the link where its caption says
`{youtube_link}`, and goes out at least 15 minutes after the YouTube video's time (PostKaro moves it if you picked an
earlier time). Facebook takes a long video as a normal Page video (up to 4 hours, 10 GB), not as a Reel.

If the laptop was off at an Instagram post's time, PostKaro asks you what to do (the post shows as
**Missed**). If you'd rather it posts by itself when the laptop is back on, change "Instagram, if this
computer was off" on the Accounts page.

### Catch up on missed posts (0.12)

When posts missed their time, the Queue shows a dark bar at the top: **"N posts missed their time"**. Pick a
gap (**One every** 15 minutes to 6 hours) and press **Start catch-up**. PostKaro sends the first one right away,
then one per gap, oldest first, so a video's clips keep their #1, #2 order:

- **Only while this computer is on.** When it's off, nothing happens and nothing is missed again. When you
  turn it back on, PostKaro carries on by itself; you don't press Start again.
- **On time (0.12.1).** The next one goes one gap after the last one started. A post that Meta's upload
  server drops (error 1363008) tries again by itself on its own times and doesn't hold up the next.
- **It keeps the gap** from your own scheduled posts on that account, and stays under Instagram's 100 posts a
  day.
- **YouTube and Facebook** missed posts get real times at once, one gap apart, because those platforms post
  by themselves.
- The bar says what's going out and what's next. **Pause** stops it (a post already going out finishes), and
  changing **One every** while it runs takes effect for the next post. When none are left, it switches itself
  off and tells you in a notification.
- **Skip all** moves every missed post to the Posted page as Cancelled. **Back to drafts** brings any of them
  back.

### Hold your scheduled posts (0.15)

Night is coming and the laptop must go off, or you want to stop the rest of a video's posts for now: press
**Hold** on that video's Post page (it holds all its scheduled posts), or **Hold everything** on the Queue. A window
says what happens on each platform; press **Hold N posts**.

**Without Hold**, YouTube and Facebook posts go live at their times even with the laptop off (they are already
on the platform), and Instagram posts become **Missed** (then Catch up). **With Hold**, nothing goes out:

| Platform | What Hold does | When you resume |
|---|---|---|
| YouTube | The video stays on YouTube, private, with its time taken off (PostKaro reads it back to be sure; if YouTube kept the time, the video is deleted instead). | It gets its time again (or is uploaded again if it was deleted). |
| Facebook | A scheduled reel can't be unscheduled, so it is removed from Facebook. | It is uploaded again. |
| Instagram | Nothing to undo: PostKaro publishes Instagram itself, and skips a held post. | It goes out at its time (uploaded again if the first upload is over a day old). |

- Posts already **live** stay live. A post being uploaded right now is waited for (up to 2 minutes), then held.
  A YouTube video that is already public can't be held: the message says so.
- Held posts show **On hold** (ochre) on the Post page and on the Queue, which lists them first, under a dark bar
  with **Resume…**. The Post page's video list shows "N on hold".
- **Resume…** asks how to send them on:
  - **Keep their times**: only when none of their times has passed.
  - **Move them**: pick when the first goes; the rest keep their gaps (for example 9:00, 9:30, 10:00 held at night,
    moved to 8:00 next morning → 8:00, 8:30, 9:00). The window shows the first and last new time.
  - **Back to drafts**: then pick new times on the Post page (under **When**: Spread over, One every or Plan for me)
    and press Schedule.
- You can still **Cancel** a held post. Changing a held Instagram post's text makes it upload again after the resume.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| An Instagram post says "Instagram's upload server could not store the video" | Meta's server didn't store the video within its ~32-second limit (Meta error 1363008). It's slower with big files and at Meta's busy hours; mornings are best. It's on Meta's side, not yours. | Nothing. Since 0.12.1 PostKaro sends clips over 20 MB as a lighter copy and uploads in pieces, both of which help. It tries again by itself after 1, 2, 5, 15, 30, 60 and 120 minutes, and the error says when the next try is. |
| A post shows **Waiting for a limit** | The account hit a daily limit (0.18): YouTube's upload limit for your channel, the 100 uploads a day of your Google app, Instagram's posts in 24 hours, or Meta's guard against posting too often. | Nothing. The post doesn't fail: the account's posts wait, and PostKaro tries again by itself (the line under the post says when). You get one notification when it starts. To hit it less, see *Daily limits*. |
| A post says "missed its time (a limit on the account kept it back)" | A post waited for a limit past its own time. | Press **Post now**, **New time**, or use **Catch up**. |
| A post says "The clip's video file is gone" | The clip's video was deleted, or its folder was moved. | Make the clip again in ClipKaro, or cancel the post. **Retry** leaves such posts failed. |
| **Reconnect soon** on the Accounts page | A login is about to run out (Instagram's lasts about 60 days). PostKaro also sends a notification 7 days and 1 day before. | Press **Reconnect** on that account. |
| **Login failed** on the Accounts page | The login no longer works. | Press **Reconnect**, then **Retry** on the failed posts. |
| A dark warning about "not one of your channels" | The clip comes from someone else's video. It may get a copyright claim or less reach. | Your choice. Add your own channels under **My channels** on the Accounts page, so their videos get no warning. |
| The page link doesn't open (`127.0.0.1:8765` can't be reached) | PostKaro isn't running: it was switched off, it crashed (on Windows it doesn't restart by itself), or you installed with `--no-service`. | Run `python3 run.py open` in the PostKaro folder (on Windows, `python`). `python3 run.py status` says whether it starts at login; `python3 run.py service on` switches that on. To see an error, run `python3 run.py serve`. |
| The page looks old after an update | PostKaro still runs the old version. | Restart it (see *How PostKaro keeps running*), then reload the page. |

Short hiccups, like a dropped internet connection, are tried again by themselves after 1, 5 and 15
minutes. If a post still fails after that, press **Retry**.

## Accounts and settings

The **Accounts** page lists your YouTube channels, Instagram accounts and Facebook Pages.
- **Default:** new posts go to this account. Press **Make default** on another one to change it.
- **Add channel:** connect another YouTube channel.
- **Reconnect:** log in again (one Meta login connects Instagram and Facebook together).
- The round-arrow button checks a login now. The plug button disconnects an account.

Under **Posting defaults** on the same page:

| Setting | What it does |
|---|---|
| Time zone | The times you type and see are in this zone. |
| Clips per day | How many clips "Plan for me" puts on each platform per day. |
| Usual times | Where "Plan for me" puts each day's first clip, per platform. |
| Posting hours | Off, or the hours PostKaro may put posts in (0.19). Spread over, One every, Retry and Resume skip the rest of the day. See [Picking the times](#picking-the-times). |
| My channels | Videos from these channels get no copyright warning. One per line. |
| YouTube visibility | Public, Unlisted or Private. Unlisted is handy for a quiet test. |
| Made for kids | YouTube asks this for every video. |
| YouTube category | The category YouTube files the Short under. With two or more channels, each channel can have its own (0.20), for example Gaming for a gaming channel; the others say "Same as default". Videos already on YouTube keep theirs: change those in YouTube Studio (Content, tick the videos, Edit, Category). |
| Tell subscribers | Lets YouTube notify your subscribers about new Shorts. |
| "Full video" line | One switch per platform (0.14). When the full video is on YouTube, new posts get a line about it: the link on YouTube and Facebook, the channel and the title on Instagram. |
| Instagram, if this computer was off | **Ask me**, or **Post it when the computer is back on**. |

## Daily limits

| Platform | Limits |
|---|---|
| YouTube | Up to 3 minutes counts as a Short; longer becomes a normal video. Titles up to 100 characters. **Two limits:** (1) YouTube's own **daily upload limit for each channel**. YouTube doesn't say the number; a channel with *advanced features* gets a higher one (see below). (2) Your Google app can upload **100 videos a day** for all your channels together; it starts again at midnight in California (1:30 pm in India). PostKaro uploads YouTube posts as soon as you press Schedule, so many clips at once can reach either limit, however far apart their times are. |
| Instagram | **100 posts in 24 hours.** At most 5 hashtags. Captions up to 2,200 characters. The login lasts about 60 days, and PostKaro reminds you to reconnect. |
| Facebook | Pages only, not personal profiles. Reels must be 3–90 seconds. **30 Reels in 24 hours** for each Page. |

Meta also has a guard against spam: when an account posts a lot in a short time, it says "We limit how often you
can post" for a few hours.

**When a limit is hit (0.18),** PostKaro doesn't fail the post. That account's posts show **Waiting for a limit**
and PostKaro tries again by itself: after 3 hours for YouTube's channel limit, after midnight in California for the
Google app's 100, after 2 hours for Instagram's 24-hour limit, and after 1 hour for Meta's spam guard. Nothing is
lost; the posts just go later. A post that waits past its own time shows as **Missed**.

**A higher YouTube limit:** in YouTube Studio go to **Settings → Channel → Feature eligibility**. *Intermediate
features* need only a phone number check. *Advanced features* give the higher daily upload limit; YouTube turns
them on from your channel's history, or you can ask for them with a video selfie or an ID check (takes up to a
few days). Even then there is a limit, only a higher one. Spreading uploads over the day (**One every**) is the
surest way never to hit it. Meta has no verification that lifts its limits: post more slowly instead.

## Commands

Run these in the PostKaro folder (on Windows, `python` instead of `python3`):

```
python3 run.py open [folder | post.json]   open the page (and add a ClipKaro project)
python3 run.py status                      your accounts, the queue, and whether PostKaro runs
python3 run.py check                       check every login now
python3 run.py service on | off | status   start PostKaro by itself at login, or not
python3 run.py serve                       run it in this window (to see errors)
python3 run.py post-now <folder> [--dry]   (for ClipKaro's live clipping) add a project and post it everywhere now;
                                           --dry only lists what it would post
python3 run.py stats [--all] [--json]      read how the live posts did now (--all: every one); --json for ClipKaro
python3 run.py stats --json --curves       the same, with who kept watching your long YouTube videos (for EditKaro)
python3 run.py full-video [--dry]          add the "Full video" line to the posts of videos added before 0.14
                                           (never to one already uploaded); --dry only counts
```

## Your own website (needed once, for Google)

Google lets your Google app leave "Testing" only when it has a homepage and a privacy policy link.
The `docs/` folder has both pages (`index.md` and `privacy.md`). Put them online for free with GitHub
Pages:
1. Put this repo on GitHub under your account, as a public repo.
2. Go to the repo's **Settings** → **Pages** → **Source: Deploy from a branch**. Pick branch **main**
   and folder **/docs**, then press **Save**.
3. A minute later, your site is at `https://<github-user>.github.io/PostKaro/`, and the privacy
   policy is at `…/PostKaro/privacy.html`.

## More help

- [docs/connect-accounts.md](docs/connect-accounts.md): connecting YouTube, Instagram and Facebook, step by step
- [docs/how-it-works.md](docs/how-it-works.md): how the parts fit together, for anyone changing the code
- [docs/post-kit.md](docs/post-kit.md): the `post.json` file that ClipKaro (or anything else) hands to PostKaro

Tests: `.venv/bin/python -m unittest discover -s tests` (Windows: `.venv\Scripts\python`).
