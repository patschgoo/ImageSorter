"""Indexing stages, in the order they run.

metadata (dates, places) and thumbs (previews) make the library browsable;
visual (smart search vectors) and text (words in pictures) make it searchable.
faces (people) groups faces into people.
speech (what is said) and sounds (what can be heard) make videos searchable by ear.
understand (what happens) describes videos and photos and gives them tags.
origin tells camera photos from screenshots, screen recordings and downloads.
hashes fingerprints photo previews for finding duplicates and series (dupes.py).
quality scores how good each photo is, for best shots (quality.py).
frames (optional) keeps frames of videos for Claude while their drive is unplugged.
"""

from imagesorter import dupes, quality
from imagesorter.stages import faces, frames, metadata, ocr, origin, sounds, speech, thumbs, understand, visual

ALL_STAGES = [metadata.STAGE, origin.STAGE, thumbs.STAGE, dupes.STAGE, quality.STAGE, visual.STAGE, ocr.STAGE, faces.STAGE, speech.STAGE, sounds.STAGE,
              understand.STAGE, frames.STAGE]
