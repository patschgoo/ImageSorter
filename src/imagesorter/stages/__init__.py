"""Indexing stages, in the order they run.

metadata (dates, places) and thumbs (previews) make the library browsable;
visual (smart search vectors) and text (words in pictures) make it searchable.
Tags, transcripts, faces and captions follow (docs/RESEARCH.md, section 10).
"""

from imagesorter.stages import metadata, ocr, thumbs, visual

ALL_STAGES = [metadata.STAGE, thumbs.STAGE, visual.STAGE, ocr.STAGE]
