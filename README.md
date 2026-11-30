# Backup Sentry

**“Sent” is not a backup receipt.** Backup Sentry watches the receiving side of a split-archive handoff and writes evidence of which volumes actually arrived. If a volume is late, it names the gap and automatically reassesses the batch on delivery. A duplicate can't fill the gap, and a renamed volume can be identified by its bytes.

**Agentware 2026 · Inbox & Calendar · Offline · No accounts or paid APIs**

## Run it

Linux, Python 3.10+, a writable local directory, no third-party packages for the agent. From the repository root:

```sh
demo_dir=$(mktemp -d)
python3 -m sentry.demo --workdir "$demo_dir"
ls "$demo_dir/out"
python3 -m sentry.demo --staggered
python3 -m sentry.demo --review
python3 -m sentry.demo --rotation
python3 -m sentry.demo --cancel
python3 -m unittest discover -v
python3 -m tests.router_eval
```

The normal demo starts a child watcher and a producer delivers four synthetic MIME attachments and a duplicate. The inbox receives volumes 1, 4 and 2 first, then volume 3 under a different filename. The watcher first records the missing volume, then independently verifies all four. JSON receipts and JSONL traces remain in `"$demo_dir/out"`. Without `--workdir`, the demo cleans up its temporary files on exit.

Use `--staggered` to deliberately spread out the first arrivals and observe extra incomplete receipts before the same final result. The `--review` demo shows a damaged resend blocking verification until it is withdrawn. The `--rotation` demo replaces the configured inbox and stops in REVIEW. The `--cancel` demo sends SIGINT on the first read attempt; no inspection finishes and the other messages are not read.

For your own **sandbox** input, create distinct input and output directories. Supply a locally trusted manifest of expected filenames and SHA-256 values obtained independently of the inbox. These are the only required inputs:

```sh
python3 -m sentry --manifest trusted-manifest.json --inbox sandbox-inbox --out receipts --timeout 60
```

Manifest schema: JSON object with a safe slug in `batch` and a `volumes` mapping of expected `.zip` basenames to distinct lowercase 64-character SHA-256 digests. Never use a manifest attached to untrusted mail as your trust root. Producers should atomically rename a finished `.eml` file into the inbox. Ctrl+C (or SIGTERM) cancels the current process. Use `--stop-on-verified` when a single successful receipt should exit immediately. Exit statuses: 0 verified, 2 timeout without verification or startup error, 130 cancelled after watcher initialization.

The polling wait never intentionally extends beyond the remaining `--timeout`. The watcher still performs a final scan; that scan and OS scheduling can add time.

A stop during a final receipt publication can leave an already committed receipt. The audit records that receipt before cancellation; the watcher does not continue processing mail.

## Read the receipt

| Status | Meaning |
| --- | --- |
| `INCOMPLETE` | At least one expected digest has no qualifying received copy. List the exact missing volumes. |
| `REVIEW` | Scope or inbox stability prevents a reliable answer, or a full set also has an unreadable input or a damaged/conflicting copy of a declared volume. |
| `CHECKSUM_VERIFIED` | Every expected digest has a qualifying received copy, with no declared-name checksum conflict in the batch. |
| `NOT_TESTED` | Restore status, always reported separately. Nothing is extracted, decrypted, or restored. |

The current recording and receipt evidence are in [`traces/v9/`](traces/v9/), from four real runs in the synthetic sandbox. Inspect `normal-*`, `review-*`, `rotation-*` and `cancel-*` for receipt transitions and stops. Earlier baseline traces stay in `traces/`. The associated video plays back the recorded terminal transcript at actual elapsed timing, with title cards and a pause for reading. Silent captions and terminal output carry the full story. The base commands above do not need the optional video renderer (`media/render_demo.py`).

**Audit this unattended run:** In the [v9 trace](traces/v9/normal-trace-087285b8b24e.jsonl#L9-L13), the model routes the opaque volume-2 attachment to `other`. The missing-volume rule automatically escalates and hashes it. The [final receipt](traces/v9/normal-receipt-087285b8b24e-004.json) credits the same message as `hash_only` and shows 4/4 after the late third volume arrives. The model prioritizes work; only the manifest digests determine the result.

[Memory comparison and reproduction](tests/RESULTS.md#version-5-lower-peak-memory). The local parser retains the mail size limit and does not extract attachments.

[Official Trap Pack coverage](tests/trap-pack/RESULTS.md): all four Inbox & Calendar fixtures were evaluated against the receiver-side backup task; the other 16 were outside the agent’s input scope.

## Honest limits

One preselected batch per watcher. Bounded local MIME inbox, no production mailbox connection, scheduler or background service. A forwarded email attachment or a sender-side message outside the input directory is not a qualifying delivery. Groups of backups need separate sandbox inputs to avoid ambiguous declared names. The manifest, input folder membership and local filesystem permissions are operator trust boundaries; a matching digest authenticates bytes to that manifest, not the sender. The agent doesn't sign receipts. Before publishing a clean receipt, the watcher rechecks the bounded inbox inventory and file identity. A detected change defers publication, and an unstable inbox at timeout yields REVIEW. Replacing either configured directory stops the run instead of silently following it. Review the actual replacement and restart deliberately; earlier receipts are preserved. These checks are not a filesystem transaction: receipts describe an observation, not indefinitely valid storage. See [AGENT.md](AGENT.md) and [SAFETY.md](SAFETY.md).
