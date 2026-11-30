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

## Version 5: lower peak memory

The standard-library MIME parser now reads bounded raw bytes through an ASCII/surrogateescape text stream. This avoids an extra whole-message text copy while retaining the existing MIME tree and transfer decoder. Line endings are not translated: the tests verify exact unencoded bytes across CRLF, LF and bare CR, as well as matching results for encoded payloads and defects.

On one Linux host (Python 3.12.14, x86_64), the watcher produced identical 4/4 receipts in all 24 synthetic trials. Median peak resident memory (Linux VmHWM, KiB):

| Synthetic inbox | V4 parser | V5 parser |
| --- | ---: | ---: |
| 124 small emails | 13,780 | 13,828 |
| 52 mixed emails (~49 MiB total) | 24,752 | 18,348 |
| 16 MiB unrelated attachment, not decoded | 209,792 | 97,920 |
| 16 MiB named backup volume, decoded and hashed | 209,664 | 160,272 |

Reproduce with `python3 -m tests.bench_mime` from the repository root. It generates fresh synthetic input, alternates the old and new parser in separate watcher processes, and checks entire receipts for equality. [Raw measurements](mime-memory-v5.jsonl) include timings for transparency; hardware and workload affect results. The improvement is not a claim of constant memory or universal speedup. The 24 MiB encoded mail limit still applies. The full suite has **27 tests**; the four in-scope official email fixtures also passed.

## Version 6: honor the polling deadline

With an empty synthetic inbox and `--timeout 0.2 --interval 2`, the actual watcher ended its polling window at 2.001–2.005 seconds on v5 versus 0.201–0.207 seconds on v6 (three local CLI runs per version, measured by the `window_closed` event). Each run exited 2 with exactly one INCOMPLETE receipt and zero credits. [Raw measurements](timeout-v6.jsonl) include process wall time. With a controlled clock the two new tests also verify that deliveries during the last wait are still counted by the final scan: both fail on v5 and pass on v6. Normal sleeps are capped using [Python's monotonic clock](https://docs.python.org/3/library/time.html#time.monotonic); a final scan and OS scheduling can still add time. The full suite has **29 tests**; the four in-scope official fixtures also passed.

## Version 7: cancellation at the local commit boundary

Two deterministic regressions emulate SIGINT and SIGTERM immediately after a real receipt hard-link in a 512-entry / 128-email synthetic inbox. On v6 the JSON receipt exists but the audit jumps directly to cancellation. On v7 the audit names the committed receipt and then records cancellation, with exit 130, no completion message and no leftover temporary receipt. Audit and temporary-file cleanup occur before optional terminal receipt output. Cancellation outside the short local commit bookkeeping remains interruptible as before. This does not make receipt files and audit logs one crash-atomic transaction or guarantee fixed cancellation latency. See [Python signal handling](https://docs.python.org/3/library/signal.html#execution-of-python-signal-handlers).

A separate end-to-end baseline exercise delivered SIGINT/SIGTERM on an observed large attachment read with three active producer threads and a prior incomplete receipt. All six runs preserved that receipt, stopped without a completed large read, and a subsequent explicit restart used a new run ID and verified 4/4 after the missing volume arrived. The full v7 suite has **31 tests**, and the four in-scope official mail fixtures also passed.

## V8: operator cancellation during inbox rotation

At 512 entries and 128 eligible synthetic emails, an inbox rotation immediately after an INCOMPLETE receipt followed by SIGINT just before the terminal REVIEW commit, or SIGTERM just after its real hard-link, produced an unhandled internal stop on v7. Both regression cases now exit 130 and record cancellation: the first leaves the prior receipt alone, and the second records the already committed REVIEW before cancellation. Ordinary rotation still exits 2 and requires an explicit restart. See [the Python exception-handler rules](https://docs.python.org/3/reference/compound_stmts.html#except-clause).

In [six separate synthetic CLI rotation and restart runs](rotation-restart-v8.jsonl), three producer threads churned the replacement inbox during the explicit restart. The new run credited only the one newly available volume on its first receipt, and all four only after the other three arrived. The earlier audit files, receipts and input bytes were preserved. No partial output or early clean result was observed. These injection-point checks cover cooperative operator signals, not abrupt process termination or power loss. **34 suite tests and the four in-scope official mail fixtures passed.**

## V9: explain a receipt creation failure in the audit

If the output directory stops accepting new files, a still-open audit can report `output_write_failed` with a symbolic [OS error code](https://docs.python.org/3/library/errno.html#errno.errorcode) and a restart hint. No clean receipt is published. The exit and CLI error are unchanged; reporting is best effort, applies to receipt creation, and is not a guarantee when audit I/O also fails.

In [six near-limit paired CLI runs](output-recovery-v9.jsonl), three read-only output transitions yielded EACCES and the new audit event; three rotated outputs kept the existing rotation event. The independent peer completed. In all six, restoration and restart preserved previous receipts, did not credit a withdrawn volume, and only verified after the correct redelivery. Two focused regressions cover synthetic ENOSPC and an unavailable audit call. The exact release passed **36 suite tests** and the **four official mail fixtures in scope**.
