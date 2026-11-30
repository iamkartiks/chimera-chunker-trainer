# Maya fixed-block baseline across 19 shot versions

The [Linux comparison report](mayap-report.json) covers 19 distinct scene hashes, 586,696,185 bytes of Maya ASCII, and 18 consecutive version pairs. Version labels below assume the supplied v001–v019 argument order. These scenes were converted from production Maya Binary publishes. An artist edit log and the original scene bytes were unavailable for this analysis.

## Reuse from the immediately preceding version

For each block size, the numerator sums target bytes whose entire fixed block occurred in the previous file. The denominator sums the 18 target file sizes, counting 560,798,849 bytes. Blocks can match anywhere among the base's fixed blocks, but both files are split starting at byte zero.

| Fixed block size | Reused target bytes | Byte-weighted reuse | Pairs with any reuse |
| --- | ---: | ---: | ---: |
| 16 KiB | 95,174,656 | 16.97% | 5 of 18 |
| 64 KiB | 94,699,520 | 16.89% | 5 of 18 |
| 1 MiB | 79,691,776 | 14.21% | 5 of 18 |

At 16 KiB, the five positive pairs were v007→v008 (56.19%), v008→v009 (78.56%), v011→v012 (73.61%), v012→v013 (63.76%) and v016→v017 (31.07%). The other 13 pairs had zero reuse at every tested size. These percentages exclude manifests, the cost of the first version, filesystem allocation and any reuse from versions older than the immediate predecessor.

## Which revisions to investigate

* **v012→v013→v014** makes a compact diagnostic. The first transition shrank by 147 bytes and reused 63.76% at 16 KiB. The second shrank by 376 bytes and reused 0%. All three files had the same counts of detected node, animation-curve, keyframe-attribute and reference lines. Net size change and line counts cannot establish where content changed or what the artist edited.
* **v008→v009** provides the strongest fixed-block comparison. The file grew by 88 bytes, and 78.56% of the target matched at 16 KiB.
* **v003→v004** covers a larger structural change. The file grew by 2,063,277 bytes, and detected animation-curve lines rose from 9,960 to 12,177.

An insertion near the start of a scene can shift otherwise identical bytes across fixed boundaries. Reordering nodes or rewriting their contents could also reduce reuse. The report contains sizes, counts and exact-block matches, so determining the mechanism requires another measurement on the Linux machine.

## Integrity and next measurement

All 54 simulated target reconstruction checks matched SHA-256. During these checks, the utility reads reused blocks from the base and new blocks from the target. Persistent CAS restore, native Maya reopening, and zstd patch size were outside this run.

Start with the three v012–v014 scenes on Linux. From a current checkout with project dependencies installed, run the following in Bash. Each invocation starts with an empty store and independently verifies the rebuilt versions. The glob assumes the single published scene lies directly under each numbered folder as in the supplied paths.

```bash
root=/home/kartikey.sinha/Desktop/local-git-repos/ma-versions
files=("$root"/v{012..014}/*.ma)
python3 research/benchmark_version_store.py --mode raw --sizes 4096 16384 65536 "${files[@]}" > maya-raw16-v012-v014.json
python3 research/benchmark_version_store.py --mode dcc --sizes 4096 16384 65536 "${files[@]}" > maya-dcc16-v012-v014.json
```

Compare archive growth at v013 and v014, including manifest bytes, and check `restore_exact` for all three. The store can reuse chunks from *all* prior inputs. For a strict comparison against the pairwise fixed-block result, run v013 and v014 alone in fresh stores. If the machine has only the standalone utility and zstd, running that utility with `--zstd` on the same files gives an independent pairwise delta baseline. [Linux workflow](scene-history-workflow.md)

## Share a structural profile of the two diagnostic pairs

Copy [maya_structure_pair.py](maya_structure_pair.py) beside the version folders
on the Linux machine. It runs with standard Python 3.8+, including the 3.9
interpreter used for the fixed-block report. In Bash:

```bash
root=/home/kartikey.sinha/Desktop/local-git-repos/ma-versions
hard=("$root"/v013/*.ma "$root"/v014/*.ma)
control=("$root"/v008/*.ma "$root"/v009/*.ma)

python3 "$root/maya_structure_pair.py" "${hard[@]}" > "$root/structure-v013-v014.json"
python3 "$root/maya_structure_pair.py" "${control[@]}" > "$root/structure-v008-v009.json"
```

These globs assume one non-hidden plain .ma directly inside each version
folder. Each invocation accepts exactly two paths, base first. The script
treats semicolon-terminated commands as records, skips delimiters in quoted
strings and comments, and accounts for whitespace and comments between commands
under `layout`. It retains the exact original bytes for hash comparison,
including whitespace inside a command. It reads one file into memory at a time
and indexes base record hashes and offsets. Use stable copies. This is a lexical
profile of Maya-written ASCII saves, not a MEL interpreter or a scene graph.

