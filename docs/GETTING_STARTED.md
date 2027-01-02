# Getting started on Windows

ImageSorter is a Windows app. It finds the photos and videos in the folders you give it, reads
their dates, places and cameras, makes previews and shows everything as one timeline. With smart
search on, you can also describe what you are looking for ("dog in the snow", "receipt from the
bakery") and it finds it, even the right moment in a video.

Your files are never changed or uploaded; only **Clean up** moves files, and only
when you ask for it: to the Recycle Bin (or a `bin` folder on USB drives), or into sorted folders. Everything stays on your PC, unless you let Claude search
your library (off until you turn it on; see *Ask Claude* below). With the phone page or the
Android app (also off until you turn it on), your own phone can search the library through
Tailscale.

To run ImageSorter on a NAS instead, and use it from any browser at home, see [NAS.md](NAS.md).

## 1. Get the app

1. Open the [releases page](https://github.com/patschgoo/ImageSorter/releases/latest) and click
   **ImageSorter-<version>-setup.exe** under **Assets**.
2. Open the downloaded file. If Windows says **"Windows protected your PC"**: click **More info**,
   then **Run anyway**. This warning shows for every app that is not signed yet.
3. Click through the setup. It needs no administrator rights and installs ImageSorter for you
   alone (to `%LOCALAPPDATA%\Programs\ImageSorter`), with an entry in the Start menu and, if you
   tick it, an icon on the desktop.

**Updates.** Settings → About → **Check for updates** asks GitHub whether there is a newer version.
With the installed app, **Update now** downloads the new setup, checks it against the release,
closes ImageSorter, installs the update and opens ImageSorter again, in about a minute. Your index,
the people you named, albums and the downloaded models are kept. **Check once a week** (Settings →
About; off at first) asks GitHub once a week and shows a note when there is a new version; nothing
is installed without your click. The zip (below) cannot update itself: download the new zip.

**Uninstall** from Windows Settings → Apps. It asks whether to delete your index, previews and
models too (`%LOCALAPPDATA%\ImageSorter`); the answer is No unless you choose Yes. Your photos and
videos are never touched.

**Without installing.** The release also has a zip: unpack it to a folder that stays put and
double-click **ImageSorter.exe**. Keep the whole folder together. The newest build of every change
is under [windows-app builds](https://github.com/patschgoo/ImageSorter/actions/workflows/windows-app.yml)
→ a run with a green tick → **Artifacts** (needs a GitHub sign-in).

Needs 64-bit Windows 10 (version 1903 or newer) or Windows 11. The window uses Microsoft Edge
WebView2, which is part of Windows 11 and comes with Microsoft Edge on Windows 10. ExifTool and
FFmpeg are included. A graphics card that supports DirectX 12 makes smart search, faces and speech
faster; without one, everything runs on the processor.

## 2. Using it

**Add a folder.** Click **Add a folder** and choose where your photos and videos are: the phone
backup folder, `WhatsApp Images`, Telegram downloads, an external drive, or a whole drive like
`D:\`. Add as many as you like. Start with a smaller folder (around 10 GB) to see how it behaves.

**Indexing runs by itself.** The card at the bottom left shows what it is doing: *Looking for new
files*, *Reading dates and places*, *Making previews*. You can browse while it works. **Pause**
stops it; finished work is kept and it carries on where it stopped. Every time the app starts it
quickly checks your folders for new files.

**Library.** Newest first, grouped by month. Use the buttons and chips at the top to show only
photos or videos, or one source (camera, WhatsApp, Telegram, screenshots, ...). The search box
matches file and folder names, cameras, apps, dates such as `2023-07`, and the text in your
pictures.

**Dates.** The date button at the top (**All dates**) opens a calendar with three views:

- **Month:** the whole month, each day with a picture from it and how many there are. Click a day to see
  it; click a second day for everything in between; click the month's name for the whole month.
- **Year:** the whole year as twelve small months, darker to brighter by how many pictures each
  day has, so trips and holidays stand out. Drag across days for a range; click a month's name
  for that month.
- **All years:** every year with how many photos and videos it has.

Below them: **This day in other years**, **Last 30 days** and **No date**. With a day picked, the
line above the pictures names the weekday, goes to the day before or after that has pictures,
and lists the same day in other years.

Without a date picked, the **date rail** on the right edge of the library shows the years. Move
the mouse along it to see the month under it, and click (or drag and let go) to jump there.

On the phone page the calendar button next to *All / Photos / Videos* opens the month view, with
the years above it to jump between them.

**Set up everything.** After your first folder, one card above your photos lists the four AI
features (smart search, People, what is said and heard, what happens in videos and Ask) with their
sizes. Smart search and People are ticked at first; tick what you want and click the button. The
models are downloaded one after another, with one bar for all of them and one **Cancel**. You can keep
using the app meanwhile, and an interrupted download continues where it stopped, also after a
restart. What you leave out can be added any time in Settings → Downloads and space.

**Smart search.** Its model is downloaded once (504 MB). Then a new step, *Making pictures searchable*, looks at every photo and
at every video every 2 seconds. With a graphics card this is quick; on the processor alone it can
take around an hour per 10,000 photos, so leave it running. Pause works as for the other steps,
and you can search while it works (pictures it has not looked at yet are not found yet).

Then type what you see in your mind's eye:

- `dog in the snow`, `sunset at the beach`, `people eating pizza`, `ein Zug am Bahnhof` (German and
  many other languages work)
- `receipt`, `screenshot of a chat`, `whiteboard`
- combine with the filters: **Videos** + `birthday cake`, or 2023 in the calendar + `mountains`

Results come best first. A video opens at the moment that matches (the tile says *at 0:42*). If
nothing really matches, it says so and shows the closest pictures anyway. Words still count: a
file or folder name, an app or the text in a picture that contains your words moves it up.

**Find similar.** In the viewer, **Find similar** shows the pictures that look most like this one;
for a video, like the moment you are watching.

**Text in pictures.** Screenshots, receipts, letters and signs are read with the text recognition
built into Windows (no download), in the languages installed in Windows. Search for any word on
them; the viewer shows the text with a **Copy** button. To add a language: Windows Settings →
Time & language → Language & region → add the language (with its basic typing / text
recognition feature).

**People.** Click **People** and **Turn on**. It downloads two small face models once (39 MB),
then a step called *Finding faces* looks at every photo and at a few moments of every video, and
groups the faces into people. Nothing leaves your PC. Then:

- Click a person to see all their photos, and type a name at the top. **Same person as...**
  merges two groups that are one person; **Hide** keeps someone out of the People screen.
- In the viewer, *People in this photo* lists everyone found. Click a name to see that person,
  **Who is this?** to name a face, or **×** to say it is not that person. Your corrections are
  kept when new photos come in.
- Search with names: `Anna`, `Anna beach`, `Anna Tom` (photos with both).
- **Settings → People** turns it off again or forgets every face and name.

**What is said and heard in videos.** Turn it on from the banner or in **Settings → Speech and
sounds**. It downloads the speech and sound models once (about 1.4 GB; 2 GB with a graphics card),
then two steps listen to every video: *Listening to what is said* writes down the speech with the
second it was said, in the language spoken (German, English and about 100 more), and *Listening to
sounds* notes what can be heard every 10 seconds. Nothing leaves your PC. Then:

- Search for words someone says: `happy birthday`, `Wo ist der Schlüssel`, `my boot is full of
  water`. The video opens a moment before it is said, and the result shows the sentence.
- Search for sounds in English: `dog barking`, `applause`, `waves`, `church bells`, `fireworks`.
  Only searches that name something you can hear are compared with the sounds, so a search for a
  name or a place never finds random videos by their sound.
- In the viewer, *Said in this video* lists everything that was said; click a line to play the
  video from there. **Copy** copies the whole transcript.
- On the processor, writing down speech takes a little under half as long as the video plays
  (a 9-minute video took 3½ minutes in a test). **Fast** in Settings uses a smaller model: about twice as quick,
  with twice as many wrong words. With a graphics card the large model runs there.
- **Settings → Speech and sounds** turns it off, forgets everything that was written down, or
  removes the models.

**What happens in videos.** Turn it on from the banner or in **Settings → What happens in
videos**. It downloads a small vision-language model once (Qwen3-VL 2B, 1.5 GB, with a graphics
card; Qwen3.5 2B, 1.8 GB, without one), then the step
*Describing videos and photos* looks at every video. A video is cut into parts where the picture
changes (at most 12); each part gets a sentence or two and tags, and the whole video gets a short
summary. Nothing leaves your PC. Then:

- Search what happens: `kids opening presents`, `boat trip`, `someone bowling`. The video opens
  at the part that matches, and the result shows its description.
- In the viewer, *What happens* shows the summary and the parts; click a part to play the video
  from there. Click a tag to see everything with that tag. Your most used tags are also shown
  above the library.
- Descriptions and tags are in English, or in German if you choose **Deutsch** under *Language*
  (changing it describes everything again). Searching works in both languages either way, but a
  German compound word does not find its parts (`Geburtstagskuchen` is not found by `Kuchen`).
- They come from the pictures and, once *What is said* has written a video's speech down, from
  what is said too: a video described before that is described again. They can be wrong and they
  never name people (use **People** for that).
- **Describe photos too** adds photos. It is on at first only with a graphics card, because on the
  processor alone it takes several seconds per photo.
- On the processor (4 cores), a part of a video takes about 25 seconds; a graphics card should
  be much faster.
- **Settings → What happens in videos** turns it off, switches to the other model, forgets
  every description and tag, or removes the model.

**Ask on this PC.** Once the description model is downloaded (see above), an **Ask** button
appears in the search box. Type a question, like `When was Mia at the beach?` or `Where were we in
summer 2023?`, and press **Ask** (or Ctrl+Enter). The description model turns the question into a
search, ImageSorter runs it, and the model writes a short answer from what was found; numbers like
[1] open that photo or video, and everything found is shown below. Nothing leaves your PC. It
takes about half a minute on the processor and is less sharp than Claude: check the photos it
shows. While the model is describing videos, a question waits for the current video part.

**Ask Claude.** If you use [Claude Desktop](https://claude.ai/download), it can search your
library for you and answer questions like "find the video where Mia blows out the candles", "what
did we do on 3 August?" or "which towns did we visit in summer 2023?". In **Settings → Ask
Claude**:

1. Turn on **Let Claude search my library**.
2. Click **Add to Claude Desktop**. This adds ImageSorter to Claude Desktop's settings (a copy of
   the old settings file is kept next to it, ending in `.before-imagesorter`).
3. Quit Claude Desktop completely (also from the icon in the corner of the taskbar) and open it
   again. Ask about your photos; Claude asks you before it uses ImageSorter the first time.

ImageSorter does not need to be open for this. What Claude gets goes to Anthropic with your chat,
so you choose what it may see:

- Always, while it is on: dates, places, the names you gave people, descriptions of what happens,
  what is said in videos, text in pictures, and file names.
- **Pictures** (off at first): Claude may look at a photo, or a moment of a video, that it found. A
  small copy is sent (512 pixels on the longest side unless you choose another size), never the file.
- **Folders** (off at first): the full path of each file instead of only its name.
- **Blur faces of people without a name** (on at first, with *Pictures*): in pictures sent to
  Claude, every face that is not one of the people you named is blurred. It uses the face models
  of **People**, so turn People on first; until then no pictures are sent.
- **Keep video frames on this PC** (off at first, with *Pictures*): a frame every 15 seconds of
  each video is kept next to the index, so Claude can look at a video even while its USB drive
  is unplugged (otherwise it only gets the small preview). About 0.2 MB per minute of video;
  **Delete kept frames** removes them again.
- Never: your files themselves, people you hid, and faces you did not name. Claude can only read;
  it cannot change, move or delete anything.

**Library on a NAS.** When ImageSorter runs on a NAS, Claude Desktop on your PC can search it
too. On the NAS (in the browser): **Settings → Ask Claude**, turn on **Let Claude search my
library** and click **Make a key for a PC**; the key is shown once. On the PC with Claude Desktop, install
ImageSorter, open **Settings → Ask Claude → My library is on a NAS**, enter the NAS's address
(`http://<your NAS>:8642`) and the key, and click **Connect**. The choices of what Claude may see
are made on the NAS, and **Remove** next to a key there stops that PC at once.

Under **Shared with Claude** every request is listed with what it sent. To stop, turn off **Let
Claude search my library** (Claude then gets no answers) or click **Remove**. Other apps that
support MCP can use ImageSorter too: **Set it up by hand** shows the entry to add.

**On your phone.** In **Settings → Phone** you can turn on the *phone page*: your library in the
phone's browser, at home and away, through [Tailscale](https://tailscale.com) (free for personal
use). Tailscale puts your PC and your phone in a private network of their own, encrypted, on Wi-Fi
and on mobile data; nothing is opened to the internet, and ImageSorter answers only there.

1. Install Tailscale on the PC and sign in. Install Tailscale on the phone (Play Store) and sign
   in with the same account.
2. In ImageSorter, turn on **Phone page**. If Windows asks whether ImageSorter may use the
   network, allow it.
3. Click **Pair a phone** and scan the QR code with the phone's camera. The page opens in the
   phone's browser.
4. To install it as an app, turn on HTTPS for your Tailscale network once: at
   [login.tailscale.com](https://login.tailscale.com) → **DNS** → **HTTPS Certificates** →
   *Enable HTTPS*. ImageSorter then gets a certificate for the PC's Tailscale name from Tailscale
   (renewed by itself), and the phone page moves to a secure `https://<pc>.<tailnet>.ts.net`
   address on its own. **Settings → Phone** shows whether HTTPS is ready. Now **Add to Home
   screen** in the browser menu (Safari: the Share button) installs it like an app.

On the phone you can search (the same search as on the PC), scroll the timeline, open photos and
play videos (from the PC, so a long video uses mobile data), see what happens and what is said,
and browse **People** and **Places**, with a map of your photos (pinch to zoom, tap a group to see
it), and **Travel**: your trips by year, each one day by day, and the places you pinned to visit. You can also **Ask** a question if the description model is downloaded. In the viewer, the
star marks a favourite and the album button adds the photo to an album, takes it out, or starts a
new album. If you turn it on, a phone can also upload photos and set pins on the globe; albums
are renamed and deleted on the PC, and nothing is ever deleted from the phone page. Turn off
**Stars and albums from the phone** in Settings → Phone to keep phones look-only. The PC must be
on and ImageSorter open (or waiting in the tray with *Start with Windows*). Each phone is paired once; **Settings → Phone** lists the paired phones and removes one you
no longer use. If the phone cannot open the page, check that Tailscale is on, on both, and that
Windows allows ImageSorter on the network (Windows Security → Firewall → Allow an app).

**The Android app.** Download `ImageSorter-<version>-android.apk` from the release page (Settings → Phone
shows a QR code for it) and open it; Android asks once to allow apps from this source. Choose
**On this phone** to sort the phone's own photos without a PC (kinds, stars, albums, places, Clean
up), or **With my PC** and scan the pairing QR code from Settings → Phone. Paired, **Backup to PC**
sends new photos and videos by itself (pick the folders, Wi-Fi only, while charging), **Share →
ImageSorter** sends any photo, and the library opens inside the app. The app updates itself from
the release page (Settings in the app). The switch at the top moves between **This phone** and
**On PC**, and the gear next to it opens Settings. At the largest system text size the buttons and
tabs shrink together so words stay whole. It has not been tried on a real phone yet.

**New phone photos without cables (iPhone, or without the app).** With [Syncthing](https://syncthing.net), the photos and
videos you take on the phone are copied to the PC by themselves:

1. Install Syncthing on the PC (Settings → Phone → **Install**, or *Syncthing Windows Setup*) and
   **Syncthing-Fork** from F-Droid on the phone (the original Android app was discontinued; there
   is none for iPhone), and connect the two (scan the PC's device ID with the phone).
2. On the phone, share the camera folder (`DCIM/Camera`) with the PC as **Send only**, so nothing
   on the phone is ever changed from the PC. On the PC, accept it into a folder like
   `Pictures\Phone`.
3. Add that folder to ImageSorter (**Folders**). ImageSorter sees that Syncthing keeps it in step
   (the `.stfolder` inside it) and looks for new files every 2 minutes, so new photos appear in the
   library, and on the phone page, by themselves. Files Syncthing is still copying wait until they
   are complete. With Tailscale on, this also works away from home.

**Places.** Photos with GPS (most phone photos) get the name of their town and country, from a
list of towns built into the app, so nothing is looked up online. WhatsApp and Telegram remove the
location, so their photos have none. Photos and videos without GPS (from a camera, say) get a place
worked out from the rest of your library, marked *Probably* in the viewer, which says what it came
from. The first of these that works is used:

1. **Set by you:** in the viewer, **Set place…** (or **Change…**) next to *Place*. Type a town, an
   island, a region or a country, and choose whether it is for this photo only, for everything in
   its folder from that day, or for the whole folder. What you set wins over everything, even over
   GPS, and helps place the photos taken around it. **No place** takes a wrong place away; **Work it
   out again** undoes what you set.
2. **A photo with a place taken within two hours** (usually your phone): its town.
3. **The photos before and after it agree:** the last photo with a place before it and the first
   one after it are in the same town, at most 3 days apart: that town. In the same island, region
   or country, at most 7 days apart: that, without a town (*Somewhere in Spain*). On a day you
   crossed a border, nothing. A photo with only a date uses all the places of that day.
4. **The folder's name:** `2019 Mallorca`, `Urlaub Toskana`, `Spanien/Valencia`, `Bayern`, in
   English, German and other languages: towns of 15,000 people or more, countries, regions and
   the well-known islands and holiday areas (`Mallorca`, `Kreta`, `Sylt`, `Bali`, ...). Not when
   the GPS photos of those hours were taken somewhere else, and names that are also everyday words
   or first names (`Sofia`, `Florence`, `Essen`) only when the GPS photos of those hours agree.
   It also makes rule 3 more exact (Valencia instead of *Somewhere in Spain*).
5. **Its folder mates:** nearly all the photos with a place in its folder (a folder of one trip, at
   most a month) are in one town or country, and this one is from those days or has no date.

**GPS logs.** If your camera has no GPS, a log of where you were fills the gap. At the bottom of
the **Places** screen, **Add a GPS log…** reads:

- a **GPX** file from a GPS watch, a bike computer or a tracker app;
- your **Google location history**: the Takeout zip (or the `Records.json` / *Semantic Location
  History* files in it), or the Timeline export from Google Maps on an Android phone
  (`Timeline.json`) or an iPhone (`location-history.json`).

A photo without GPS taken within 15 minutes of a point in the log gets that point's place (before
rule 2 above; what you set by hand still wins). The time is compared in UTC when the photo knows
it, otherwise in the local time of the place the point is in, worked out offline from that town's
time zone, so a camera set to local time on the trip matches too. The viewer says *From your GPS
log …*, and the photos placed this way lend their place to the ones around them. The log stays on
your PC; **Remove** takes it and the places it gave away again.

Videos that store their time only in UTC (many cameras) are compared in UTC, and once their place
is known they show the local time of that place. The **Places** screen shows a world map with your
photos (scroll or use + and − to zoom, drag to move, click a group of photos to see them) and a
list of countries, islands and towns; photos that only know the country are counted as
*Somewhere in …* and are not on the map. Search for places by name: `Lisbon`, `Lissabon`,
`Portugal`, `Mallorca`, or with other words: `beach Lisbon`.

**Camera clocks.** With smart search on, ImageSorter also checks camera clocks: when your camera and
your phone took pictures of the same moment (the same view, the same people), the difference
between their times shows how far the camera's clock was off, for example still on home time on a
trip abroad. Where at least three such pairs agree, every photo and video from that camera on
that trip (until a pause of two days) is moved to the right time, and the viewer says *Corrected
by +1 h: the camera's clock was off*. Then the camera's photos also get the right place.

**Viewer.** Click a picture or video. On the right you see the date and *where the date came from*
(the camera, the file name, ...), the camera, the size and length, the place (click the town to see all photos from there; **Show on map** for files with their own GPS), the people in it,
what happens and what is said in a video, and every copy of the file. **Open** opens it in your usual photo app, **Show in Explorer** shows
the file. Keys: ← and → for previous and next, Esc to close.

**Show on map** opens OpenStreetMap in your browser with the photo's coordinates. Apart from
*Ask Claude*, that is the only time anything about a photo leaves your PC, and only when you click
it. The globe and map on the Places screen come with the app; zoomed in close, the globe loads
street and terrain tiles from OpenTopoMap, which then sees which area you look at (never your
photos). Settings → Globe → *Online map close up* turns that off.

**Favourites and albums.** In the viewer, **Add to Favourites** gives a photo a star and **Add to
album…** puts it in an album (or makes a new one). To do this for many at once, click **Select**
above the library, click the photos and videos (Shift-click picks everything in between) and use
the bar at the bottom. **Albums** on the left lists Favourites and your albums; open one to see it
like the library. An album remembers its photos by their content, so moving or renaming files does
not break it, and deleting an album never deletes photos.

**Copy out.** **Copy all …** above the library copies everything it shows now (after your search,
filters, a day, a person, a place or an album) into a folder you choose; with **Select** only what
you picked. Choose how the copies are sorted: **By date** (`2024\2024-08-14\…`), **By place**
(`Spain\Palma\…`) or **All in one folder**. The originals are copied as they are. Copying again only
adds what is new; files on a drive that is not connected are left out and counted.

**Clean up.** Finds **Series** (bursts and the same shot taken several times, from the same camera,
a few seconds apart), photos that **Look the same** (a smaller copy from WhatsApp, a photo saved
again) and **Copies** (the very same file in more than one place). The best one is marked: the
sharpest and best lit of a series, the biggest of the look-alikes. **Others to the Recycle Bin…**
moves the rest to the Windows Recycle Bin; in Copies, **Recycle Bin…** next to a place moves that
copy (never the last one). Or **Favourite the best**, or put the others in an album to look at later.
Copies also lists copies on drives that are not connected now, such as a backup drive: pick the
drive and connect it to put its copies away. **Old screenshots and downloads** lists screenshots,
screen recordings and pictures from the internet from more than a year ago (favourites left out),
to clear away in one go. **Bin on drives** is explained below.

**Edited photos and videos.** When you edit a photo and the editor saves the edit as a new file,
ImageSorter pairs it with the original: by name (iPhone's `IMG_E1234` next to `IMG_1234`, Google
Photos' `-edited` or `~2`, Lightroom's and Photoshop's `-Edit`), or because it comes from the same
camera at the same second, looks alike (also cropped) and was saved by an editing program. The
library shows the edit with an **Edited** mark; the original is behind it. In the viewer,
**Edited / Original** switches between them, on the phone page too. Clean up never offers one of the two as a duplicate of
the other; its **Edited** tab lists every pair, with **Keep only the edit…** and **Keep only the
original…** (keeping both is fine). A star, albums, and a kind or place you set on the original are
copied to the edit when the pair is first found, and when a photo is edited and saved over itself,
they stay with it. With smart search on, a trimmed video is paired with the full one too, and the
same video re-encoded (sent on, made smaller) is listed under **Look the same**.

**The Recycle Bin.** ImageSorter never deletes a file for good. **Recycle Bin…** (in Clean up, in the
viewer, and in the bar under **Select**) moves files to the Windows Recycle Bin, where you restore
them like any file deleted in Explorer. Not on a NAS.

USB sticks and memory cards have no Recycle Bin (Windows would delete for good). There ImageSorter
moves what you put away into a folder named `bin` at the top of that drive, with a `README.txt`
explaining it; the files leave the library but are still on the drive. **Clean up → Bin on
drives** lists them by drive: **Put back** returns a file to where it was, and **Delete for
good…** deletes it for real, after a warning that says how much and that it cannot be undone. A
drive that is not connected is listed too; connect it to put back or delete. You can also move
files out of `bin` yourself in Explorer. Files on network drives are left alone: delete them
there if you want.

**Kinds.** Next to where a file came from (camera, WhatsApp…), ImageSorter shows what it is: a
camera photo or video, a **screenshot**, a **screen recording**, or a picture **downloaded** from
the internet. It decides from the name and folder (in several languages, also `RPReplay` and
iPhone's `IMG_1234.PNG` with its own screenshot note), the note Windows keeps on downloaded files
(with the website), a downloads folder, web formats like WebP and GIF, camera data, and the shape
of a screen (a PNG exactly the size of a monitor, or a picture as tall as a phone screen without
camera data). A photo from one of your own cameras in Downloads (a cloud download) stays a camera
photo.

Most pictures received in a messenger (WhatsApp strips everything) have none of these signs. They
get a kind in two more ways. If a picture in your library looks the same (the original screenshot
on your PC, or the camera photo that was sent), it takes that one's kind: *Looks the same as
IMG_1234.jpg, which is a camera photo*. And with smart search on, the rest are judged from the
picture itself: a photo, a screenshot, or a meme, drawing or graphic from the internet; only clear
cases get a kind. **Change…** next to *Kind* in the viewer (or **Kind…** in the bar under
**Select**) sets it by hand; that wins, and **Let ImageSorter decide** undoes it. The
filters **Only camera photos**, Screenshots, Screen recordings and Downloaded are above the
library; the viewer's **Kind** line says why. Downloaded pictures get no place and give none to
other photos, and screenshots give none, so they cannot put your holiday in the wrong town.

**Events and best shots.** **Albums → Events** shows your library sorted by itself into trips, days
out, celebrations and times at home, by year. Birthdays, Christmas, weddings and parties are
recognised from what the photos show (smart search) or from their descriptions; names come from
People ("Birthday with Lena and Tom"). An event opens with its best shots, then its photos by moment;
a burst shows as one photo with its count. Every photo gets a score from 0 to 100 (sharpness, light,
and with People on: faces in focus, eyes open, nobody cut off). Open a burst to see each score and
what holds a photo back, and pick another by hand; **Not a best shot** in the viewer keeps a photo out.
**Keep as album** turns an event into a normal album.

**Sort folders.** **Clean up → Sort folders** tidies the real folders on your drive so they make sense
without ImageSorter too: by year and month with events (`2024\2024-08-02 Riva del Garda`), by year and
month, or by country, town and year. Every run starts as a preview, and nothing moves until you start
it; it can also copy into a new folder or build the tree out of links instead. Nothing is deleted or
overwritten, RAW + JPEG, Live Photos, sidecars and edits stay together, and stars, albums, people and
places follow each file. **History** undoes any run, does it again or finds where a file went;
**Keep it sorted** sorts new photos as they arrive. Try it on a copy of a folder first.

**Save a video moment.** In the viewer, **Save this moment…** on a video: drag the amber handles over
the part you want and press **Save** to get an MP4 of just that part, which opens in any app. **Add to
clip bin** collects moments from several videos (on the phone: **Mark for editing**); **Save all as one
video…** joins them into one MP4. For DaVinci Resolve, Premiere Pro or Final Cut Pro, set **For** to
that program to also get a timeline file to import (File → Import → Timeline in Resolve, File →
Import in Premiere), pointing at the originals or at trimmed copies.

**XMP sidecars** (Settings; off by default) write stars, albums, people and places into a small
`.xmp` file next to each photo, so Lightroom, digiKam, darktable and other programs show them too. A
favourite gets 5 stars; albums, people and places become keywords; named faces become face areas. The
photos themselves are never written to, values set in another program stay, and **Remove…** takes out
everything ImageSorter wrote. In Lightroom Classic use Metadata → Read Metadata from Files to bring
changes in.

**This PC** (Settings, Windows): **Keep the PC awake while indexing** (on by default) stops Windows
from sleeping while ImageSorter indexes or sorts folders. **Pause for games** (on by default) makes the
AI steps wait while a game runs full screen or the NVIDIA card is busy. **Wake the PC**: the Android
app can switch a sleeping PC on at home over the Wi-Fi (Wake-on-LAN); this card shows whether Windows
lets the network card wake the PC and how to allow it (also in the BIOS). A network cable works best.

**When something outside fails** (the full list is in [FALLBACKS.md](FALLBACKS.md)): model downloads
try a mirror you set (Settings → Downloads and space → **Mirror**), then Hugging Face, then
ImageSorter's own copy on GitHub; **Add from a folder…** takes model files you downloaded yourself. If
the graphics card fails, the AI steps switch to the processor (slower) and try the card again after
15 minutes. Without ExifTool, dates and places are read the basic way and read again later.

**Folders** lists your folders, how many files each has, and whether its drive is connected.
Removing a folder only removes it from ImageSorter; your files are not touched.

**Help** on the left explains every screen, with a box to find a topic, and the **?** at the top of each
screen opens that screen's topics beside it. The phone page has its own **?** at the top, and the
Android app has **Settings → How it works**.

**Appearance** (Settings): **Theme** Light, Dark or *Like Windows*, and **Language** English,
Deutsch, Français, Español, Italiano, Nederlands or *Automatic* (follows Windows). Both apply to the phone page too, where *Like Windows*
and *Automatic* follow the phone. Descriptions of videos have their own language (Settings → What
happens in videos).

**Downloads and space** (Settings) lists what comes with ImageSorter (ExifTool, FFmpeg, the towns and
the world map, Windows' text recognition), what each AI feature downloads, how big it is and about
how long it takes on your connection (50 Mbit/s is assumed until the first download measures yours),
and how much room the index takes, part by part. While a model downloads, its speed and the time left
are shown. **Set up the rest** turns on every feature that is still missing, **Download and turn on** one
of them. Under **Programs you can add**, **Install** installs Tailscale or Syncthing with winget,
the installer built into Windows (Windows may ask for permission; without winget you get the
download page), and **For the phone…** shows QR codes to the phone apps. ImageSorter cannot install
anything on a phone; the Android app comes from the QR code in Settings → Phone.

**Settings:** skip folders with a `.nomedia` file (app caches, WhatsApp "Private"), skip
OneDrive/Dropbox files that are only in the cloud (on by default, so nothing gets downloaded),
where ExifTool is, and smart search:

- **Standard** (504 MB) is good for most libraries. **Best** (1.6 GB) finds more, especially
  specific things, but needs a graphics card and indexing takes about 4 times longer. Switching
  keeps the old results until the new ones are ready; **Remove** frees the space.
- **Use the graphics card** (on by default) uses any DirectX 12 card: NVIDIA, AMD or Intel. Turn
  it off if video editing needs the card while ImageSorter indexes; games are handled by **Pause
  for games** (Settings → This PC).

**Look for new files every hour** (on by default): while ImageSorter is open, your folders are
checked once an hour, and at every start.

**Start with Windows** (Settings → Starting and running; off by default): ImageSorter starts when
you sign in, without a window, as an icon in the notification area (the tray). New files are found
every hour, new phone photos arrive and the phone page works without opening ImageSorter. Closing
the window then keeps it in the tray; click the icon to open it, or **Quit ImageSorter** in its
menu to close it. Turning the setting off (or uninstalling) removes it from the start-up apps.

**Backup of your work** (Settings): **Save** writes one small file with the names of people (and
which faces you put with whom), places you set by hand, favourites, albums and settings: what
ImageSorter cannot work out again by itself. Keep it on another drive or in the cloud. **Restore**
adds such a file to a library, also a new one or one on another PC; faces that are not found yet are
put in place as soon as ImageSorter finds them. A copy is also saved next to the index every week
(`backups`, the newest five).

**Your library index → Move…** moves the index, previews and models to another folder or drive
(for example a bigger SSD). ImageSorter copies everything, starts again from there and then deletes
the old copy. Use a drive that is always connected: while it is not, ImageSorter says so at the
start instead of opening.

## 3. Good to know

- **USB drives:** pictures on an unplugged drive stay in your library, marked as offline. When the
  drive is back, even with another letter (E: becomes F:), it is recognised and nothing is
  indexed again. If you let Claude see pictures, **Keep video frames on this PC** (Settings → Ask
  Claude) lets it look at videos on an unplugged drive too, for about 0.2 MB per minute of video.
- **Moving or renaming** files costs nothing: ImageSorter recognises them by their content. The
  same photo in two folders shows once, with both places listed.
- **WhatsApp and Telegram** remove the date from photos. ImageSorter takes the best date it can
  find (the table below) and tells you in the viewer where it came from.
- **Where the index lives:** `%LOCALAPPDATA%\ImageSorter` (paste that into the Explorer address
  bar). Previews take roughly 20–40 KB per photo or video, smart search about 1.5 KB per photo
  plus the model in `models`. To start over, close the app and delete that folder.
- **Smart search and face model downloads** come from Hugging Face (huggingface.co), once (or from a
  mirror you set, or ImageSorter's own copy on GitHub). Nothing about your
  photos is sent anywhere: the pictures and your searches are processed on this PC.
- **Index on another drive** (for example a fast SSD): Settings → Your library index → **Move…**.
  For experts: the environment variable `IMAGESORTER_HOME`, or
  `ImageSorter.exe --data-dir "E:\ImageSorterIndex"`, start it from any folder instead.
- **Something went wrong?** The log is in `%LOCALAPPDATA%\ImageSorter\logs\app.log`. Send it over
  along with what you did.

### Where dates come from

| In the index | Shown in the viewer as | Meaning |
|---|---|---|
| `exif` | Date from the camera | The camera wrote the capture time (with time zone if the phone saved one). "Corrected by …" when the camera's clock was off (see *Camera clocks*) |
| `quicktime` | Date from the video file | Phone video creation time, with time zone |
| `xmp` | Date saved by an editing app | Written by an editing or photo-management app |
| `quicktime_utc` | Date from the video file (time zone guessed) | Video time in UTC; local time uses this PC's time zone, or the place's once the video has one ("local time of the place where it was taken") |
| `filename` | Date from the file name | Screenshots, Telegram, Signal, WhatsApp Desktop, `IMG_20240501_123045` |
| `filename_utc` | Date from the file name (UTC, converted) | Pixel phones (`PXL_...`) name files in UTC |
| `filename_date+mtime` | Day from the file name, time from the file date | WhatsApp-style name with only the day; the time of day comes from the file's modified time on that day |
| `filename_date` | Only the day is known (from the file name) | Sorted as noon |
| `other_tag` | Date from the file | A creation date in a PNG, AVI or MKV file |
| `nearby` | About … (worked out from the photos before and after it) | The file has no date of its own, but the camera numbered it between two files that do (`IMG_0411` between `IMG_0410` and `IMG_0413`, same folder and camera, at most 3 days apart). Its date is put between theirs |
| `mtime` | No date (the file date is shown, as it may be when it was copied) | Nothing better was found. Such files come last in the library, under **No date**, and are left out of years, date ranges and answers |

## 4. Run from source (for developers)

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
# close and reopen the terminal, then:
cd $HOME
git clone https://github.com/patschgoo/ImageSorter.git
cd ImageSorter
git checkout claude/media-indexing-windows-nas-17d4jn
uv run imagesorter-app
```

`uv` downloads a matching Python by itself. From source, FFmpeg comes with the Python packages;
if ExifTool is missing the app offers to install it with winget (or run
`winget install --id OliverBetz.ExifTool -e`).

Build `ImageSorter.exe` yourself (downloads ExifTool from exiftool.org):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
dist\ImageSorter\ImageSorter.exe --check            # self-test: sample photo, video and screenshot, opens the window
dist\ImageSorter\ImageSorter.exe --check --smart    # also smart search (downloads the model, 504 MB)
```

The self-test uses a temporary folder, writes `check.json` there and exits with 0 when everything
works. The packaged exe has no console, so read `check.json` or the exit code. `check.json` also
says whether the graphics card was used and how long a picture takes. To reuse a downloaded
model, set `IMAGESORTER_MODELS` to a folder; the model is then kept there instead of in the
index folder.

## 5. Command line (optional)

Everything the app does is also available as commands, which is handy for scripts:

```powershell
uv run imagesorter add-root "D:\Photos\2024"   # remember a folder and scan it
uv run imagesorter run                         # do the waiting work (dates, places, previews, smart search, text)
uv run imagesorter status                      # counts, sources, where dates came from, GPS
uv run imagesorter inspect "D:\Photos\2024\WhatsApp Images\IMG-20240501-WA0003.jpg"
uv run imagesorter scan                        # find new, changed, moved and deleted files
uv run imagesorter roots                       # folders and whether their drives are connected
uv run imagesorter remove-root 3
uv run imagesorter config honor_nomedia no     # settings
```

The app and the commands share the same index. Don't run both at the same time; the app refuses
to start twice for the same index.

## 6. Run the tests (optional)

```powershell
uv run pytest
```

This also runs the Windows-only checks (drive identity, long paths, Windows text recognition),
which can't run on other systems. One test uses the real search model; it runs when
`IMAGESORTER_MODELS` points to a folder with the downloaded model and is skipped otherwise. If a
test fails, send the output over.
