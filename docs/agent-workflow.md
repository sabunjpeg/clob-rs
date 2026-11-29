# Research workflow

The coordinator assigns one writer per issue and worktree. Each issue links its prerequisites, implementation scope and acceptance tests. Use the issue number and base commit when handing work to another researcher. Implementation, measurement, reproduction and analysis have separate gates.

1. Resolve the branch and source revisions before building. Check the state and receipt contract against the sequential reference.
2. Have another researcher inspect the implementation and run independent tests at the proposed head. Record failures, fixes, commands and evidence in the PR.
3. Target component PRs at `research/integration`. Verify CI and the reviewed head before merging. Recheck integrated code and retain each measured commit.
4. Reserve the shared cloud host for one measurement process at a time. Use the same resource budget for paired arms. Keep failed runs and their reason.
5. An independent researcher uses a clean checkout and the archived inputs for reproduction. Regenerate figures from raw runs. Keep comparisons with missing operands open in the tracker.
6. Link measured artifacts and unresolved prerequisites in the integration PR to `main` for owner review.
