"""Held-out synthetic routing examples, distinct phrasings from the training set."""
from sentry.router import Router

HELD_OUT = [
 (True, "artifact-a.bin", "Cold-storage relay: recovery archive segment included."),
 (True, "receipt.zip", "The nightly replica is split; this parcel carries its snapshot data."),
 (True, "export-5.zip", "Second delivery in the recovery shipment, binary volume enclosed."),
 (True, "untitled.zip", "Storage export backup bundle went through on the retry."),
 (True, "snapshot-v2.zip", "Replica payload arrived from overnight handoff."),
 (True, "download.zip", "A slice of the encrypted restore archive is in this message."),
 (True, "other.zip", "Another scheduled backup transfer is attached, data file only."),
 (True, "bundle-v9.zip", "Disaster recovery set payload, following the first volume."),
 (False, "backup-v4.zip", "Review meeting agenda and archive retention policy slides."),
 (False, "quote.zip", "Check invoicing renewal and monthly projected costs."),
 (False, "recovery-v2.zip", "Backup procedure design review, draft documentation."),
 (False, "photos.zip", "Travel expense receipts and lunch booking details."),
 (False, "snapshot-v8.zip", "Invitation for quarterly finance conference; confirm attendance."),
 (False, "letter.zip", "Calendar invitation and password policy guidance for staff."),
 (False, "docs.zip", "Archive retention purchase order; reply before close."),
 (False, "archive-v3.zip", "Disaster recovery planning discussion notes and presentation."),
]

def main():
    import re
    router = Router()
    import json
    scores = {}
    for mode in ["offline_model", "filename_baseline"]:
        counts = dict(tp=0, tn=0, fp=0, fn=0, abstain=0)
        for expected, name, line in HELD_OUT:
            if mode == "offline_model":
                route, _ = router.classify(line)
                if route == "uncertain":
                    counts["abstain"] += 1
                positive = route == "delivery"
            else:
                positive = bool(re.search(r"(?:backup|snapshot|archive|recovery)-v\d+\.zip$", name))
            counts[("tp" if positive else "fn") if expected else ("fp" if positive else "tn")] += 1
        scores[mode] = counts
    print(json.dumps({"n": len(HELD_OUT), "scope": "synthetic routing only, not restore accuracy", **scores}, indent=2))

if __name__ == "__main__":
    main()