For each target byte, `target_overlap` reports one of three cases. The complete
record matched a base record at the same offset, matched at another offset, or
had no exact match. A one-digit change in a long key array counts the entire
command under the last case. A matching command can also occur under a
different node. Treat these as byte-reuse diagnostics. The top displacement
table weights target bytes by the signed offset difference for shifted commands
with a unique occurrence in the base. Concentration around one displacement
supports an offset-shift explanation; multiple displacements can also arise
from multiple edits.

Attach the two JSON files or paste them here with their pair labels. Only fixed
category labels, counts, byte lengths and aggregate displacements appear in the
reports. Scene names, paths, values, text and content hashes stay out of the JSON.
Counts and sizes still describe the project. If direct inspection is appropriate,
an approved pair of small .ma attachments or a sanitized reproducer from both
revisions lets us rerun candidate chunkers; record any sanitization because it
changes the benchmark input. A Linux-local path alone does not transfer data.

For actual storage, run this second block in the same shell from the current
repository root with its dependencies installed (tested with Python 3.11).
Each invocation creates a separate temporary store and restores both inputs.

```bash
for mode in raw dcc; do
  python research/benchmark_version_store.py --mode "$mode" --sizes 4096 16384 65536 "${hard[@]}" > "$root/store-$mode-v013-v014.json" || break
  python research/benchmark_version_store.py --mode "$mode" --sizes 4096 16384 65536 "${control[@]}" > "$root/store-$mode-v008-v009.json" || break
done
```

Compare the second version's `archive_growth_bytes` at the same chunk settings
and verify `restore_exact` for both versions. These store reports include file
fingerprints. They can be removed before sharing. A successful structural
profile alone does not establish an archive saving.

## Results from the two structural profiles

The [v013→v014 profile](structure-13-14) and [v008→v009 profile](structure-8-9)
have base and target lengths matching the corresponding entries in the Linux
fixed-block report. For each target, the record categories sum to its full byte
length. Percentages below use the target's on-disk size as denominator.

| Pair | 16 KiB fixed-block reuse | Exact record at same offset | Exact record at another offset | Any exact record match | Bytes in unmatched target records |
| --- | ---: | ---: | ---: | ---: | ---: |
| v013→v014 | 0.00% | 0.16% | 95.54% | 95.69% | 1,354,226 |
| v008→v009 | 78.56% | 75.94% | 21.12% | 97.06% | 921,488 |

Percentages are rounded independently. For v013→v014, commands unique in the
base accounting for 9,375,922 target bytes appeared five bytes later. Other
large groups shifted by −376, +575 and +574 bytes. These offsets explain how
much identical text can survive without aligning to a 16 KiB grid. They do
not locate the originating edit or establish that each group is contiguous.
For v008→v009, 23,805,352 target bytes matched whole records at their original
positions. Fixed blocks can also match at other block positions or inside
partially rewritten long records, so the two metrics need not agree.

In v013→v014, all 5,464,289 bytes of connection commands matched at another
offset. In the recognized key-value category, only 29 of 1,561,875 bytes belonged
to unmatched records. The general setAttr category accounted for 1,353,410
of 1,354,226 unmatched bytes. For v008→v009 its share was 920,815 of 921,488.
A one-byte edit could cause a whole large attribute command to enter this
bucket. The summaries omit attribute names, lengths of individual changed
commands, matching order and the source bytes required to test that hypothesis.

Use the v013/v014 scene pair first to benchmark raw CDC and the current
Maya-aware store, verifying both restores and charging the target manifest.
Compare the v008/v009 control with the same settings. If long changed setAttr
payloads dominate residual cost, test CDC within those payloads. If adjoining
unchanged commands retain their order, test grouping them to reduce the
number of manifest entries. These profiles measure byte identity of complete
records (including layout); they do not measure a particular storage recipe.

## Verified CAS results on the Linux workstation

The earlier pairwise CAS report used Python 3.9.21 and 4/16/64 KiB
minimum/nominal/maximum chunk sizes for both methods. The input sizes and
SHA-256 fingerprints for all four scenes match the earlier 19-version report.
Each pair and method used a fresh store. All eight reported restores matched
the corresponding original converted ASCII file by length and SHA-256.

| Pair | Chunker | New chunk bytes | New manifest bytes | Added archive bytes | Incremental saving | Two-version archive saving |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v013→v014 | Raw CDC | 2,108,434 | 77,655 | 2,186,089 | 93.04% | 46.84% |
| v013→v014 | Maya-aware | 1,777,328 | 3,656,893 | 5,434,221 | 82.71% | 40.17% |
| v008→v009 | Raw CDC | 1,470,285 | 77,210 | 1,547,495 | 95.06% | 47.85% |
| v008→v009 | Maya-aware | 1,444,261 | 3,640,999 | 5,085,260 | 83.78% | 40.73% |

