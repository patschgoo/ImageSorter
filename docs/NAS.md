# ImageSorter on a NAS

ImageSorter can run on your NAS instead of on a PC. The index, the previews and the AI all
live on the NAS, next to your photos. You use it in the browser on any computer, tablet or phone
at home: nothing has to be installed on them, and the NAS keeps the index up to date on its own.

It runs in Docker (Synology calls it *Container Manager*, QNAP *Container Station*; Unraid,
TrueNAS and OpenMediaVault have it too). It works on NAS models with an Intel or AMD processor
and on ARM models with a 64-bit processor.

## What you need

- A NAS with Docker. Without the AI, ImageSorter uses about 200 MB of memory; each AI model you
  turn on needs about as much again as its download (the biggest, *What happens in videos*, is
  1.8 GB), so a NAS with 8 GB or more is the comfortable choice. (Not yet measured on a real NAS.)
- Your photos and videos in a shared folder on it.
- Space for the index: about 25 KB of previews per photo or video (250 MB per 10,000), plus
  larger previews of the photos you open, plus 0.5 to 3 GB for the AI models you turn on.

The AI (smart search, faces, speech, describing videos) runs on the NAS's processor. That works,
but a NAS is much slower at it than a PC, above all one with a graphics card. The first indexing
of a large library can take days; after that only new files are done, which is quick.

## Set it up

1. Get ImageSorter's files onto the NAS (or onto a PC that can reach the NAS's Docker), for
   example with `git clone https://github.com/patschgoo/ImageSorter.git`.
2. Open `docker-compose.yml` and change the paths on the left:
   - `./imagesorter-data` is where the index goes. Use a folder on a fast disk (an SSD volume if
     you have one), not inside your photos.
   - `/volume1/photo` is your photo folder (on Synology the share *photo* is `/volume1/photo`).
     It is mounted read-only: ImageSorter never changes your files. For more shares add more lines,
     each under `/photos/…`, for example `- /volume1/homes/anna/Photos:/photos/anna:ro`.
   - `TZ` is your time zone (used to show the local time of videos, which store theirs in UTC).
3. Start it:
   - **Synology:** Container Manager → Project → Create, choose the folder with the files, use
     the existing `docker-compose.yml`, then Next until Done.
   - **QNAP:** Container Station → Applications → Create, paste the `docker-compose.yml`.
   - **Anywhere with a terminal:** `docker compose up -d --build` in the folder with the files.
4. Open `http://<your NAS>:8642/` in a browser, for example `http://diskstation:8642/` or
   `http://192.168.1.20:8642/`.

### The first time: choose a password

Because ImageSorter on a NAS can be opened by every device in your home network, it has a
password. The first page asks you to choose it, together with a **set-up code**. The code is
printed in the container's log, so only someone who can manage the NAS can choose the password:

- **Synology:** Container Manager → Container → imagesorter → Log.
- **Terminal:** `docker compose logs imagesorter`.

It looks like `First time: choose a password there with this set-up code: 4F2A-9C1B-77DE`.
A new code is made each time the container starts, until a password is chosen.

If you prefer, set the password in `docker-compose.yml` instead (`IMAGESORTER_PASSWORD`); then
there is no set-up step, and the password can only be changed there.

Each browser and phone logs in once and stays logged in. **Settings → This NAS** lists them and
logs one out (a lost phone, say), and changes the password.

### Add your folders

**Add folder** opens the folders you mounted under `/photos`. Click your way to the folder with
photos and videos and choose **Add this folder**; folders inside it are included. Only folders
under `/photos` can be added.

## Using it

Everything works as on a PC: the library, search, people, places, folders, Ask and the settings.
The differences:

- **Download** instead of *Open* and *Show in folder*: the file is saved to the computer you are
  using.
- **On a phone** open `http://<your NAS>:8642/m` for the phone page (it uses the same password).
  Add it to the home screen to open it like an app.
- **Ask Claude** (Claude Desktop) is not available yet with the NAS version: Claude Desktop runs on
  your PC and cannot reach the NAS's index.
- ImageSorter looks for new files once an hour and when you click **Check for new files**.

## Away from home

Do **not** forward port 8642 on your router to the internet. To use ImageSorter away from home,
put the NAS in your Tailscale network (Synology and QNAP have a Tailscale package; it is free for
personal use) and open `http://<the NAS's Tailscale name>:8642/` on your phone, with Tailscale
switched on there too. A VPN to your home network works as well.

If you put ImageSorter behind your NAS's reverse proxy with HTTPS (Synology: Control Panel →
Login Portal → Advanced → Reverse Proxy), the login cookie is sent over HTTPS only, as long as
the proxy passes on `X-Forwarded-Proto` (Synology's does).

## Updating

Get the new files (`git pull`) and start it again with `docker compose up -d --build`. The index
in the data folder is kept and upgraded.

## Backing up

Everything ImageSorter knows (the index, the names you gave people, your settings) is in the data
folder. Back it up with your NAS's backup app. The previews and AI models in it can be made again,
so they can be left out to save space: `thumbs`, `previews`, `frames`, `kept_frames` and `models`.

## Settings for experts

| Variable | Default | What it does |
|---|---|---|
| `IMAGESORTER_PASSWORD` | (chosen in the browser) | The password; when set, it cannot be changed in the browser |
| `IMAGESORTER_FOLDERS` | `/photos` | The folders that may be added, separated by `:` |
| `IMAGESORTER_PORT` | `8642` | The port inside the container |
| `IMAGESORTER_DATA` | `/data` | Where the index is kept inside the container |
| `TZ` | UTC | The time zone for local times of videos |

Without Docker, on any Linux machine with Python 3.11 or newer, ExifTool and FFmpeg:
`pip install .` and then `imagesorter-server --data-dir ~/imagesorter-data --folders ~/Pictures`.
