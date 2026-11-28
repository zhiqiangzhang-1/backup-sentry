# Agent design

**Track:** Inbox & Calendar. The inbox is a folder of actual RFC-style MIME messages, not a message transcript supplied to a chatbot.

1. Watch the receiving directory for completed `.eml` deliveries and inventory them.
2. Parse the envelope, text and direct attachments within size and structure limits. Never execute, extract, follow links, or shell out on inbox inputs.
3. Classify a capped English subject/body with an original, offline multinomial Naive Bayes model trained on 24 synthetic phrases. A declared manifest filename is checked regardless of model. An opaque filename is prioritized on a delivery classification. If volumes remain unresolved, the planner expands to deferred messages and compares attachment bytes instead of assuming they are irrelevant. Results from completed deep scans are cached for the duration of the watcher. The diagnostic duplicate count covers inspected evidence, not unrelated opaque attachments that were never needed for a complete result.
4. Reconcile by trusted SHA-256 and expected names, retaining exact duplicate evidence, absent evidence and conflicting declared names as distinct observations.
5. Recheck the bounded inventory and observed file identity immediately before publishing a clean receipt. Known changes cause retry, not a clean receipt; unreadable inbox items or a malformed attachment with an expected name block clean verification even with matching copies. Append a receipt when observed evidence changes; keep the watcher active for late mail unless the verified-only exit is enabled. Preserve a trace of reads, model route/score, escalation, proof and cancellation.

The model has no tool access, authority to select paths, ability to contact a service, or control over the verification gate. The classification margin isn't a calibrated probability. The hand-authored synthetic holdout is a small diagnostic of text-vs-filename routing; perfect results on it are not a real-world accuracy estimate. The normal trace shows both a model-prioritized opaque file and a misrouted opaque file recovered by evidence-driven expansion.

We work upstream of [Restic repository checks](https://restic.readthedocs.io/en/stable/045_working_with_repos.html) and [BagIt package validation](https://www.rfc-editor.org/rfc/rfc8493.html). This is not a Restic or BagIt implementation. Python’s [email documentation](https://docs.python.org/3/library/email.message.html) describes why attached messages are an explicit MIME traversal boundary.
