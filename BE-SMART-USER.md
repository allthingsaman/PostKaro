# Be a smart user: PostKaro

How to post more with less effort: the right way in, the right times, the platforms' limits, and fixes that need
no Claude at all.

**PostKaro uses none of your Claude plan.** It runs on your laptop; its page, its Studio and its posting are all
plain code. So the smartest habit of all: **do small fixes here, not in Claude.**

---

## 1. The right way in

| You have | Do this |
|---|---|
| Clips from ClipKaro | Click the **"Post them"** link ClipKaro gives at the end (or paste the project folder into **Add a video** on the Post page). |
| A finished long video from EditKaro | Click the **"Post it"** link EditKaro gives after "post it": the long video for YouTube and your Facebook Page, the vertical teaser for Instagram. |
| A live stream being clipped | Nothing: ClipKaro's live clipping posts every clip everywhere by itself, at once. |
| Any other clips | Write a `post.json` ([docs/post-kit.md](docs/post-kit.md)) and open it. |

Adding the same project again is safe: your changes on the page stay, new clips are added.

---

## 2. Pick the times smartly

| Your situation | Use | Why |
|---|---|---|
| A few clips, post today | Leave the time empty → **Schedule** | Each goes live as soon as the platform has processed it. |
| One clip right now | **Post now** on that clip | Straight away, whatever time it had. |
| A normal video's clips, over the week | **Plan for me** | The best clips first, at your usual times, a few a day (set "Clips per day" and "Usual times" once on the Accounts page). |
| Many clips (a long stream) | **Spread over** (for example 2 days) | Even gaps, clip #1 first. You pick the total time; PostKaro works out the gap. |
| A steady pace, like one clip an hour | **One every** (for example 1 hour) | You pick the gap; it stays the same however many clips there are. Pick a start time, or leave it empty to start when you press Schedule. |
| You already have clips scheduled on this channel | **Spread over** or **One every** → **After my last post** | The new video carries on where the last one on the same YouTube channel ends, one gap later. Your other channels don't count, so each channel keeps its own line of posts. |
| Clips over several days, none at night | **Posting hours** on (Accounts), then **Spread over** (for example 3 days) | Only the hours your viewers are awake count. With 9:00 to 21:00, 6 clips over 3 days go at 9:00 and 15:00 each day. A time you type yourself at night still goes then; PostKaro only warns you. |
| A long video and its teaser (EditKaro) | Pick the long video's time; the teaser follows | PostKaro holds the teaser until the YouTube video is up, writes its link in, and posts it 15 minutes after the video. |

**Instagram needs the laptop on** at the post's time (Instagram can't schedule; PostKaro presses publish).
YouTube and Facebook go live by themselves, laptop off or not. Away at that time? On the Accounts page set
"Instagram, if this computer was off" to **"Post it when the computer is back on"**.

**Shutting the laptop down for the night, or want the rest of a video's posts to wait?** Press **Hold** on that
video's Post page (or **Hold everything** on the Queue) before you go. Nothing goes out, not even YouTube and
Facebook, which otherwise post by themselves. Next day press **Resume…** and pick **Move them**: the first goes when
you say, the rest keep their gaps. Better than letting Instagram posts go Missed.

**Many posts missed?** Don't press Post now on each one. On the Queue page, pick **One every** (1 hour is a good
start) and press **Start catch-up**. PostKaro sends the first right away, then one per gap whenever the laptop is
on, and carries on by itself after a restart.

**Instagram's upload server has good and bad hours.** "Could not store the video" (Meta error 1363008) is Meta's
server running out of time. It fails least in the morning (8-10 am IST) and most around 1 pm, 5 pm and 10 pm.
PostKaro retries by itself, but if you pick Instagram times, mornings go through best.

---

## 3. Stay inside the platforms' limits

