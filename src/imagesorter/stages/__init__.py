"""Indexing stages, in the order they run.

metadata (dates, places) and thumbs (previews) make the library browsable;
visual (smart search vectors) and text (words in pictures) make it searchable.
faces (people) groups faces into people.
speech (what is said) and sounds (what can be heard) make videos searchable by ear.
Tags and captions follow (docs/RESEARCH.md, section 10).
"""

from imagesorter.stages import faces, metadata, ocr, sounds, speech, thumbs, visual

ALL_STAGES = [metadata.STAGE, thumbs.STAGE, visual.STAGE, ocr.STAGE, faces.STAGE, speech.STAGE, sounds.STAGE]
