# 29: VLA vulnerabilities from the review

**What to build:** The VLA plugin holds vulnerability records from the literature review: adversarial input, backdoored weights, scene changes, stale frames, natural corruptions and a physical patch, each with its source paper and failure definition.

**Blocked by:** 27 (VLA plugin with SmolVLA)

**Status:** ready-for-agent

- [ ] Each record cites a paper from the review
- [ ] Each runs on SmolVLA and OpenVLA in LIBERO and reports an outcome
- [ ] Vulnerabilities that need a capability LIBERO lacks are listed as "no environment", not silently dropped
