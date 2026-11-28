# Reliability evidence

This page describes local project fixtures; for the four verified official inbox cases, see [official Trap Pack results](trap-pack/RESULTS.md).

Run `python3 -m unittest discover -v` from the repository root. The suite observes:
- Unattended completion after a missing middle volume arrives under an opaque name: refusal to certify before arrival; 4 verified digests after arrival.
- One cancellation during a real read with remaining deliveries queued, no receipt published, originals unchanged.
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

The suite also exercises bounded retries through verification timeout, caps directories full of irrelevant entries, and runs a real child watcher from REVIEW to CHECKSUM_VERIFIED after a synthetic fixture producer removes a corrupt duplicate. The two publication-window tests make their local mutations at a controlled program boundary so the regression is deterministic. The solution uses [Python's file-descriptor-relative stat and fstat interfaces](https://docs.python.org/3/library/os.html#os.stat), and honours explicit [MIME decoding defects](https://docs.python.org/3/library/email.errors.html). Metadata checks help detect concurrent changes; they are not a cross-file filesystem transaction. The current suite contains 21 tests and uses only local synthetic data.


## Version 3: directory rotation

Three new synthetic tests fail on v2 and pass on v3. Linux [keeps open file descriptors valid across rename](https://man7.org/linux/man-pages/man2/rename.2.html); using [Python's file identity comparison](https://docs.python.org/3/library/os.path.html#os.path.samestat) to check the configured path is therefore separate from rechecking files relative to a held directory.

| Local case | v2 | v3 |
| --- | --- | --- |
| Configured inbox is replaced immediately before a clean receipt | Certifies the old inbox | REVIEW, no stale matches published |
| Replacement inbox arrives mid-watch | Keeps polling the retired directory | Stops in REVIEW; an explicit restart verifies the replacement |
| Configured output is moved aside before publication | Writes in the retired output | Stops without writing a receipt in either destination |

In the [rotation recording](../traces/v3/rotation-terminal.json), a real watcher detects an ordinary simulated directory rotation and preserves its earlier incomplete receipt. The full suite now has **24 tests**. These checks detect observed path changes and are not a cross-filesystem transaction. The scope remains a local Linux sandbox.
