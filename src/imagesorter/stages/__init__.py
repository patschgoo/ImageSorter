"""Indexing stages, in the order they run.

Milestone 1: metadata and previews. Frame sampling, tags, embeddings,
transcripts, faces and captions follow (see docs/RESEARCH.md, section 10).
"""

from imagesorter.stages import metadata, thumbs

ALL_STAGES = [metadata.STAGE, thumbs.STAGE]
