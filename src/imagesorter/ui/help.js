"use strict";
// Help: how ImageSorter works, screen by screen, with a box to find a topic.
// Plain text only; the longer guides are in docs/ on GitHub.

const HELP = [
  ["start", "Getting started", [
    "Click Add folder (in Folders or on the left) and choose the folders with your photos and videos: Pictures, a phone backup, a USB drive, a NAS share. Folders inside are included.",
    "ImageSorter reads them in the background: dates, places and cameras first, then previews. You can use the library while it works; the card at the bottom left shows what it is doing, and Pause stops it until you continue.",
    "Your files are never moved, changed or uploaded. ImageSorter keeps its index and previews in its own folder (Settings → Your library index).",
    "Smart search, People, speech and descriptions are switched on in Settings. Each downloads its AI model once; after that everything runs on this PC.",
  ]],
  ["library", "Library and dates", [
    "The library shows everything, newest first, by month. Filter by Photos or Videos, by where it came from (camera, WhatsApp, Telegram…), by kind and by tag.",
    "Kind: ImageSorter tells camera photos and videos from screenshots, screen recordings and pictures downloaded from the internet, also when someone sent them on WhatsApp. Only camera photos hides the rest. The viewer’s Kind line says how it was decided.",
    "Messenger pictures often carry no sign of what they are. They get the kind of a picture that looks the same (the original screenshot or camera photo), or, with smart search on, one judged from the picture itself. Change… next to Kind sets it by hand.",
    "The date button opens the calendar. Month: the whole month, each day with a picture; click a day, or two days for a range. Year: every day of a year at a glance, brighter where there are more; drag across days for a range. All years: every year and month. Quick picks: This day in other years, Last 30 days, No date.",
    "The fullscreen button at the top right of the calendar (or F) shows the month over the whole screen, with 1, 6 or 12 pictures on each day (Pictures per day). Click a day for all its pictures by the hour, with the month's days along the top; click a picture to open it. Year shows every day of the year with a picture. On the phone, the same button is at the top of the date sheet, with 1, 2 or 6 pictures per day.",
    "The years along the right edge (the date rail) jump through the library; hover to see the month.",
    "No date: files that only have the file’s own date (often the day they were copied) come last, under No date, so they do not show up as taken on the day you copied them.",
    "“About …” before a date means it was worked out from the files the camera numbered just before and after it.",
  ]],
  ["search", "Search", [
    "Type in the search box. Without smart search it finds file and folder names, cameras, apps, dates and text in pictures.",
    "With smart search (Settings → Smart search) describe what you are looking for: “dog in the snow”, “birthday cake”, “Rechnung”. It works in many languages. Videos open at the matching second.",
    "Names and places work too, also together: “Anna”, “Lisbon”, “Anna beach”, “dog Munich”.",
    "With speech on, a phrase that was said finds the video and opens it where it is said. With descriptions on, “kids opening presents” finds the part of the video where that happens.",
    "Find similar in the viewer shows photos and video moments that look like this one.",
    "Ask (in the search box, once the description model is downloaded): type a question like “When was Mia at the beach?” and get a short answer with the photos it is based on, worked out on this PC.",
  ]],
  ["viewer", "The viewer", [
    "Click a photo or video to open it; arrow keys go to the previous and next, Esc closes.",
    "On the right: when and where it was taken and how that is known, the camera, who is in it, what happens and what is said in a video, and text in the picture.",
    "Add to Favourites (the star) and Add to album… keep photos together. Open opens the file in the program Windows uses for it; Show in Explorer shows it in its folder.",
    "Recycle Bin… moves the file to the Windows Recycle Bin, where you can restore it. USB sticks and memory cards have no Recycle Bin: there the file goes into a folder named “bin” on the drive, and Clean up → Bin on drives puts it back or, after a warning, deletes it for good. Files on network drives are left alone.",
    "Set place… sets a town, island, region or country by hand, for this photo, its day in that folder or the whole folder. It wins over everything else and helps place the photos around it.",
  ]],
  ["select", "Choosing several, albums and favourites", [
    "In the library click Select, then click photos and videos (Shift-click picks a whole row in between). The bar at the bottom gives them a star, adds them to an album, copies them to a folder or moves them to the Recycle Bin. Esc or Done ends choosing.",
    "Albums (on the left) lists Favourites and your albums. An album only remembers which photos belong to it, by their content, so it stays right when files are moved or renamed. Deleting an album never deletes photos.",
  ]],
  ["copy", "Copying out", [
    "Copy all (above the library) copies everything shown now, after your search and filters: a day, a person, a place, an album. With Select you copy only what you picked.",
    "Choose how to sort the copies: By date (2024 / 2024-08-14 / …), By place (Spain / Palma / …) or All in one folder, then the folder to copy into. The originals are copied as they are.",
    "Copying the same again only adds what is new. Files on a drive that is not connected are left out and counted. On a NAS you get a zip file instead.",
  ]],
  ["people", "People", [
    "Turn on People in Settings. Faces are found and grouped into people on this PC. Click someone to give them a name; the name is then searchable.",
    "If one person is in two groups, open one and choose “Same person as…”. In the viewer, a wrong face can be removed (“Not …”), and a face can be put with someone; these corrections are kept when new photos arrive.",
    "Hide a person to keep them out of People (and out of what Claude may see).",
  ]],
  ["places", "Places", [
    "Every photo with GPS gets its town and country without the internet. Photos without GPS get a place from the phone photos taken around them, from the photos before and after, from the folder’s name (“2019 Mallorca”) or from the photos in the same folder. The viewer says where a place came from.",
    "The Places screen shows a world map and a list of countries, towns and islands; click one to see its photos.",
    "The Places screen opens on a globe: drag to turn it, zoom in to the exact spots, and click a point to see what was taken there. Pin a place sets a pin where you want to go, with a note and your photos from nearby; pins are listed on Travel too. Zoomed in to towns and streets, the globe loads a street map with terrain from the internet (Settings → Globe turns that off). Globe / Map switches to the flat map.",
    "Travel lists your trips: the days with photos more than 50 km from home, by year, with the towns and countries, how many photos and how far. Home is the town with photos on the most days; Home: … at the top changes it. Click a trip to see its days in the library.",
    "No GPS in your camera? Add a GPS log at the bottom of the Places screen: a GPX file, or your Google location history (Takeout or the Timeline export from the phone). Photos taken within 15 minutes of a point get its place; the times are compared in the local time of the place.",
  ]],
  ["cleanup", "Clean up", [
    "Clean up finds Series (bursts and the same shot taken several times), photos that Look the same (a smaller copy from WhatsApp, saved again) and Copies (the same file in more than one place). The best one is marked.",
    "Nothing is deleted for good. Others to the Recycle Bin… moves all but the marked photo to the Windows Recycle Bin; in Copies, Recycle Bin… next to a place moves that copy (the last copy cannot be moved). Restore from the Recycle Bin on the desktop if you change your mind.",
    "Or keep them: Favourite the best, put the others in an album to look at later, or click a photo to see it large.",
    "Old screenshots and downloads: screenshots, screen recordings and pictures from the internet older than a year, favourites left out, to clear away in one go. Copies also lists drives that are not connected now, such as a backup drive; connect it to put its copies away.",
    "Bin on drives: what you put away on USB sticks and memory cards. Put back returns it to where it was; Delete for good really deletes it, after a warning.",
    "Edited: a photo or video you edited and saved as a new file is kept with its original (iPhone’s IMG_E…, Google Photos’ -edited, Lightroom’s -Edit, or the same camera and second). The library shows the edit; Edited / Original in the viewer switches. Clean up never offers one of them as a duplicate of the other, and its Edited tab can keep only the edit or only the original. Stars, albums and a kind or place you set move to the edit.",
  ]],
  ["audio", "Speech, sounds and descriptions", [
    "Settings → What is said: every video’s speech is written down with the second it was said, in about 100 languages. The viewer shows the transcript; click a line to jump there.",
    "What is heard: sounds like “dog barking” or “applause” become searchable.",
    "Settings → What happens in videos: a local model writes a sentence or two for each part of a video and gives tags such as beach or birthday; photos can be described too, in English or German.",
  ]],
  ["claude", "Ask Claude", [
    "Settings → Ask Claude lets Claude Desktop search your library and answer questions about it. It is off until you turn it on, and you choose what Claude may see: text at first, pictures and folders only if you allow them. People you hid are never shared, and Claude can only read.",
    "What Claude gets goes to Anthropic with your chat. Shared with Claude lists every request.",
    "Library on a NAS: turn on Ask Claude in the NAS’s Settings and make a key there. On the PC with Claude Desktop, open Settings → Ask Claude → My library is on a NAS, and enter the NAS’s address and the key.",
  ]],
  ["phone", "On your phone", [
    "Settings → Phone: search and look through your library in your phone’s browser, at home and away, through Tailscale (free; it connects only your own devices). Pair the phone once by scanning the QR code. The phone has a map of your places, can star photos and add them to albums (switch that off in Settings → Phone), and changes nothing else.",
    "Install as an app: with HTTPS turned on for your Tailscale network (once, at login.tailscale.com → DNS), the phone page moves to a secure https address and can be added to the home screen as an app.",
    "New phone photos without cables: let Syncthing copy the phone’s camera folder to a folder on this PC and add that folder to ImageSorter. It is checked every 2 minutes. On Android use Syncthing-Fork from F-Droid (the original app was discontinued); there is no official Syncthing app for iPhone.",
    "Install (Settings → Downloads and space, or Phone) installs Tailscale or Syncthing for you with winget, Windows’ own installer; For the phone… shows QR codes to the phone apps.",
  ]],
  ["downloads", "Downloads and space", [
    "Settings → Downloads and space lists what each AI feature downloads, how big it is and about how long it takes, and how much room the index takes on the disk.",
    "While a model downloads you see its speed and the time left. Times are estimated from your last download (50 Mbit/s before the first). After a download ImageSorter goes through the library once; that takes much longer than the download.",
    "Included and not downloaded: ExifTool, FFmpeg, the towns and world map, and Windows’ text recognition. Tailscale, Syncthing and Claude Desktop are separate programs.",
  ]],
  ["nas", "On a NAS", [
    "ImageSorter can also run on a NAS in Docker and be used from any browser at home; the phone page is /m of the same address. See docs/NAS.md on GitHub for the steps (Synology, QNAP, TrueNAS, Unraid).",
    "Or keep ImageSorter on a Windows PC and add the NAS share as a folder (\\\\nas\\photos or a mapped drive). The index stays on the PC; the photos stay on the NAS.",
    "On a NAS, text in pictures is not read (that uses Windows), files are downloaded instead of opened, and updates come with a new container image.",
  ]],
  ["running", "Starting, updates and backups", [
    "Start with Windows (Settings → Starting and running; off at first): ImageSorter starts in the tray when you sign in, so new files are found and the phone page works without opening it. Closing the window keeps it in the tray; Quit in the tray icon’s menu closes it.",
    "Look for new files every hour (on at first): while ImageSorter runs, folders are checked once an hour, and at every start.",
    "Updates: Settings → About → Check for updates. With the installed app, Update now downloads the new setup, checks it, installs it and opens ImageSorter again. Check once a week (off at first) shows a note when there is a new version; nothing is installed without your click.",
    "Backup of your work (Settings): one small file with people’s names, places you set, favourites, albums and settings. Keep it on another drive. A copy is also saved next to the index every week. Restore adds it to a library, also on a new PC.",
    "Move the index (Settings → Your library index → Move…) to a bigger or faster drive. ImageSorter copies it, starts again from there and then deletes the old copy. Use a drive that is always connected.",
  ]],
  ["appearance", "Appearance and language", [
    "Settings → Appearance: Light or Dark, or Like Windows. The phone page follows the same choice.",
    "Language: English, Deutsch, Français, Español, Italiano or Nederlands, or Automatic, which follows Windows (and the phone’s language on the phone page). Descriptions of videos have their own language setting.",
  ]],
  ["privacy", "Privacy", [
    "Everything runs on this PC. Nothing is uploaded. ImageSorter goes on the internet only to download an AI model when you turn a feature on (from Hugging Face), to check for updates when you click or with the weekly check (GitHub), and when you use Ask Claude.",
    "The phone page answers only on your Tailscale address, never on the home network or the internet.",
  ]],
  ["trouble", "When something is not right", [
    "A photo has the wrong kind or no place: downloads get no place and lend none, screenshots lend none. A downloaded photo from your own camera stays a camera photo. Set place… always wins.",
    "Dates or places are missing: ExifTool is needed (Settings → Helper programs). The banner offers to install it.",
    "A USB drive is unplugged: its photos stay in the library with previews and open again when it is back, even under another drive letter.",
    "Something looks stuck: Pause and Continue in the card at the bottom left. Notes from the last check (files that could not be read) are listed in the banner above the library.",
    "“ImageSorter’s index is in … which cannot be reached”: the index was moved to a drive that is not connected. Connect it and start again.",
    "Logs are in the logs folder of the index (Settings → Your library index). Problems and ideas: github.com/patschgoo/ImageSorter/issues.",
  ]],
];

