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
