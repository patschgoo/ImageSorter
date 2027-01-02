# Changes

Each version's section becomes the notes of its release on GitHub
(https://github.com/patschgoo/ImageSorter/releases); `packaging/release_notes.py` adds
how to install.

## Unreleased

- **Old file names no longer stop the check:** one file or folder whose name has characters that
  cannot be read (often from an old computer) stopped its whole folder from being added. Now only
  that file is left out, with a note that names it.
- **Places:** the districts of very big cities count as the city (Tokyo, London, Lisbon), in the
  search and in trip names too. You can search for a month, like "June 2023", in all six languages.
- **Videos:** MKV files get their length. A video that cannot be read no longer stops the others
  when clips are joined into one.
- **NAS:** the texts say NAS where they said PC, a phone is offered the phone page, and ImageSorter
  stops within seconds, also while it looks at photos.
- **Sort folders** no longer forgets a folder that it did not remove, and exact copies stay where
  they are when files are moved.
- **Phone page:** the chosen button is easy to see in the light theme, the buttons under the
  calendar fit on small screens, and the letters of the weekdays are in your language.
- **Languages:** country names, the parts of Downloads and space, and about 30 messages are
  translated too. The years beside the library no longer lie over the photos.
- Choosing a model that is already there stops the download of another one.
- **Select and Copy all are always there:** after about one start in three, the two buttons above
  the photos and the row of years on the right were missing.
- **Look the same compares the pictures themselves:** different receipts, tickets and letters were
  shown as the same picture. Two monthly bills from one template are told apart by the numbers read
  in them. Libraries with tens of thousands of photos no longer stop answering during this step.
- **Sort folders, copy:** the preview says when the drive has not enough space. If it gets full
  anyway, the run stops and says so, and no half-made files stay behind (undo also takes away the
  ones an earlier version left).
- **Sort folders, undo:** also takes away every empty folder the run made, also after a crash, and
  the copies of read-only photos. Starting to sort 20,000 files no longer takes a minute, and a
  drive that cannot hold links (FAT32, exFAT) is named before anything starts.
- **A damaged index:** ImageSorter says so and offers to start a new one, with names, stars, albums
  and places from the newest weekly backup. The damaged one is kept.
- **Windows:** the window fits small screens, and uninstalling with "Yes" also deletes an index that
  was moved to another drive.
- **Smaller things:** "Still looking" ends when only broken photos are left, the Set up everything
  card only shows above the photos, the calendar is no longer cut off at the bottom, and the texts
  say that Clean up can move files when you ask for it.

## 0.17.1

- **Update now works:** in the installed Windows app it downloaded the new version and closed
  ImageSorter, but then nothing was installed. **Versions up to 0.17.0 have this mistake
  themselves, so install this version once by hand** (download the setup below, close ImageSorter
  and open it). Later updates then work with one click again.
- **An update that fails says so:** ImageSorter opens again and shows that it is still the old
  version, with a button to try again. In all six languages.

## 0.17.0

- **Set up everything:** one card above your photos turns on smart search, People, speech and
  descriptions together, instead of one offer after another. Smart search and People are ticked at
  first; you see the size and time before you start. The models download one after another with one
  progress bar and one Cancel. Settings → Downloads and space has **Set up the rest** and a
  **Download and turn on** button for each missing feature. Turning a feature off also stops its
  download. In all six languages.
- **Copying out is safer:** a photo is no longer skipped when a different one with the same name and
  size is already in the folder (it gets " (2)"), and a copy that fails, for example on a full disk,
  leaves no half file behind.
- **Model downloads go on by themselves** after ImageSorter or the PC was closed. Choosing another
  speech or description model during a download now switches to it, and when Hugging Face does not
  answer, ImageSorter changes to its own copy after 20 seconds instead of many minutes.
- **Display:** the word "null" no longer shows under the progress bar and in four other places, and
  the best-shot score in the viewer is readable in light mode.
- **More help:** the Help page now also explains the phone page's bottom bar with Download and
  Share, the Android app's switch at the top (This phone, On the PC) and its gear, and Settings →
  Edited photos → Show originals next to their edits. The **?** on Settings also shows Starting,
  updates and backups. In all six languages.
- **New README** with a banner, a picture tour, screenshots of every feature and a quick start table.

## 0.16.4

- **Words stay whole at the biggest system text:** with the largest text size on the phone, words
  no longer break in the middle. In the Android app the bottom tabs, the photo viewer buttons and
  the backup and share buttons shrink together and wrap only between words, and Cancel and Send
  in Share are the same width. The switch at the top shows "This phone" and "On PC" when they fit
  on one row, otherwise "Phone" and "PC". On the phone page the bottom tabs shrink together, the
  Albums switch drops "My" only when it would need a second row, and page titles shrink to fit.
  On the PC, Settings has a gear icon, the "Checked …" line stays on one row and "Check for new
  files" wraps between words.

## 0.16.3

- **patschgo as author:** the Windows setup, ImageSorter.exe (file properties), the Python
  package and the Docker image now name patschgo as publisher and author, with
  "Copyright (C) 2026 patschgo". The README's licence section carries the same notice.

## 0.16.2

- **"Made by patschgo":** a small light purple credit in Settings → About on the PC and NAS,
  at the bottom of Help on the phone page, and at the bottom of Settings in the Android app.
- **Android app with its version in the name:** the release page now offers the Android app as
  `ImageSorter-<version>-android.apk`, like the Windows setup and zip. The app's own updates and
  the QR code in Settings → Phone use the new name. A copy under the old name
  `ImageSorter-android.apk` stays on the release, so phones with ImageSorter 0.16.1 or older still
  find the update. The QR code now leads to the app of the same version as the PC.

## 0.16.1

- **New icon:** ImageSorter has a new icon on Windows (taskbar, desktop, tray, setup), on the
  Android home screen and in the browser: a grid of grey tiles with one amber photo lifted out of
  the middle, for the moment you were looking for. The Android app now also has a themed icon, so
  it takes the colour of your wallpaper when themed icons are on.
- **Help everywhere:** every PC screen has a **?** at the top that opens its own help beside it,
  with **More in Help** for the whole topic. The Help page has new topics for events and best shots,
  Sort folders, saving a video moment, XMP sidecars, This PC (awake, games, waking it), the Android
  app and what happens when a download or the graphics card fails, and no longer says models come
  only from Hugging Face or that Syncthing is the way to get phone photos. The phone page has a
  **?** at the top with a short help that takes you to each part, and the Android app has **Settings
  → How it works**. The first start on the PC says what comes after adding a folder. The README and
  the Getting started guide cover everything up to 0.16.0. In all six languages.

## 0.16.0

- **Save a video moment:** in the viewer, a video now has **Save this moment…**. Pick the part
  (drag the amber handles over the video, type the times, or "Set to now" while it plays; frames of
  the part are shown) and press Save: you get an MP4 video of just that part, which opens in any app
  (Clipchamp, Photos, VLC, the phone). No video editor is needed. The original is never changed.
- **Clip bin:** **Add to clip bin** collects moments from several videos (also marked on the phone
  page with **Mark for editing**, when the phone may change things). Change their order, change a
  moment, remove it, then **Save all as one video…** joins them into one MP4, one after the other
  (videos of different sizes and frame rates are fitted to the first). A note above the library
  shows the bin when it has moments.
- **For a video editor (optional):** "For" can be DaVinci Resolve, Premiere Pro, Final Cut Pro or
  Other. Then ImageSorter also writes a file the editor imports: a timeline (Final Cut 7 XML for
  Resolve and Premiere, FCPXML for Final Cut Pro) and an EDL for other programs. Three ways: an
  **edit list** that points at the original videos (no copy, takes no space), a **trimmed copy,
  exact** (re-encoded) or a **trimmed copy, fast** (cut at keyframes, no re-encoding; the timeline
  skips the extra part). Copies can get 2 or 5 extra seconds before and after for transitions, and
  the timeline still starts at the moment. Clips are named after what is said in them when speech
  was read. Files are never overwritten ("(2)"). On a NAS the result is a zip to download
  (copies only).
- **Fallbacks for everything outside ImageSorter** (list in `docs/FALLBACKS.md`):
  - **Graphics card failing** (driver update, reset, out of memory): the models switch to the
    processor by themselves, at half the cores, and the progress card says "Running on the
    processor, slower". The batch that hit the error is redone, not counted as failed. The card is
    tried again after 15 minutes (longer after each new failure) and used again as soon as it works.
  - **Model downloads** try a mirror you set (Settings → Downloads and space → Mirror), then
    Hugging Face, then ImageSorter's own copy in the GitHub release `models` (made by the new
    "models mirror" workflow). Every file is still checked with SHA-256. **Add from a folder…** takes
    model files you downloaded yourself, under any names; only exact matches are taken.
  - **A model that does not load** is noted instead of failing every file three times: damaged files
    are offered for download again, and the step uses a smaller model that is already downloaded,
    or is skipped with a note while the files wait.
  - **Without ExifTool**, dates, zones, GPS, cameras and sizes are read the basic way (Pillow for
    photos, FFmpeg for videos) instead of only from file names, and read again with ExifTool once it
    is there.
  - **Failed files** get another round a week later.
  - **Update check:** when GitHub's API is busy or blocked, the newest version comes from the release
    page; a setup is still installed only with a valid release signature.
  - **Globe:** a map service of your own that never answers gives way to OpenTopoMap.

