# Chimera motion explainer

The rendered video is `output/chimera-explained.mp4`. It describes the current
Blender-oriented experimental comparison workflow, using illustrative frame
diagrams and one measured synthetic rig example. The video is not a claim of
production readiness or a description of a persistent archive.

`index.tsx` is the Remotion composition; `narration.json` contains the script;
`timing.json` lists scene lengths at 24 fps. Narration and instrumental music
were generated with ElevenLabs using the user's supplied API key. Audio files,
the renderer's local `node_modules` link and rendered video are Git-ignored.
The API key is read at runtime from the user-provided environment file; it is
not copied into this directory or logged. `generate_audio.py` is specific to
that local path and reuses existing audio files to avoid repeat generation.

The statistics shown are from [the controlled Blender benchmarks](../blender-complex-benchmarks.md).
They measure incremental payload savings for the second file with its base
available, not overall archive savings including metadata and other overheads.
