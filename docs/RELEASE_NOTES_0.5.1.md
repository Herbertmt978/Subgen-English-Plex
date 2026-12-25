# Subgen English for Plex 0.5.1

Version 0.5.1 corrects how Subgen reads its own memory use. On v0.5.0 it could
stop for hours after a pause, although the memory was free. No settings need
changing.

## What was wrong

**Subgen didn't resume after a pause.** When memory runs short, Subgen releases
its model and waits for room to load it again. Linux keeps files it has read in
spare memory and gives that space back when a program needs it. v0.5.0 counted
this disk cache as memory in use. An idle container could look nearly full, so
subtitles stopped until something cleared the cache or Subgen was restarted.

**Subgen paused because of its own loading.** While long audio loaded, NumPy
asked Linux for large 2 MiB memory pages. Linux paused Subgen while it made room
for them, and Subgen read those pauses as a sign that the machine was short of
memory.

## What changed

- Disk cache that Linux can take back no longer counts as memory in use. This
  applies when Subgen loads a model, resumes after a pause, reports its headroom
  and measures a model.
- NumPy's request for large pages is off by default. Set
  `NUMPY_MADVISE_HUGEPAGE=1` to turn it back on; see the
  [configuration guide](CONFIGURATION.md).
- Memory limits, reserves and safety margins are the same as before. Subgen
  still pauses when memory is really short.

Update if you run Subgen in a container with a memory limit, and especially if
it sometimes goes quiet until you restart it. The Windows native package hasn't
changed, so v0.5.1 has no new one; keep using the package from
[v0.5.0](https://github.com/Herbertmt978/Subgen-English-Plex/releases/tag/v0.5.0).

## Known limits

The Vulkan image can't be built from source at present, for this release or
v0.5.0, because LunarG has withdrawn the Vulkan SDK version the Dockerfile
downloads. Use the published `v0.5.1-vulkan` image. It carries the same native
Vulkan programs as v0.5.0, whose source hasn't changed, with the corrected
Subgen.

One case can still cause an extra pause. If the container is completely full of
disk cache, clearing it while the model loads can briefly raise the pressure
reading. Subgen then tries again by itself.

## Back up before upgrading

Back up `.env` and your active Compose and overlay files, and note the image tag
or digest you are running now.

## Upgrading

1. Pull `ghcr.io/herbertmt978/subgen-english-plex:v0.5.1`, or `v0.5.1-vulkan`
   for the Linux Intel/AMD image.
2. Recreate the container with the same Compose files you use today.
3. Check that `/status` answers.

If you use an exact ModelEnvelope, measure it again on v0.5.1, because each one
belongs to the image it was made on. The [migration guide](MIGRATION.md) has the
full steps, including those for v0.4.1.

## Rollback

Restore the v0.5.0 image and Compose files. Subtitles, failure markers and the
model cache work with both versions.

## Before publication

The final files passed 3,446 tests on Linux and 3,333 on Windows, the ten Compose
checks and the packaged timing checks.

Both versions were then given the same job in Docker Desktop on Windows, with an
RTX 3090, the `medium` model, a 10 GiB container limit and about 9 GB of disk
cache already in the container:

| | v0.5.0 | v0.5.1 |
| --- | --- | --- |
| Memory Subgen saw as available | 0.0 GiB | 8.1 GiB of working headroom |
| 13-minute Swedish clip, translated to English | Still waiting when stopped after about a minute | Finished in 1 minute 15 seconds, two sections joined, 183 cues |

With v0.5.1, another program then took 7.6 GB inside the same container during a
job. Subgen released the model at once, and started again seven seconds after the
memory came back, with a shorter section, and finished the job. Nothing was
killed for lack of memory.

The Vulkan image passed the file, library and timing checks. It wasn't run on an
Intel or AMD GPU for this release.

The wider hardware results and limits are in the
[v0.5.0 release notes](RELEASE_NOTES_0.5.0.md) and were not repeated for this
release.