## 0.15.0

- **XMP sidecars:** Settings → XMP sidecars (off at first) writes stars, albums, people and places
  into a small `.xmp` file next to each photo, so Lightroom, digiKam, darktable and other photo
  programs show them too and they stay with the photos without ImageSorter. A favourite gets 5 stars;
  albums, named people and places become keywords (also as a tree: `Albums|Holiday`,
  `People|Mia`, `Places|Italy|Rome`); named faces become face areas; dates ImageSorter worked out
  and positions from a GPS log are added for files without their own. Descriptions and their tags
  can go in too (off at first). The photos themselves are never written to. RAW files get
  `IMG_1234.xmp` (Lightroom, Capture One), everything else `IMG_1234.JPG.xmp` (digiKam, darktable).
  A sidecar another program made is changed with ExifTool, only in ImageSorter's own values: a
  rating or keyword set in Lightroom stays, and a value you remove there is not put back. Photos
  with nothing to say get no sidecar, changes follow within 5 minutes, read-only folders are listed,
  and **Remove…** takes everything ImageSorter wrote out again (deleting the sidecars it made that
  nothing else changed). Sort folders moves sidecars with their photo, as before.
- **This PC** (Settings, Windows): **Keep the PC awake while indexing** (on at first) stops Windows
  from going to sleep while ImageSorter indexes or sorts folders; the screen can still turn off,
  and on battery a laptop sleeps as usual. **Pause for games** (on at first): while a game runs in
  full screen, or the NVIDIA graphics card is busy with something else, smart search, speech,
  sounds and descriptions wait and give the graphics card's memory back; they go on when the game
  is closed. The progress card says "Waiting: a game is running".
