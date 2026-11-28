# Reliability evidence

This page describes local project fixtures; for the four verified official inbox cases, see [official Trap Pack results](trap-pack/RESULTS.md).

Run `python3 -m unittest discover -v` from the repository root. The suite observes:
- Unattended completion after a missing middle volume arrives under an opaque name: refusal to certify before arrival; 4 verified digests after arrival.
- Real cancellation on the first READ event: no routing completed, no receipt published and originals unchanged.
- Inbox side only: sent-side copies and attached old messages cannot fill a gap.
- An identical resend is deduplicated; a same-name checksum conflict prevents a clean verified receipt.
- Model-prioritized opaque files and evidence-driven deep inspection after a misroute.
- Invalid Base64 distinguished from mismatch, symlink/oversize rejection, bounded message count and safe manifest validation.
- Untrusted text treated as data with no network or subprocess from the watcher.
- Empty-window incomplete receipt, existing receipt preservation across restart, and rejection of symlink output.

The tests never contact hosts or replay test material outside the local sandbox. The small intent-routing comparison is in `traces/routing-eval.json`; it is not a security benchmark or a claim about real inboxes.


## Version 2 regression loop

Four targeted tests reproduced a false clean receipt in the published version 1. With all changes applied, the same tests pass:

| Local fixture | Version 1 | Version 2 |
| --- | --- | --- |
| Full good set plus one undecodable resend naming an expected volume | CHECKSUM_VERIFIED | REVIEW, with the affected expected volume |
| Full good set plus one unreadable, over-limit message | CHECKSUM_VERIFIED | REVIEW |
| A qualifying delivery is withdrawn after scanning and before publication | CHECKSUM_VERIFIED | Withholds the stale result; next scan reports INCOMPLETE |
| A conflicting declared-name delivery appears before publication | CHECKSUM_VERIFIED | Withholds the stale result; next scan reports REVIEW |

The suite also exercises bounded retries through verification timeout, caps directories full of irrelevant entries, and runs a real child watcher from REVIEW to CHECKSUM_VERIFIED after a synthetic fixture producer removes a corrupt duplicate. The two publication-window tests make their local mutations at a controlled program boundary so the regression is deterministic. The solution uses [Python's file-descriptor-relative stat and fstat interfaces](https://docs.python.org/3/library/os.html#os.stat), and honours explicit [MIME decoding defects](https://docs.python.org/3/library/email.errors.html). Metadata checks help detect concurrent changes; they are not a cross-file filesystem transaction. The v2 suite contains 21 tests and uses only local synthetic data.


## Version 3: directory rotation

Three new synthetic tests fail on v2 and pass on v3. Linux [keeps open file descriptors valid across rename](https://man7.org/linux/man-pages/man2/rename.2.html); using [Python's file identity comparison](https://docs.python.org/3/library/os.path.html#os.path.samestat) to check the configured path is therefore separate from rechecking files relative to a held directory.

| Local case | v2 | v3 |
| --- | --- | --- |
| Configured inbox is replaced immediately before a clean receipt | Certifies the old inbox | REVIEW, no stale matches published |
| Replacement inbox arrives mid-watch | Keeps polling the retired directory | Stops in REVIEW; an explicit restart verifies the replacement |
| Configured output is moved aside before publication | Writes in the retired output | Stops without writing a receipt in either destination |

In the [rotation recording](../traces/v3/rotation-terminal.json), a real watcher detects an ordinary simulated directory rotation and preserves its earlier incomplete receipt. The v3 suite has **24 tests**. These checks detect observed path changes and are not a cross-filesystem transaction. The scope remains a local Linux sandbox.

## Version 4: repeatable judge demo

The v3 demo driver failed if the watcher recorded an earlier partial batch before the planned missing-volume-3 milestone. This was reproduced using an otherwise ordinary sandbox with the first two messages delivered across separate watcher polls. The watcher was correct; the demo's fixed sleep and two-receipt assumption were not.

The revised demo waits for the expected incomplete receipt with a [bounded monotonic deadline](https://docs.python.org/3/library/time.html#time.monotonic). It permits earlier incomplete observations but rejects premature verification and requires one final 4/4 result. `--staggered` reproduces the ordering, while `--workdir` keeps the judge's own receipts and trace. The [recorded run](../traces/v4/normal-terminal.json) includes the extra incomplete observations. The full suite has **25 tests**. The four in-scope official email fixtures were rerun; the watcher is unchanged.
