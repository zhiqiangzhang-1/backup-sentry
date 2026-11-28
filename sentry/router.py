"""Small offline multinomial Naive Bayes model; never receives tool privileges."""
from collections import Counter
from math import log
import re

TRAIN = {
 "delivery": (
   "nightly backup volume encrypted archive attached delivery snapshot",
   "sending the next shard from last night's archive",
   "here comes another segment of the backup payload",
   "part of the recovery set is enclosed",
   "offsite archive bundle delivered by the backup exporter",
   "replica chunks from scheduled backup run arrived",
   "one more slice of the restore bundle enclosed",
   "backup shipment split into pieces payload attached",
   "transfer contains snapshot data file ready for verification",
   "resent archive payload for disaster recovery manifest",
   "snapshot handoff includes binary export volume",
   "restore media packet here is the archive segment",
 ),
 "other": (
   "lunch schedule with finance attached calendar invite",
   "renew cloud subscription before monthly invoice closes",
   "please review presentation slides this afternoon",
   "backup meeting notes discussion of disaster recovery policy",
   "attached agreement for archive retention discussions",
   "conference invitation recovery planning agenda next week",
   "please confirm your attendance for the quarterly review",
   "design report on storage capacity and projected costs",
   "book receipts from our recent travel expense report",
   "new password policy guidance for all employees",
   "shipping delay for the office equipment purchase order",
   "draft of updated documentation on backup procedures",
 ),
}

def tokens(s):
    return re.findall(r"[a-z]{2,}", s.lower()[:4096])

class Router:
    def __init__(self):
        self.counts = {label: Counter(word for example in examples for word in tokens(example))
                       for label, examples in TRAIN.items()}
        self.vocab = set().union(*(set(c) for c in self.counts.values()))
        self.totals = {label: sum(c.values()) + len(self.vocab) for label, c in self.counts.items()}

    def classify(self, text):
        words = [w for w in tokens(text) if w in self.vocab]
        if not words:
            return "uncertain", 0.0
        scores = {label: sum(log((counts[word] + 1) / self.totals[label]) for word in words)
                  for label, counts in self.counts.items()}
        margin = scores["delivery"] - scores["other"]
        return ("delivery" if margin >= .4 else "other" if margin <= -.4 else "uncertain"), round(margin, 3)