- **Wake the PC from the phone:** the Android app can switch the PC on at home over the Wi-Fi
  (Wake-on-LAN): Settings → Wake the PC, and the backup wakes a sleeping PC first when there are new
  photos (at most once an hour; a switch). The PC tells its paired phones its network card's
  address; Settings → This PC shows it, whether Windows lets the card wake the PC, and the steps to
  allow it. Away from home this cannot work: a sleeping PC is not on Tailscale.
- **Long videos** take much less memory in smart search: only the frames it keeps leave FFmpeg
  (at most 240 per video), and only a few videos are decoded ahead.
- **Releases** are made only from commits on the default branch, and every GitHub Action the
  builds use is pinned to a fixed version (commit), so a changed tag cannot slip into a release.

## 0.14.0

- **Sort folders:** Clean up has a new **Sort folders** tab that tidies the real folders on your
  drive, so they make sense without ImageSorter too (Explorer, a NAS, a USB drive). Three ways:
  by year and month with events (trips, days out and parties get their own folder, like
  `2024\2024-08-02 Riva del Garda`), by year and month, or by country, town and year. Screenshots and
  chat pictures can go into folders of their own, files can be renamed to their date and time, and
  **Keep it sorted** sorts new photos as they arrive. Instead of moving, the sorted tree can also be
  **copied** into a new folder or made of **links** (no extra space). Every run starts as a preview
  (counts, the folders before and after, examples) and nothing moves until you start it. Safety:
  files are only renamed on the same drive (never re-saved), nothing is deleted or overwritten (a
  taken name gets "(2)"), every step is written down before it happens (also in
  `sort-history/run-<n>.jsonl` next to the index), each move is checked, copies are compared byte
  for byte, RAW + JPEG, Live Photo videos, .xmp/.aae/.json sidecars and edits with their originals
  stay together, and the index follows each move so stars, albums, people and places stay. The
  phone upload folder, the bin folders, Lightroom/Capture One/Photos library folders, cloud-only
  files and read-only shares are left alone. After a crash or an unplugged drive the next start
  checks the drive and finishes the bookkeeping. **History** keeps every run with every file:
  undo any run (only files still exactly where it left them go back), do it again, find where a
  file went, export a run as CSV. The phone page shows the same history under **Albums → Folders**,
  with undo and do again when the PC allows changes from the phone. Keep it sorted works on a NAS
  too, and only takes new photos whose date has been read (never files sorted before). In all six
  languages.
- **Events:** Albums has a new **Events | My albums** switch, on the PC and the phone page. Events
  are your library sorted by itself into trips (from Travel), days out, celebrations and times at
  home, by year, with filters. Birthdays, Christmas, weddings, New Year's Eve, Halloween and parties
  are recognised from what the photos show (smart search) or from their descriptions; Christmas,
  New Year's Eve and Halloween only near their dates. Names come from People ("Birthday with Lena
  and Tom"). An event opens with its best shots, then its photos by moment (by day on a trip), and
  a burst shows as one photo with its count. **Keep as album** turns an event into a normal album,
  and events can be renamed or hidden. New photos join their event by themselves
- **Best shots:** a new indexing step, "Finding the best shots", scores every photo from 0 to 100:
  how sharp its sharpest parts are and how well it is lit, and with People on, whether faces are in
  focus, look at the camera, have their eyes open and are not cut off. Each event picks its best
  shots from it, and Clean up → Series now suggests the best photo of a burst the same way. Open a
  burst to see every photo's score and what holds it back ("Eyes closed", "Blurred"), and pick
  another one by hand. The viewer's details show a photo's score; **Not a best shot** keeps a photo
  out of the picks. Best shots picked by hand and events renamed or hidden are in the backup.
  "Eyes open" is worked out from the face itself and is surest between the photos of one burst
- **Plain error messages:** when something unexpected goes wrong, the app, the phone page and the
  NAS show "Something went wrong" with a short code instead of the program's internal error. The
  details (with file paths) go only to ImageSorter's log, where the code finds them

## 0.13.0

Stars and albums from the Android app reach the PC, Download and Share on the phone page, drives
unplugged in the middle of a run are handled, and a lighter globe on phones.

- **A drive unplugged during indexing:** when a USB drive is pulled out or a NAS share drops away
  in the middle of a long run, its files are no longer marked as failed, missing or unreadable.
  ImageSorter notices the drive is gone, keeps what it already read, and goes on with the other
  drives; the app says which drive went away. When the drive is connected again, indexing picks it
  up by itself within about half a minute (Pause stops that waiting)
- **Lighter globe on phones:** phones, small tablets and devices with little memory load a terrain
  picture half the size (1 MB instead of 2.7 MB, a quarter of the graphics memory). The globe looks
  the same; close up the online map takes over as before
- **Places with very big libraries:** photos taken within about 10 m of each other now travel as
  one map point with their count (about 100 m when a library still has more than 60,000 points),
  so Places, the globe and the map stay quick. Counts and "Show all" stay exact
