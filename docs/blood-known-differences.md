# Blood mkclean known differences

## Truncated input (issue #86)

The sample is the first 68,884 bytes of `blood-mkclean/test-corpus/test-ffmpeg-default.mkv`. The cut falls inside the 6th Cluster. That Cluster's declared end is offset 82,260, which is 13,376 bytes past the cut. The children that fit are the CRC, the timestamp, and one complete audio SimpleBlock (track 2, timecode 0, end offset 68,627). The next element is a video SimpleBlock (track 1, timecode 72, 2,707 bytes) that starts inside the file and ends at offset 71,337, past the cut.

C mkclean 0.10.0 still writes that Cluster with size 2,883, so the element ends at offset 71,451, and it writes the Segment with size 137,716, so the element ends at offset 137,753. Both ends are past the 68,741-byte file it produces. `--regression` then aborts in `EBML_ElementRender` (exit status -6). `--optimize --compalgo 0` aborts earlier in `GetBlockFrameSize`.

Cues in that partial `--regression` file are 96 bytes. Five CuePoints (times 0, 1000, 2000, 3000, and 4000) refer to Clusters that are complete in the cut. The sixth CuePoint is 16 bytes: CueTime 5000, track 1, cluster position 68,525 (the 6th Cluster). The track 1 block for that timestamp is the video SimpleBlock that crosses EOF. It is not present as a complete block.

Blood exits 0. The Segment size equals the output length. The last Cluster keeps only children that end at or before EOF, including that complete audio SimpleBlock, and its size stays inside the file. Blood does not write the CueTime 5000 CuePoint, so the Cues payload is 80 bytes. `--remux` uses the same clamp: complete blocks from the truncated Cluster are kept, and the past-EOF CuePoint is not written.

This is intentional. Blood writes a valid file where C writes sizes past EOF and then aborts.

Machine-readable manifest: [blood-known-differences.json](blood-known-differences.json). The truncated prefix is sha256 `a444e8468f61f8d1da071b1435113eedd87c585ffda6fe048380b7547b713a94` (68884 bytes). `--regression` expects C exit -6 and Blood exit 0.

## Windows exit codes (issue #67)

On Windows, C mkclean returns negative exit codes as signed 32-bit values. Blood mkclean folds those negative codes to 8-bit unsigned values (`code + 256`). PowerShell `$LASTEXITCODE` shows the difference:

| Case | C mkclean | Blood mkclean |
| --- | --- | --- |
| `--version`, `-h`, or no arguments | -1 | 255 |
| missing source file | -2 | 254 |
| `--doctype 99` | -8 | 248 |

The cause is `fold_exit` in `blood-mkclean/pipeline.blood` and `pub fn main() -> u8` in `blood-mkclean/mkclean.blood`. `main` returns the `u8` from `fold_exit`, which adds 256 to a negative code. This is an accepted difference under the pinned Blood 0.0.27 toolchain. On Linux both appear as 8-bit values, so this section does not describe a Linux parity failure.
