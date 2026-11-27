---
name: codewizh-review
description: Review a pull request before release using the pinned CI report, deployed consumer versions, recommended tests, and observed coverage.
---

Resolve the full head and merge-base commits for the requested PR using local Git. Use the CI job's recorded revision pair when reviewing its artifact. Ask for the target branch if it cannot be determined.

1. Read the matching local report with `codewizh_review`. When multiple reports exist, choose the CI artifact by its SHA-256 review ID. A trusted CI download can be registered with `codewizh review-import review.json` in the reviewed repository.
2. If no artifact is available, a local `codewizh review --base BASE --head HEAD --register --output review.json` can produce a review. Identify it as a local review. Use trusted inventory and receipts supplied for that run. If these inputs are missing, record the gap.
3. Report the environment outcome, the deployed consumer commit and read site, selected tests and their reasons, observed results and unmeasured changed lines. Expand the relevant `codewizh_evidence` ID when the brief omits details. Honour a full-suite fallback.
4. Conclude with the specific test or environment to check. Keep unresolved routes and unverified deployments visible.

Check capabilities on older engines. A 2.x CLI with review support can render its existing JSON without MCP review tools; 1.x can trace source impact. State the installed version and any missing capability.
