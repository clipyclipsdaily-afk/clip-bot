# Clip Bot

Free, watermark-free stream clipper that runs on GitHub Actions.

It downloads one section of a VOD, transcribes it (Whisper), finds the loudest
and most hyped moments, and renders vertical 9:16 clips with burned-in captions.

## Making clips

1. Actions tab > **Make clips** > **Run workflow**.
2. Fill in:
   - **VOD link**: one of the campaign's allowed VODs.
   - **Start / End**: a 30 to 45 minute section, e.g. `00:30:00` to `01:00:00`.
   - **How many clips**: 5 is a good start.
   - **Hand picks** (optional): exact moments, e.g.
     `[{"start":"00:05:10","end":"00:05:40","hook":"He did NOT see that coming"}]`
     Times are counted from the section start.
3. Press **Run workflow**. A 30 minute section takes about 15 to 30 minutes.
4. When it turns green, open the run and download **clips-N** at the bottom.
   Inside: the MP4 clips, `clips.csv` (VOD times + suggested captions) and
   `transcript.txt` (full timestamped transcript, for picking better moments).

## Nogla campaign VODs

| Stream | Link | Allowed part |
|---|---|---|
| Nogla | https://www.twitch.tv/videos/2928889524 | 0:00 - 2:42:14 |
| Pastaroniravioli | https://www.twitch.tv/videos/2928896805 | 14:58 - 2:25:44 |
| Emerome | https://www.twitch.tv/videos/2932512087 | 15:19 - 2:19:09 |
| MooMooClover | https://www.twitch.tv/videos/2932480450 | 50:50 - 2:54:03 |

## Before posting (campaign rules)

- Caption must name a featured creator and include `#fortnitecreative #uefn`.
- English captions only, no logos, no AI-generated video, no reposts.
- Submit each clip link in Content Rewards within 30 minutes of posting.

## If something fails

- **Download error (403 / blocked)**: Twitch sometimes blocks cloud servers.
  Try again later, a shorter section, or run it in Google Colab.
- **Run too slow**: use a shorter section (20 to 30 minutes).