| Platform | Limit | Smart move |
|---|---|---|
| YouTube | Each **channel** has a daily upload limit (YouTube doesn't say the number), and your **Google app** can upload **100 a day** for all channels together. PostKaro uploads every YouTube post the moment you press Schedule | Get the higher channel limit once (the steps are below). Schedule big batches in parts, a day apart. |
| Instagram | **100 posts in 24 hours**, at most 5 hashtags, Reels up to 15 minutes / 300 MB | Over 100 clips? Spread them over 2 days or more (PostKaro warns, and counts what's already scheduled on that account). A long video goes as a **teaser**, not whole. |
| Facebook | **30 Reels in 24 hours** per Page, Reels 3-90 seconds | Longer clips go only as a normal Page video (EditKaro's long videos do this by themselves); long ClipKaro clips start with Facebook unticked. |
| Instagram and Facebook | Meta's guard against spam: "We limit how often you can post" for a few hours when an account posts a lot at once | Use **One every** with a gap of 30 minutes or more instead of many posts at the same minute. |
| YouTube Shorts | Up to 3 minutes | A longer clip becomes a normal video (PostKaro tells you). |

**If a limit is hit anyway (0.18),** nothing fails: that account's posts show **Waiting for a limit** and PostKaro
tries again by itself (the line under each post says when). You get one notification. You don't need to do anything.

**Get YouTube's higher daily upload limit (once per channel):**
1. Open **YouTube Studio** on a computer, signed in to the channel.
2. Bottom left: **Settings** → **Channel** → **Feature eligibility**.
3. **Intermediate features** → **Verify phone number**: type your number, get the code by SMS, type it in. This
   alone doesn't raise the upload limit, but YouTube asks for it first.
4. **Advanced features**: if it already says *Enabled*, you are done. If not, press **Access features** and pick
   **Video verification** (a short video selfie with your phone's camera) or **ID verification** (a photo of a
   government ID). YouTube checks it, which can take a day or more. YouTube can also turn them on by itself once
   the channel has a clean history for a while.
5. Do it for each channel you post to.

Even with advanced features there is a limit, only higher. Meta has no such step: "Meta Verified" (now part of
Meta One, paid) and Business Verification don't lift posting limits. With Meta, post more slowly instead.

---

## 4. Fix things without Claude (no usage)

| You want | Do it in PostKaro |
|---|---|
| A different title or caption | Type it in the platform's box (a counter shows while you type, red when too long). |
| A clip on fewer platforms | Its platform switch; or **All clips of this video** at the top. |
| Every clip of a video on another channel, account or Page | The list beside the platform under **Where**, in **All clips of this video** at the top (one clip: the list in its own box). |
| To be sure where everything goes before it goes out | Press **Schedule**: its window lists every post with its time and account, and warns about a wrong or mixed account. **Go back** if something is off. |
| A different thumbnail | Pause on a frame → **Use this frame**, or **Upload image** (Instagram takes only a frame). |
| A clip to start or end on another word, a caption word fixed, other framing, an emoji or sound off, a part cut out, a moment added, a B-roll piece off, a meme or other added thing off | **Fix** → the **Studio** → **Make the clip again** (about a minute; ClipKaro's code, no Claude). **Undo last change** if you don't like it. |
| A clip gone | The bin icon (it waits under **Removed clips**; **Restore** brings it back). |

Ask Claude only for what needs judgement: new clips, a new edit, new posting texts.

---

## 5. Set it up once, then forget it

- **My channels** (Accounts page): your own channel names, so your clips get no copyright warning.
- **Default accounts:** with several channels or Pages, make the usual one the default; pick another per post only
  when needed.
- **YouTube visibility → Unlisted** for a quiet test of a new setup; back to Public after.
- **Tell subscribers** on or off as you like.
- **YouTube category, per channel** (0.20): a gaming channel on **Gaming**, the rest on the default
  (Entertainment fits most things). YouTube has one category per video, never two. Videos already up keep
  theirs: change many at once in YouTube Studio (Content, tick them, Edit, Category). The game's name can only be
  set in YouTube Studio.
- **"Full video" line** (one switch per platform): new posts say where the full video is. YouTube and Facebook
  get the link, Instagram the channel and the title (links can't be tapped there). Videos added before 0.14:
  `python3 run.py full-video` once. A Short's **Related video** (a link viewers can tap) can only be set by hand in
  YouTube Studio, same channel only.
- **Logins:** Instagram's lasts about 60 days. PostKaro warns 7 days and 1 day before: press **Reconnect** then,
  not after posts fail.
- **Starts at login:** set up once by `install.py`, PostKaro starts by itself every time you log in (Windows, Mac
  and Linux) and runs in the background, so scheduled posts go out even when the page is closed. Opening the page
  link doesn't start it; it's already running. Shutting down loses nothing: the queue, settings and logins are saved,
  and it carries on at your next login (missed Instagram posts: use catch-up). It can't post while the computer is
  off, asleep or at the login screen. After an update (`git pull`), restart it once: `python3 run.py service off`,
  then `python3 run.py service on` (Windows: log out and back in). The README's *How PostKaro keeps running* has the
  details.

---

## 6. Learn from your numbers

The **Posted** page shows each post's views, how much people watched, shares and likes, read 1, 3, 7 and 28 days
after it went live. ClipKaro uses them to learn which clips work on your channels (`python run.py learn` in
ClipKaro). Give PostKaro the extra permissions the Posted page asks for once: more numbers, better learning.

For YouTube videos over 3 minutes it also reads where people kept watching and where they left (0.21), for EditKaro.
YouTube gives that only to videos with about 1,000 real plays or more, so a small video has none: that is not a fault.

---

## 7. Don't

- **Don't move or delete a clip's file before its posts are live**: PostKaro uploads from that file ("The clip's
  video file is gone"). Clean up in ClipKaro or EditKaro after posting.
- **Don't press Schedule twice**: once is enough; the Queue shows what's waiting.
- **Don't schedule before your posting hours are set** (0.20.1): posts already scheduled keep their times. Read the
  line under the From and To boxes: midnight is **12:00 AM**, and 12:00 PM is noon. Scheduled too early? Press
  **Hold**, then **Resume** and pick **Move them**: the clips move into the new hours.
- **Don't cancel and schedule again just to pause posts**: press **Hold**, then **Resume…** (0.15). It keeps every
  post's text and account, and the order of the clips.
- **Don't edit an uploaded Instagram post's text at the last minute** unless needed: Instagram can't change it, so
  PostKaro uploads it again.

More: [README.md](README.md) (every page and button), [docs/connect-accounts.md](docs/connect-accounts.md)
(the one-time setup), [docs/post-kit.md](docs/post-kit.md) (for other apps).
