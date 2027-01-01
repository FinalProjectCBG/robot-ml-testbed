# Approve a model revision before fetching its weights

A public model link can change between review and execution. Workspace resolves the checkpoint and revision during review and shows their download size. Approval fixes the source, checkpoint and revision. A later update requires fresh approval. A [pool worker](0015-shared-machine-pool.md) can reuse verified files for that revision or fetch missing files after approval.

Each machine has its own bounded cache shared by its executors. This can duplicate files across machines, but it lets independent lab machines work without a shared storage service. Direct uploads stay private to their browser session. The shared site accepts model data through approved adapters and never runs code from a linked repository.
