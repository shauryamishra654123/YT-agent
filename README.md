# YT Agent: desktop app for an autonomous YouTube channel

Double-click **YTAgent.exe** (no Python needed). Describe your channel, press **Start autopilot**.
It writes scripts, records the voiceover, adds footage and captions, makes thumbnails, uploads on a
schedule, reads your stats, plans better topics and drafts comment replies. All free tools.

## Get the .exe (nothing to install on your PC)
1. Make a free account at github.com, then **New repository** (private is fine).
2. **Add file > Upload files**: drag in everything from this folder (`app.py`, `main.py`,
   `config.yaml`, `requirements.txt`, the `ytagent` folder).
3. **Add file > Create new file**, name it `.github/workflows/build.yml`, paste the contents of that
   file from this zip, then Commit.
4. Open the **Actions** tab. The "Build Windows app" run starts by itself (about 10 minutes).
   Open the finished run, download **YTAgent-windows** at the bottom, unzip it, run `YTAgent.exe`.
   Windows may show "unknown publisher": More info > Run anyway.

## First launch (about 15 minutes, once)
1. **Settings** tab: describe your channel, pick Short/Long, set timezone and publish times.
2. Paste two free keys: Gemini (aistudio.google.com/apikey) and Pexels (pexels.com/api).
3. YouTube access: console.cloud.google.com > new project > enable "YouTube Data API v3" >
   OAuth consent screen (External) > **Publish app (In production)** > Credentials > Create OAuth
   client ID > **Desktop app** > download JSON. In the app click **Import client_secret.json**,
   then **Log in to YouTube**. (Leaving the app in "Testing" makes the login expire every 7 days.)
4. Click **Save settings**. Add a few topics on the **Topics** tab (or let the AI plan them).
5. Press **Make video only** first and check the result in the videos folder, then **Start autopilot**.

Autopilot only runs while the app is open and the PC is on. Your data (settings, keys, videos,
database) lives in `%APPDATA%\YTAgent`.

## Notes
- Watch the first ~10 videos by hand. Repetitive, low-effort videos can lose monetization.
- Clipper: only use videos you own or have permission to reuse.
- Exact word-timed captions: set `captions.timing: whisper` in `config.yaml` (slower, larger).

## When something goes wrong
- Press **Check setup** on the Autopilot page. It tests the internet, AI key, voice, footage key and
  YouTube login, and says exactly how to fix each problem.
- Press **Copy log** (bottom of the window) and send it to whoever is helping you. The same text is
  saved in `%APPDATA%\YTAgent\app.log`.
- Failed topics: **Topics > Retry failed**. Videos that were made but not uploaded stay saved and upload
  on the next run.