Both savings columns count chunk and manifest file lengths. Incremental saving
assumes the base is already archived. Two-version saving includes both versions'
archive costs divided against the combined source lengths. The store also kept
full working copies totalling 62,856,218 bytes and 62,692,384 bytes for the
respective pairs. Include those for an installation retaining both checkouts;
filesystem allocation and a comparison to independently compressed files remain
unmeasured here.

The Maya-aware cuts saved an additional 331,106 and 26,024 bytes of new chunk
payload, respectively. Their target manifests consumed 67.3% and 71.6% of
archive growth. At unchanged payload, those manifests would need to fit within
408,761 and 103,234 bytes respectively to tie the measured raw CDC totals.
Target ingest including checkout took 5.97–7.22 s for raw CDC and 66.18–66.42 s
for Maya-aware CDC. Target rebuild took 0.11–0.12 s and 2.09–2.15 s respectively
in these single runs.

Use raw CDC as the reference for the full 19-version history. Compare grouping
small Maya records and a compact manifest independently, charging all metadata
and checking exact restore. The two pairs come from one converted shot. Native
Maya editability of these CAS rebuilds and performance across other projects
require separate checks.

## Run all 19 versions in one raw CDC store

Paste this into Bash on the Linux workstation using the existing benchmark
checkout. The version folders previously contained one finished scene each.

```bash
(
  set -e
  cd /home/kartikey.sinha/Desktop/local-git-repos/chimera-maya-bench
  shopt -s nullglob nocaseglob
  files=()
  for ((n=1; n<=19; n++)); do
    printf -v version 'v%03d' "$n"
    scenes=(../ma-versions/"$version"/*.ma)
    if [[ ${#scenes[@]} -ne 1 || ! -f "${scenes[0]}" || ! -r "${scenes[0]}" ]]; then
      echo "Expected one readable .ma in $version; found ${#scenes[@]} matches." >&2
      exit 1
    fi
    files+=("${scenes[0]}")
  done
  .venv/bin/python research/benchmark_version_store.py --mode raw \
    --sizes 4096 16384 65536 "${files[@]}" > "$HOME/chimera-maya-raw-19.json"
  echo "Verified all 19 restores. Report: $HOME/chimera-maya-raw-19.json"
)
```

The run writes JSON after all restores finish. v001 establishes the base; each
later version can reuse chunks from any preceding version. Compute total
history saving as one minus the sum of archive growth divided by the sum of
original sizes. The temporary store also materializes full working copies;
these appear separately in the report.

## Full shot history and the next tuning trial

The [19-version raw CDC report](chimera-maya-result) now occupies the path
previously used for the two-pair report. All 19 input hashes and sizes match the
original Linux inventory; every version passed independent SHA-256 restoration.
The source files totalled 586,696,185 bytes. The final archive used 92,066,160
bytes of chunks and 1,447,593 bytes of manifests, giving 84.06% total archive
saving. Across v002–v019 the byte-weighted incremental saving was 87.92%;
14 of those 18 revisions saved at least 80%. Under the benchmark's checkout
policy the store also held 586,696,185 bytes of full files. The archive saving
applies to chunks and manifests only. v004 incurred the largest growth
(13,068,831 bytes, 58.27% saved). Other below-80% versions were v002, v010 and
v011. Compare methods using identical available history: v014 gained additional
reuse when earlier versions besides v013 were also present.

The [spaced-anchor trial](maya_grouped_anchor_trial.py) evaluates a deterministic
alternative to training. From the original Maya anchors, keep the next only
after 8 KiB from the previous retained anchor (starting at offset zero), then
run the existing 4/16/64 KiB CDC with those forced boundaries. The spacing
applies between retained semantic anchors; the CDC can introduce other cuts.
Each method writes original chunks and JSON manifests in its own temporary
directory and restores each input. This experiment bypasses integrated checkout
creation; its archive byte counts are comparable to the raw benchmark's chunk
and manifest lengths, while timing covers different work.

On the public camera one-digit edit, raw and grouped each added 47,808 bytes,
versus 1,704 for all anchors. The camera retained zero anchors under the spacing
rule. On the public skeleton one-digit edit, raw added 56,179 bytes, grouped
added 9,869 bytes, and all anchors added 64,493 bytes. These two favorable
controlled edits motivate a trial; they cannot establish production performance.

For an initial paired test, copy the trial script beside benchmark_version_store.py
in the Linux checkout and run it on v003 and v004 with the checkout Python. Pair
results use a fresh base, unlike the published 19-version history. The trial JSON
includes per-version chunk count, new payload, manifest bytes, elapsed time and
restore checks. Share the JSON for rule evaluation; share a byte-preserved pair
when direct experiments on new boundary or manifest designs are needed. Reserve
a separate shot, ideally from another project, before selecting a default.
