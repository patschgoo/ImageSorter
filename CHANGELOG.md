# Changes

Each version's section becomes the notes of its release on GitHub
(https://github.com/patschgoo/ImageSorter/releases); `packaging/release_notes.py` adds
how to install.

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