let helpFilter = "";

function renderHelp() {
  const view = $("#view-help");
  view.innerHTML = "";
  const box = h("input", { type: "search", class: "help-search", placeholder: "Find a topic: album, phone, update…", "aria-label": "Find a help topic", value: helpFilter });
  const list = h("div", { class: "help-list" });
  const toc = h("nav", { class: "chips help-toc", "aria-label": "Topics" });
  const draw = () => {
    const words = helpFilter.toLowerCase().split(/\s+/).filter(Boolean);
    list.innerHTML = "";
    toc.innerHTML = "";
    let shown = 0;
    for (const [id, title, paras] of HELP) {
      const text = (title + " " + paras.join(" ")).toLowerCase();
      if (words.some((w) => !text.includes(w))) continue;
      shown++;
      const match = (p) => !words.length || words.every((w) => p.toLowerCase().includes(w)) ? "" : "dim";
      list.append(h("section", { class: "card help", id: `help-${id}` }, h("h2", {}, title), paras.map((p) => h("p", { class: match(p) }, p))));
      toc.append(h("button", { type: "button", class: "chip", onclick: () => $(`#help-${id}`).scrollIntoView({ behavior: "smooth", block: "start" }) }, title));
    }
    if (!shown) list.append(h("div", { class: "empty" }, h("h2", {}, "No topic found"), h("p", {}, "Try another word, or ask on github.com/patschgoo/ImageSorter/issues.")));
  };
  box.addEventListener("input", () => { helpFilter = box.value.trim(); draw(); });
  view.append(h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Help"),
    h("p", {}, `How ImageSorter works, screen by screen. Version ${S.state?.version || ""}.`))), box, toc, list);
  draw();
}
