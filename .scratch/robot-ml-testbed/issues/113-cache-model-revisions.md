# 113 · Prepare and reuse verified public models

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

After approval, prepare the pinned model on a worker without reserving an executor or GPU until all files are ready.

**Blocked by** [111 · Review a public model link before approval](111-select-linked-models.md)

**Status** Built locally, awaiting review. Cache tests used small offline files and simulated provider responses. Live model weight downloads remain unverified.

- [x] Reserve disk space before transfer, use one active download per machine by default and a 50 GiB admin-adjustable budget including partial files. Share same-revision downloads and stop when the last waiter leaves. Abort a stalled download after five minutes.
- [x] Recheck access, immutable source and file integrity. Reject partial, restricted and damaged entries. Reuse unchanged files across revisions where supported while keeping pinned versions intact. Keep private uploads out of the cache.
- [x] Evict unused files in least-recently-used order. Report temporary shortages distinctly from impossible sizes, preserve files in use and expose a safe reuse or download record. Verify with small offline provider fixtures.