- **Android, stars and albums go to the PC:** stars and albums you set in the app's phone-only mode
  now reach the PC with the backup, for every photo the PC has. Only what you change on the phone
  is sent, so stars and albums set on the PC stay. A phone album goes into the PC album with the
  same name (made when there is none). Albums are renamed on the PC only, as on the phone page: a
  rename on the phone stays on the phone. Taking a star or a photo out of an album on the phone takes it out on the
  PC, but a photo deleted from the phone (Free up space) keeps its star and albums on the PC, and
  deleting an album on the phone leaves the PC's album alone. Turning off **Stars and albums from the
  phone** in Settings → Phone on the PC holds them back until it is on again
- **Safer phone page and NAS:** a phone asks **Ask** one question at a time (a second one waits
  for the first instead of slowing the PC down). On a NAS behind a reverse proxy, set
  `IMAGESORTER_TRUSTED_PROXIES` to the proxy's address so wrong passwords are counted per visitor,
  not for everyone coming through the proxy at once (see docs/NAS.md)
- **Download and Share on the phone page:** the photo view has a row of buttons under the photo:
  **Share**, **Download**, **Star** and **Albums**. Download saves the photo or video to the phone's
  Downloads. For HEIC, RAW and TIFF photos you pick the **Original** or a **JPEG copy** that opens in
  every app (the PC makes it, full size and upright). Share opens the phone's own share menu with the
  file; phone browsers allow that only on the secure Tailscale address, so before the PC has its
  Tailscale certificate Share is hidden and Download still works. Videos over 200 MB are downloaded
  rather than shared from the browser. In the Android app both go through the app (Downloads with a
  notification, and Android's share menu)
- **Phone photo view with a keyboard and screen readers:** **Previous** and **Next** buttons on the
  photo, so swiping is no longer the only way. The arrow keys go through the photos, Esc goes back,
  D downloads, and Tab stays inside the photo view while it is open. When it closes, the keyboard is
  back on the photo you opened. The top shows where you are ("3 of 128"), and VoiceOver and TalkBack
  read every button by name, the star as on or off, and videos by their description

## 0.12.0

Travel on the phone, and names you give stay as you wrote them.

- **Travel on the phone page:** a fifth tab at the bottom, between Places and Albums. Your trips
  by year with their photos, a chip for day trips, and **Home: …** to pick your home town (when
  the phone may change things). Tap a trip to see its photos day by day, with the towns of each
  day; a photo opens in the viewer and swipes through the trip. **Places to visit** lists the pins
  from the globe, with your photos from nearby, whether you have been, and **Show on the globe**. In the Android app too, which shows the phone page
- **Names stay as you wrote them:** an album, person, pin, place, trip, folder or drive you named
  "Travel" (or any other word the app also uses) no longer shows as "Reisen" or another
  translation in German, French, Spanish, Italian or Dutch. The app's own labels are still
  translated, on the PC and on the phone

## 0.11.1

Fixes from a review of the whole project: safer updates, a NAS image that no longer runs as root,
and the Android app's Free up space asks the PC first.

- **Signed updates:** every release now has a list of checksums signed with ImageSorter's own
  release key. **Update now** installs a new version only when that signature and the setup's
  checksum are right, so a changed release on GitHub alone cannot slip in a different setup.
  Without a signature it says so and points to the release page
- **Android, Free up space:** before removing phone copies, the app asks the PC whether it still
  has each photo. Photos the PC no longer has are kept, and nothing is removed while the PC cannot
  be reached
- **Android 10:** deleting from Clean up and the photo view works (Android asks for each photo)
- **NAS image:** ImageSorter no longer runs as root in the container. It runs as the owner of the
  photo folder (or `PUID`/`PGID`) and hands the index over to that user once; if that user cannot
  read the photos, it says so in the log and keeps working as before. The image installs the exact
  package versions the tests ran with, and carries the third-party notices
- **Graphics card:** after indexing, the description model and Whisper are unloaded, so the card's
  memory is free for other programs; they load again when needed

- **Dates:** when ExifTool gives no answer at all (blocked by antivirus, crashed), the files are
  tried again later instead of being dated from their names for good
- **Scanning:** two files whose names differ only in a way Windows folds together (such as "ß"
  and "ss") no longer stop the whole folder from being scanned; files are read before the index
  is locked, so stars, uploads and settings no longer wait for a slow drive or NAS
- **Indexing:** a result that arrives after you switched a model no longer marks the item done
  with the old model; **Continue** right after **Pause**, or a start just as a run ends, is no
  longer lost
- **Clean up → copies on a drive** checks that the other copy is really still there before it puts
  one away; a failed move of the index back to its usual folder keeps the pointer to the real index
- **Safety:** requests with a wrong or huge length are refused, idle connections close after 5
  minutes, the session key no longer appears in the log, library files are served so the browser
  never runs them as a page, a file name with a line break can no longer pass options to
  ExifTool, the NAS only takes JSON requests, the Windows update installs only a setup whose
  checksum matches, and model downloads stop if the server sends more than expected
- **Phone uploads:** the same piece sent twice at once (a retry) can no longer be saved twice
- **Translations:** a few texts that stayed English (times left, "said at", "this file", the
  approximate date, "(probably)") are now in every language; the phone's filter chips have bigger
  tap targets, and the globe stops drawing while it is hidden on the phone
- **Android app:** one file the PC refuses, or a photo deleted during a backup, no longer stops the
  backup; sharing without access to a file shows a message instead of closing the app; an
  interrupted update is cleaned up; later updates can install without asking (Android 12+); the QR
  scanner is fetched when the app is installed

## 0.11.0

The Android app works without a PC too, updates itself, and speaks six languages.

- **Android app without a PC:** on first start, choose **On this phone** to sort the photos and
  videos on the phone itself, no PC needed. **Library** shows them by day and month, with Photos,
  Videos and Starred, the kinds (Camera, Screenshots, WhatsApp, Downloads) and search by date, place
  or folder. A photo shows its date, place (tap for the map), size and albums, with Star, Album,
  Share and Delete. **Places** lists where the photos were taken, **Albums** keeps your own albums,
  and **Clean up** finds old screenshots, exact copies and large videos. Stars and albums stay on
  the phone. Nothing is deleted without Android asking, and from Android 11 on it goes to the trash
  for 30 days
- With a PC connected, the switch at the top flips between **This phone** and the **PC**'s whole
  library, a green check marks what the backup already sent to the PC, and **Clean up → Already on
  your PC → Free up space** removes only those phone copies. A photo not on the PC yet has **Send to
  PC**. You can start on the phone and connect a PC later in Settings
- **App updates:** Settings in the app (the gear at the top) shows the version and has **Check for
  updates**; **Update by itself** (on by default) looks twice a day on Wi-Fi and installs a new
  version. Android asks once to allow it, and from Android 12 on later updates go through without
  asking again
- The Android app is now also in French, Spanish, Italian and Dutch

## 0.10.0

A globe of your photos with pins for places you want to go, the calendar in fullscreen, and an
Android app that backs up the phone's photos to the PC.

- **ImageSorter for Android:** an app for Android phones (ImageSorter-android.apk on the release
  page, or scan the QR code in Settings → Phone). It opens your library like the phone page, and its
  **Backup to PC** sends new photos and videos to the PC by themselves, also when the app is closed:
  pick the folders (Camera, Screenshots, WhatsApp…), only on Wi-Fi, only while charging, videos too.
  It reaches the PC through Tailscale, at home and away. Photos the PC already has are skipped
  before anything is sent, files go in full quality with their GPS position, and a dropped
  connection goes on where it stopped. **Share → Send to PC** from any app, into an album if you
  like. Pair it with the same QR code as the phone page. In English and German
- Settings → Phone lists which phones use the app, whether their backup is on, and when the last
  photo arrived. iPhones keep using the phone page
- **Calendar in fullscreen:** the new button at the top right of the calendar (or F while it is
  open) puts the month on the whole screen, with up to 12 pictures on each day: **Pictures per day**
  sets 1, 6 or 12 and is remembered, and a day with more shows +N. Click a day to see all its
  pictures by the hour, with the month's days along the top to jump between them, the day before
  and after, and **Show in library**; a picture opens in the viewer over the calendar. **Year**
  shows all twelve months with a picture on each day. ← → go to the month, day or year before or
  after with pictures, Esc goes back
- **On the phone** too: the same button at the top of the date sheet, with 1, 2 or 6 pictures per
  day, the day by the hour, and **Show in library**
- In German, French, Spanish, Italian and Dutch as well
- **A globe in Places:** Places now opens on a globe you can spin, with terrain, country and city
  names, and a point wherever your photos and videos were taken. Zoom in and the points split up
  until each stands on its exact GPS spot; click one to see what was taken there. **Globe / Map**
  at the top switches back to the flat map. On the phone page too
- **Pin places you want to go:** **Pin a place** sets a pin anywhere on the globe (or on a place
  you searched for), with a name and a note. Each pin shows your own photos from within 50 km, and
  the pins are listed beside the globe and on **Travel**, where **Show on the globe** flies to
  one. Pins are part of the backup file. A paired phone can set pins if it may make changes
- **Streets and terrain close up:** zoomed in to towns and streets, the globe loads a street map
  with shaded terrain from the internet (OpenTopoMap, made from OpenStreetMap). The map service
  sees which area you look at, never your photos. Without internet the globe keeps working with
  the map that comes with ImageSorter, which fades to a clean map close up. Settings → **Globe** →
  **Online map close up** turns it off, and **Map service** takes another map
## 0.9.0

Upload from any phone, four more languages, a Travel page and originals next to their edits.

- **Upload from your phone:** iPhones and Android phones can send photos and videos to the PC from
  the phone page (the upload button at the top). They arrive in full quality, as they are (HEIC,
  HEVC, RAW: nothing converted), in `Phone uploads/<phone>` inside a library folder you choose, and
  are added to the library a few seconds later. Photos the library already has are skipped, a file
  is never overwritten, and a half-sent file is never kept. Turn it on in Settings → Phone →
  **Upload from the phone** (off until then). On a NAS, the chosen share must not be mounted `:ro`
- **Tips on the phone:** iPhone: **Options** → **Current** in the photo picker keeps HEIC instead
  of a JPEG copy. Android: the gallery picker drops where a photo was taken, so **Choose files** →
  `DCIM/Camera` keeps it
- **French, Spanish, Italian and Dutch:** Settings → Appearance → Language now offers Français,
  Español, Italiano and Nederlands besides English and Deutsch, and Automatic picks them from
  Windows or the phone. The phone page follows the same setting
- **The NAS login page speaks your language** too (the one set in ImageSorter, or the browser's)
- Two German gaps filled: "just now" and "never" in the sidebar
- **Travel** (new page under Places): your trips, worked out from where and when photos were
  taken. Days with photos more than 50 km from home make a trip (a day without photos in between
  does not end it, a day back home does), listed by year with the towns and countries, how many
  photos and videos and how far. Click a trip to see its days in the library. Home is the town
  with photos on the most days; **Home: …** sets another. Day trips are hidden until you ask for
  them. Places you pin to visit (with the globe) are listed there too, with your photos from nearby
- **Originals next to their edits:** Settings → Edited photos → **Show originals next to their
  edits** puts the originals in the library as photos of their own, on the PC, the NAS and the
  phone page (off: only the edit, with Edited / Original in the viewer, as before)

## 0.8.0

Edited photos and videos are kept together with their originals.

- **Edits are recognised:** iPhone's `IMG_E1234` next to `IMG_1234`, Google Photos' `-edited`
  (also `-bearbeitet` and other languages) and `~2`, Lightroom's and Photoshop's `-Edit`, and
  exports from the same camera and second that look alike (cropped too) and were saved by an
  editing program. Bursts and RAW + JPEG pairs from the camera are not taken for edits
- **Stacked in the library:** the edit is shown, marked **Edited**, with the original behind it.
  **Edited / Original** in the viewer switches between them. When the edit is gone, the original
  is back. **On your phone** too: the photo shows an **Edited** mark, and its viewer has the same
  **Edited / Original** switch (a star or album there goes to the version you are looking at)
- **Clean up is safe for them:** an original and its edit are never a Series or Look the same.
  The new **Edited** tab lists every pair: **Keep only the edit…** or **Keep only the original…**
  (to the Recycle Bin), or keep both
- **Your work moves along:** a star, albums, and a kind or place set by hand are copied from the
  original to its edit when the pair is first found. A photo edited and saved over itself keeps
  them too (when it is still the same picture). An edit without a kind of its own takes its
  original's
- **Videos:** with smart search on, a trimmed copy is paired with the full video, and the same
  video re-encoded (sent on, made smaller) is listed under **Look the same**

## 0.7.0

Your phone becomes a full companion, places come from your GPS log, and ImageSorter speaks German.

**On your phone**

- **A map** on the Places tab, like on the PC: pinch to zoom, tap a group of photos to see them
- **Stars and albums from the phone:** star a photo, add it to an album or take it out, or start
  a new album. Renaming and deleting albums stays on the PC. Switch it off in Settings → Phone to
  keep phones look-only
- **Install as an app:** with HTTPS turned on for your Tailscale network (once, at
  login.tailscale.com → DNS → HTTPS Certificates), ImageSorter gets a certificate from Tailscale
  and the phone page moves to a secure `https://` address by itself; then it can be added to the
  home screen and opens like an app. Settings → Phone says whether HTTPS is ready

**Places from a GPS log**

- No GPS in your camera? Add a GPS log at the bottom of the Places screen: a GPX file from a
  watch or tracker app, or your Google location history (the Takeout zip, Records.json, Semantic
  Location History, or the Timeline export from an Android phone or an iPhone)
- Photos taken within 15 minutes of a point get its place. Times are compared in UTC where the
  photo knows it, otherwise in the local time of each point's place, worked out offline from the
  town's time zone. The viewer names the log; removing a log takes its places away again
- A photo placed from the log lends its place to the photos around it, like a phone photo does

**Kinds for messenger pictures**

- Pictures received on WhatsApp and the like often carry no sign of what they are, so they had no
  kind. Now they take the kind of a picture that looks the same (the original screenshot or
  camera photo), and, with smart search on, the rest are judged from the picture itself: a camera
  photo, a screenshot, or a meme, drawing or graphic from the internet
- **Change…** next to Kind in the viewer, or **Kind…** for everything selected, sets it by
  hand; *Let ImageSorter decide* undoes that

**Clean up**

- **Old screenshots and downloads:** screenshots, screen recordings and pictures from the internet
  older than a year (favourites left out), to clear away in one go
- **Copies on drives that are not connected** are listed too, such as a backup drive; connect it
  to put its copies away
- **A bin folder on USB sticks and memory cards.** They have no Recycle Bin, so ImageSorter moves
  what you put away there into a folder named `bin` on that drive (with a note explaining it), and
  it disappears from the library. **Bin on drives** in Clean up lists it: **Put back**, or
  **Delete for good**, which really deletes after a warning. Network drives are still left alone

**Ask Claude with a library on a NAS**

- Turn on Ask Claude in the NAS's Settings and make a key there (**Make a key for a PC**). On the PC with Claude Desktop:
  Settings → Ask Claude → *My library is on a NAS*, with the NAS's address and the key. Claude
  then searches the library on the NAS, with the same choices of what it may see. Keys can be
  removed in the NAS's Settings at any time

**Appearance and language**

- **Light theme:** Settings → Appearance → Theme: Light, Dark, or Like Windows (follows Windows,
  and the phone's own setting on the phone page). The viewer stays dark
- **German:** Settings → Appearance → Language: Deutsch, English, or Automatic, which follows
  Windows (and the phone). Every screen, message and help topic, also on the phone page; dates and
  numbers are written the German way

## 0.6.0

Milestone 7: your library on your phone. And asking questions without the internet.

**Phone** (Settings → Phone; off until you turn it on)

- Search and look through your library in your phone's browser, at home and away, through
  Tailscale (free; it connects only your own devices). ImageSorter answers only there, never on
  the internet
- Pair a phone once by scanning a QR code. The phone can search, scroll the timeline, open
  photos, play videos, and browse people and places; nothing can be changed from it. Settings
  lists the paired phones and removes one
- **New phone photos without cables:** a folder Syncthing fills from the phone's camera is
  checked every 2 minutes, and new photos appear by themselves. Settings → Phone explains how to
  set up Tailscale and Syncthing

**On a NAS** (new: [docs/NAS.md](docs/NAS.md))

- ImageSorter can run on a NAS in Docker (`docker-compose.yml`), with the index, previews and AI
  on the NAS, and be used from any browser at home; the phone page is `/m` of the same address
- Protected by a password, chosen in the browser the first time with a set-up code from the
  container's log (or set in `docker-compose.yml`). Each browser stays logged in; Settings → This
  NAS lists them, logs one out and changes the password
- Folders are added by clicking through the photo folders mounted into the container (read-only);
  nothing else can be added. Files are downloaded instead of opened
- For NAS models with Intel or AMD processors and 64-bit ARM ones
- [docs/NAS.md](docs/NAS.md) compares running ImageSorter on the NAS with running it on a Windows
  PC that reads the photos from the NAS, and has steps for TrueNAS and for network shares
  (mapped drives or `\\nas\share` paths)

**Ask on this PC**

- An **Ask** button in the search box, once the description model is downloaded: type a question
  like "When was Mia at the beach?" and get a short answer with the photos and videos it is based
  on. Answered by the model on your PC, so nothing leaves it; slower and less sharp than Claude.
  Works on the phone too

**Keeping and tidying your library**

- **Favourites and albums.** A star and **Add to album…** in the viewer; **Select** above the
  library picks many photos at once (Shift-click for everything in between). **Albums** on the
  left lists them, and the phone has an Albums tab. Albums remember photos by their content, so
  moving or renaming files does not break them; deleting an album never deletes photos
- **Copy out** everything shown (after a search, filters, a day, a person, a place or an album),
  or only what you selected, to a folder: sorted by date, by place or all in one. Copying again
  adds only what is new. On a NAS it downloads as a zip
- **Clean up** finds series (bursts and the same shot taken several times), photos that look the
  same (a smaller copy from a messenger, saved again) and the very same file in several places,
  and marks the best one: the sharpest and best lit, or the biggest. **Others to the Recycle
  Bin…** moves the rest to the Windows Recycle Bin; or favourite the best, or put the others in
  an album
- **Recycle Bin…** in Clean up, in the viewer and for everything selected. ImageSorter never
  deletes for good: files go to the Windows Recycle Bin and can be restored there. Files on USB
  sticks, memory cards and network drives (which have no Recycle Bin) are left alone, and the last
  copy of a photo in Copies cannot be moved
- **What kind of picture it is**: camera photo or video, screenshot, screen recording, or a
  picture downloaded from the internet, next to where it came from (a screenshot sent on WhatsApp
  is "WhatsApp" and "Screenshot"). Decided from names and folders in several languages, iPhone's
  own note, Windows' note on downloaded files (with the website), camera data, and the shape of a
  screen. Filter **Only camera photos**, Screenshots, Screen recordings or Downloaded; the viewer
  says why. Downloaded pictures get no place and lend none, and screenshots lend none to the
  photos around them, so the map and the places stay right
- **Settings → Downloads and space**: what comes with ImageSorter, what each AI feature downloads
  (size and about how long), the speed and time left while it downloads, and how much room the
  index takes
- **Install Tailscale / Install Syncthing** from Settings, with winget (the installer built into
  Windows), and QR codes to the phone apps
- **Help** inside the app: every screen explained, with a box to find a topic

**Running and updating**

- **Update now** (Settings → About, installed app): downloads the new setup, checks it, installs
  it and opens ImageSorter again. **Check once a week** shows a note when there is a new version
  (off at first)
- **Start with Windows** (Settings → Starting and running; off at first): ImageSorter starts in
  the tray when you sign in, finds new files and serves the phone page without a window. Closing
  the window keeps it in the tray
- **Look for new files every hour** while ImageSorter runs (a switch, on at first)
- **Backup of your work** (Settings): one small file with people's names and faces you sorted,
  places you set, favourites, albums and settings; **Restore** adds it to any library, also on a
  new PC or the NAS. A copy is saved next to the index every week (the newest five are kept)
- **Move…** the index to another folder or drive (Settings → Your library index): copied, checked,
  started again from there, then the old copy is deleted
- The calendar's first tab is called **Month**

**Smaller improvements**

- Descriptions and tags in German: Settings → What happens in videos → Language
- Descriptions use what is said in a video (once speech is written down), where it fits what is
  seen; videos described before are described again
- Pictures sent to Claude blur the faces of everyone you did not name (on at first; needs People)
- **Keep video frames on this PC** (Settings → Ask Claude; off at first): a frame every 15
  seconds of each video is kept next to the index, so Claude, and the viewer, can still see a
  video while its USB drive is unplugged. About 0.2 MB per minute of video; one button deletes
  them again
- ImageSorter is now free software under the GNU General Public License, version 3 (GPL-3.0)
- **Dates from the photos around it:** a file without a date of its own (an editor or messenger
  removed it) gets one from the files the camera numbered just before and after it, in the same
  folder and from the same camera, when those are at most 3 days apart. The viewer shows "About …"
  and which two files it came from. The guess goes again if those files change or go away
- **Places for photos without GPS, worked out more widely.** Besides the phone photo taken
  within two hours: the photos with a place before and after it, when they agree (the same town
  within 3 days; the same island, region or country within 7 days, shown as "Somewhere in Spain");
  the folder's name (`2019 Mallorca`, `Urlaub Toskana`, `Spanien/Valencia`, in several languages,
  with islands and holiday areas, checked against the GPS of those hours); and the other photos in
  its folder. The viewer says what each place came from
- **Set place…** in the viewer: set a town, island, region or country by hand, for one photo, its
  folder's day or the whole folder. It wins over everything, also GPS, and helps place the photos
  around it; **No place** takes a wrong one away
- **Camera clocks:** with smart search on, a camera clock that was off (home time on a trip,
  summer time) is found from photos of the same moment taken with the phone, and the camera's
  photos and videos of that trip are moved to the right time
- Videos that store only UTC are matched in UTC and, once placed, show the local time of the place
- **A calendar for dates** instead of the year list: a month with a picture on each day, the
  whole year at a glance (busy days brighter, drag for a range) and all years; quick picks for
  *This day in other years*, *Last 30 days* and *No date*. A picked day shows its weekday, the
  days before and after with pictures, and the same day in other years. On the phone too
- **Date rail:** the years along the right edge of the library; hover to see the month, click to
  jump there
- **No date:** files with only a file date (often the day they were copied) come last in the
  library under "No date", and are left out of years, date ranges and the dates in answers, so
  they no longer show up as taken on the day you copied them
- Words that match exactly (in the file, its text or what is said) now hide pictures that only
  look a little alike
- Settings has links at the top to each section
- On the phone, the search box finds a name on the People and Places tabs; the library search is
  kept for when you go back
- The viewer shows faces without a name as one line ("3 people without a name") that opens to
  bigger pictures of them, instead of a row of identical "Who is this?" chips
- "Understanding pictures" is now called "Making pictures searchable"

## 0.5.0

Milestone 6: ask Claude about your photos and videos.

**Ask Claude** (Settings → Ask Claude; off until you turn it on)

- Claude Desktop can search your library and answer questions like "find the video where Mia
  blows out the candles" or "which towns did we visit in summer 2023?", with dates, places, people,
  what happens and what is said, and the file to open
- **Add to Claude Desktop** sets it up in one click (the old settings are backed up). It works
  while ImageSorter is closed. Other apps that support MCP can use it too
- You choose what Claude may see: text only at first; **Pictures** lets it look at a small copy of
  a photo or video moment, **Folders** shows full paths instead of file names. People you hid are
  never shared, and Claude can only read
- **Shared with Claude** lists every request and what it sent
- What Claude gets goes to Anthropic with your chat. Without Ask Claude, nothing leaves your PC,
  as before

## 0.4.0

Milestone 4: what happens in your videos.

**Descriptions and tags** (turn on once in the banner or in Settings → What happens in videos)

- Every video gets a short description of what happens, part by part where the picture changes,
  plus one sentence for the whole video. The viewer shows them under *What happens*; click a part
  to play the video from there
- Videos (and, if you like, photos) get tags such as "beach", "birthday" or "bowling". Click a tag
  in the viewer, or pick one of your most used tags above the library, to see everything with it
- Search finds the words of the descriptions too: `kids opening presents`, `boat trip`. The result
  opens at the part that matches and shows its description
- A local vision-language model does this on your PC; nothing is uploaded. It is a one-time
  download: Qwen3-VL 2B (1.5 GB) when there is a graphics card, otherwise Qwen3.5 2B (1.8 GB),
  which gave shorter, more exact answers on the processor. Either can be chosen in Settings
- Photos are described only if you turn on "Describe photos too" (on at first when there is a
  graphics card)

## 0.3.0 (first release)

The first version with an installer. It contains milestones 1, 2, 3 and 5.

**Your library**

- Add folders on internal and USB drives; ImageSorter indexes them in the background and shows a
  timeline you can filter by photo or video, year and source (camera, WhatsApp, Telegram, Signal,
  screenshots and more)
- USB drives are recognised by the drive itself, not its letter, and stay in the index while
  unplugged; moved, renamed and copied files are not indexed twice
- Dates, places and cameras come from the files (ExifTool), or from file names for photos from
  messaging apps

**Search by describing**

- Type what you are looking for ("dog in the snow", "ein Zug am Bahnhof", "receipt") in English,
  German and many other languages, and get the best matches first. Videos open at the matching
  second
- "Find similar" for any photo or video moment
- Text in pictures (screenshots, receipts, signs) is searchable

**People and places**

- Faces are grouped into people on this PC; name them and search by name
- Every photo with GPS gets its town and country without the internet; a world map shows where
  your photos were taken

**Speech and sounds**

- What is said in videos is written down with the second it was said, in about 100 languages;
  search a phrase and the video opens there, with the whole transcript beside it
- What can be heard ("dog barking", "applause", "waves") is searchable too

**Privacy**

- Everything runs on your PC. The AI models are downloaded once from Hugging Face when you turn a
  feature on; nothing is uploaded. ImageSorter only contacts GitHub when you click
  "Check for updates" in Settings
