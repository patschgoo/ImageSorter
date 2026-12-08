# ImageSorter on a NAS

ImageSorter can run on your NAS instead of on a PC. The index, the previews and the AI all
live on the NAS, next to your photos. You use it in the browser on any computer, tablet or phone
at home: nothing has to be installed on them, and the NAS keeps the index up to date on its own.

It runs in Docker (Synology calls it *Container Manager*, QNAP *Container Station*; Unraid,
TrueNAS and OpenMediaVault have it too). It works on NAS models with an Intel or AMD processor
and on ARM models with a 64-bit processor.

## Two ways to use a NAS

| | ImageSorter **on the NAS** (this page) | ImageSorter **on your Windows PC**, photos on the NAS |
|---|---|---|
| Runs on | The NAS, in Docker | Your PC or laptop (the normal Windows app) |
| Used from | Any browser at home, and the phone page | That PC; the phone page through it |
| AI speed | Slow on a NAS processor (days for the first run of a big library) | Fast, above all with a graphics card |
| Up to date | Always: the NAS checks for new files on its own | When the PC is on |
| Ask Claude (Claude Desktop) | Yes, with a key (see *Using it*) | Yes |
| Text in pictures (receipts, screenshots) | No (needs Windows) | Yes |
| Good when | Several people or devices use it; the PC is often off | One main PC; you want the AI to be quick |

