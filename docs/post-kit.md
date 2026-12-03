# The post kit: `post.json`

The post kit is the one file ClipKaro hands to PostKaro. It keeps the two apps separate: PostKaro never
reads ClipKaro's other files when a `post.json` is there. Anything else that makes clips can write one too.

ClipKaro writes it to `output/<project>/post.json` after editing. Then
`python3 run.py open <that folder>` (or ClipKaro's "Post them" link) adds it to PostKaro.

```json
{
  "postkit": 1,
  "made_by": "ClipKaro 2.0",
  "project": "former-cia-agents-warning-china-doesnt-n-QPXJ3VL7Li4",
  "title": "Former CIA Agent's Warning: …",
  "source": {
    "channel": "Raj Shamani",
    "channel_url": "https://www.youtube.com/channel/…",
    "url": "https://youtu.be/QPXJ3VL7Li4"
  },
  "clips": [
    {
      "id": 1,
      "file": "edited/01-russia-is-almost-a-terrorist-state.mp4",
      "duration": 80.06,
      "clip_score": 7.3,
      "title": "Russia Is Almost A Terrorist State",
      "caption": "Ex-CIA agent ka seedha jawab… #CIA #Russia #RajShamani",
      "note": null,
      "deep": false,
      "text": {
        "youtube":   {"title": "Russia Is Almost A Terrorist State", "description": "…\n\nFull video: https://youtu.be/QPXJ3VL7Li4"},
        "instagram": {"caption": "Ex-CIA agent ka seedha jawab… #CIA #Russia #RajShamani"},
        "facebook":  {"caption": "Ex-CIA agent ka seedha jawab…"}
      }
    }
  ]
}
```

**Top-level fields**

| Field | Meaning |
|---|---|
| `postkit` | Format version. PostKaro refuses a higher number than it knows and says to update. |
| `source.channel` | Whose video the clips come from. If it isn't in "My channels" (Accounts page), PostKaro shows a copyright warning. |
| `source.url` | The full video. When it is a YouTube video, PostKaro adds a "Full video" line to every post (0.14): the link on YouTube and Facebook, `source.channel` and the video's `title` on Instagram. |

**Which account (0.13).** PostKaro picks the account by name when the kit is added: a `kit.json` next to
`post.json` with `"brand": "mychannel"` (ClipKaro writes it when a video is made with a brand) picks the account
named like the brand on each platform; with no brand, `source.channel` does, but only when `source.url` is a
YouTube link. Nothing matching: the default account.

**Clip fields**

| Field | Meaning |
|---|---|
| `file` | The finished clip, relative to the folder of `post.json` (or a full path). |
| `title`, `caption` | Used when `text` is missing for a platform. |
| `note` | Shown above the clip, for example a deep clip's honesty note. |
| `text` | What each platform gets. Any part may be left out. `text.youtube.tags` (a list) become the video's YouTube tags (0.11). |
| `kind` | 0.11: `"long"` = a long video (EditKaro): a normal YouTube video (its link is `watch?v=`, no Shorts warning) and a normal Facebook **Page video** (up to 4 hours and 10 GB, not a Reel); never Instagram. |
| `platforms` | 0.11: only these platforms get a post, for example `["youtube", "facebook"]`. Left out: all three. |
| `after` | 0.11: `{"clip": 1, "platform": "youtube"}`: this clip goes out **after** that post. `{youtube_link}` in its text becomes that video's link (`https://youtu.be/…`), it waits until that video is uploaded, and its time moves to at least 15 minutes after the video's. Used for EditKaro's Instagram teaser. |

**A long video and its teaser (EditKaro, 0.11)**

```json
{"postkit": 1, "made_by": "EditKaro 0.13", "project": "ramayana-demo", "title": "Ramayana review",
 "clips": [
   {"id": 1, "kind": "long", "platforms": ["youtube", "facebook"], "file": "ramayana-demo-upload.mp4",
    "title": "Ramayana (2026) review: …",
    "text": {"youtube": {"title": "…", "description": "…\n\n0:00 …", "tags": ["ramayana", "review"]},
             "facebook": {"caption": "…"}}},
   {"id": 2, "platforms": ["instagram"], "after": {"clip": 1, "platform": "youtube"}, "file": "teaser.mp4",
    "title": "Teaser", "text": {"instagram": {"caption": "… Full video on YouTube: {youtube_link}"}}}]}
```

**When `text` is missing for a platform**

| Platform | What PostKaro uses |
|---|---|
| YouTube | Title = `title`. Description = `caption`. |
| Instagram | Caption = `caption` without `#shorts`, keeping only the first 5 hashtags. |
| Facebook | Caption = `caption` without `#shorts`. |

Then, with the platform's text from `text` or from this table, each post gets the "Full video" line above its
last hashtags (0.14), except a `"kind": "long"` video and a clip with `"after"` (they carry their own link).

**Adding the same project again** is safe:
- clips already in PostKaro keep any changes you made on the page;
- new clips are added;
- re-edited video files are picked up.

**No `post.json`:** PostKaro reads a ClipKaro project folder directly:
- `clips.json`: titles, captions, scores, honesty notes, and a `post` block per clip if present;
- `project.json`: the channel and the link;
- `edited/NN-*.mp4`, or else `clips/NN-*.mp4`.
