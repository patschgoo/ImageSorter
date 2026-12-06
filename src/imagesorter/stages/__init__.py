"""Indexing stages, in the order they run.

Milestone 1 has the metadata stage. Frame sampling, tags, embeddings,
transcripts, faces and captions follow (see docs/RESEARCH.md, section 10).
"""

from imagesorter.stages import metadata

ALL_STAGES = [metadata.STAGE]