An index made by one cannot be moved to the other yet, so pick one to start with. What you did
yourself (names of people, places set by hand, favourites, albums) can be: Settings → Backup of
your work → Save on one, Restore on the other. For the second way, see [A Windows PC with the photos on a NAS](#a-windows-pc-with-the-photos-on-a-nas)
at the end of this page.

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
     To let phones upload photos (Settings → Upload from the phone), take `:ro` off the one
     share they should go into; ImageSorter then only adds files in its `Phone uploads` folder.
   - `TZ` is your time zone (used to show the local time of videos, which store theirs in UTC).
3. Start it:
   - **Synology:** Container Manager → Project → Create, choose the folder with the files, use
     the existing `docker-compose.yml`, then Next until Done.
   - **QNAP:** Container Station → Applications → Create, paste the `docker-compose.yml`.
   - **TrueNAS:** see [TrueNAS](#truenas) below.
   - **Anywhere with a terminal:** `docker compose up -d --build` in the folder with the files.
4. Open `http://<your NAS>:8642/` in a browser, for example `http://diskstation:8642/` or
   `http://192.168.1.20:8642/`.

### TrueNAS

For TrueNAS SCALE 24.10 or newer and TrueNAS Community Edition (25.04 and later), whose apps run
in Docker. (Not yet tried on a real TrueNAS: tell us how it goes.)

1. **Datasets.** In *Datasets*, make one for the index, for example `apps/imagesorter` on the
   pool with SSDs if you have one. Your photos are probably in a dataset already, for example
   `/mnt/tank/photos`. ImageSorter only reads them.
2. **The image.** TrueNAS's apps cannot build an image themselves, so either:
   - use the ready one, `ghcr.io/patschgoo/imagesorter:latest`, once it is published (see
     *Updating*), or
   - build it once in *System → Shell*:
     ```
     cd /mnt/tank/apps && git clone https://github.com/patschgoo/ImageSorter.git
     cd ImageSorter && sudo docker build -t imagesorter:latest .
     ```
3. **The app.** *Apps → Discover Apps → ⋮ → Install via YAML*, name it `imagesorter`, and paste
   this, with your paths on the left and your time zone:
   ```yaml
   services:
     imagesorter:
       image: ghcr.io/patschgoo/imagesorter:latest   # or imagesorter:latest if you built it
       restart: unless-stopped
       ports:
         - "8642:8642"
       volumes:
         - /mnt/tank/apps/imagesorter:/data
         - /mnt/tank/photos:/photos/photos:ro
       environment:
         TZ: Europe/Berlin
       security_opt:
         - no-new-privileges:true
   ```
   For more photo datasets add more lines, each under `/photos/…`.
4. Open `http://<your TrueNAS>:8642/` and go on with *The first time* below. The set-up code is
   in the app's logs: *Apps → imagesorter → Workloads → the logs icon*.

TrueNAS's own web interface uses ports 80 and 443, so 8642 is free; if another app uses it,
change only the left number (`"8700:8642"`) and open that port instead.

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
- **Ask Claude** (Claude Desktop): Claude Desktop runs on your PC, so it reaches the NAS with a key.
  On the NAS: **Settings → Ask Claude**, turn it on and click **Make a key for a PC** (shown once). On the
  PC: install ImageSorter, then **Settings → Ask Claude → My library is on a NAS**, with
  `http://<your NAS>:8642` and the key. **Remove** next to a key on the NAS stops that PC.
- **On a phone**, stars and albums work as on the PC's phone page; HTTPS for installing it as an
  app comes from your NAS's reverse proxy (see *Away from home*), not from Tailscale.
- **Text in pictures** (screenshots, receipts, signs) is not read: it uses the text recognition
  built into Windows. File and folder names, smart search, what is said and everything else work.
- ImageSorter looks for new files once an hour and when you click **Check for new files**.

## Away from home

Do **not** forward port 8642 on your router to the internet. To use ImageSorter away from home,
put the NAS in your Tailscale network (Synology and QNAP have a Tailscale package; it is free for
personal use) and open `http://<the NAS's Tailscale name>:8642/` on your phone, with Tailscale
switched on there too. A VPN to your home network works as well.

If you put ImageSorter behind your NAS's reverse proxy with HTTPS (Synology: Control Panel →
Login Portal → Advanced → Reverse Proxy), the login cookie is sent over HTTPS only, as long as
the proxy passes on `X-Forwarded-Proto` (Synology's does). Also set `IMAGESORTER_TRUSTED_PROXIES`
to the address the proxy connects from (often the Docker gateway, such as `172.17.0.1`, or a network
like `172.16.0.0/12`). Then ten wrong passwords lock out only the visitor who typed them, not everyone
coming through the proxy; without it, ImageSorter sees every visitor as the proxy.

## Updating

Settings → About → **Check for updates** (or **Check once a week**) says when there is a new
version; on a NAS the container is updated, not the app inside it. Get the new files (`git pull`)
and start it again with `docker compose up -d --build`. The index
in the data folder is kept and upgraded.

With the ready image (`ghcr.io/patschgoo/imagesorter`), pull the new one instead: on TrueNAS
*Apps → imagesorter → Update* (or Edit → Save, which pulls `latest` again); elsewhere
`docker compose pull && docker compose up -d`. The image is published from the project's GitHub
Actions (*Actions → docker → Run workflow → Publish the image*); the first time, its package has to be
made public on GitHub (*Packages → imagesorter → Package settings → Change visibility*) so a NAS
can download it without logging in.

## Backing up

Everything ImageSorter knows (the index, the names you gave people, your settings) is in the data
folder. Back it up with your NAS's backup app. Settings → **Backup of your work** also downloads one
small file with what cannot be worked out again (names of people, places set by hand, favourites,
albums, settings), and a copy of it is saved in the data folder's `backups` every week. Such a file
can be restored into ImageSorter on a PC too, and the other way round. The previews and AI models in it can be made again,
so they can be left out to save space: `thumbs`, `previews`, `frames`, `kept_frames` and `models`.

## Settings for experts

| Variable | Default | What it does |
|---|---|---|
| `IMAGESORTER_PASSWORD` | (chosen in the browser) | The password; when set, it cannot be changed in the browser |
| `IMAGESORTER_FOLDERS` | `/photos` | The folders that may be added, separated by `:` |
| `IMAGESORTER_TRUSTED_PROXIES` | (none) | Reverse proxies in front of ImageSorter, as addresses or networks separated by `,`. Only from these is `X-Forwarded-For` believed, to count wrong passwords per visitor. Leave it empty when nothing sits in front |
| `IMAGESORTER_PORT` | `8642` | The port inside the container |
| `IMAGESORTER_HOST` | `0.0.0.0` | The address to listen on inside the container |
| `PUID`, `PGID` | the owner of the photo folder | The user and group ImageSorter runs as. From 0.11.1 it no longer runs as root: it takes the owner of the first photo folder, hands the index in `/data` over to that user once, and writes phone uploads as that user. If that user cannot read your photos, it says so in the log and runs as root as before; then set these to a user who can (on Synology, `id <your user>` over SSH shows the numbers). `PUID=0` keeps root |
| `IMAGESORTER_DATA` | `/data` | Where the index is kept inside the container |
| `TZ` | UTC | The time zone for local times of videos |

Without Docker, on any Linux machine with Python 3.11 or newer, ExifTool and FFmpeg:
`pip install .` and then `imagesorter-server --data-dir ~/imagesorter-data --folders ~/Pictures`.

## A Windows PC with the photos on a NAS

You can also leave ImageSorter on your PC or laptop and only keep the photos on the NAS. Nothing
has to be installed on the NAS; any NAS that shares folders with Windows (SMB) works, TrueNAS
included.

1. Make sure Windows can open the share in Explorer, for example `\\truenas\photos`. Let Windows
   remember the password (tick *Remember my credentials*), so ImageSorter can open it after a
   restart too.
2. In ImageSorter choose **Add folder** and pick the share. Either way works:
   - a **mapped drive** (`P:`; Explorer → This PC → Map network drive, with *Reconnect at
     sign-in*), or
   - the **network path** itself: type `\\truenas\photos` into the folder picker's address bar.

   ImageSorter remembers the share by its network path, not by the drive letter, so it is still
   the same folder if the letter changes, or on a laptop that maps it differently.
3. The first indexing reads every photo and video once over the network, so it is faster on a
   cable than on Wi-Fi. After that only new and changed files are read.

Good to know:

- The index stays on the PC (in your user folder), which keeps it fast and safe. Do not move the
  index itself onto the share.
- When the NAS is off or the laptop is away from home, the photos on it are shown as *offline*:
  you can still search and browse them with their previews, but not open the files. Nothing is
  removed from the index; they are back when the share is.
- ImageSorter never changes, moves or deletes files on the share.
- New photos on the share are found when ImageSorter starts and with **Check for new files**.
