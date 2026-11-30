"""Compatibility imports for raw chunking and DCC-aware analysis."""
from dcc_chunker.chunk_core import (
    Chunk, ChunkingConfig, chunk_file, iter_chunks, iter_chunks_in_range,
    _GEAR_TABLE, _find_cut, _mask_for_avg, _normalize_masks,
)
from dcc_chunker.dcc_analysis import chunk_dcc_file
from dcc_chunker.dcc_boundaries import chunk_dcc_original_file
