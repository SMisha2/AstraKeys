# Automatic merge and release

AstraKeys automatically merges eligible pull requests into `main` and starts a release after CI succeeds.

## Merge conditions

The `Auto-merge green pull requests` workflow listens for completion of the `Tests` workflow. It proceeds only when:

- the entire `Tests` workflow concludes successfully (lint, compile, tests and the Full/Lite Windows PR package smoke test);
- the run belongs to a pull request targeting this repository's `main`;
- the pull request is open and not a draft;
- the pull request comes from a branch in this same repository (fork PRs are not auto-merged);
- the PR head SHA still exactly matches the tested SHA;
- GitHub reports no merge conflicts.

The workflow uses squash merge. Add the `no-automerge` or `do-not-merge` label to hold a PR for manual review. GitHub branch protection and required approvals, if configured, remain enforced by the merge API.

The workflow does not check out or execute PR code. It reads PR metadata and uses GitHub's API only.

## Release conditions

After a successful merge, the workflow explicitly dispatches `.github/workflows/build.yml`. This is necessary because merges performed with the repository's `GITHUB_TOKEN` do not start normal push-triggered workflows.

The release workflow calculates the next version from the latest GitHub Release, updates version metadata, then runs the full Windows release build:
- compile and lint;
- regression tests;
- build and smoke-test AstraKeys Full and Lite;
- generate SHA-256 files and build manifests;
- publish one GitHub Release with both editions and build provenance.

A GitHub Release is published only if the release build succeeds. Failed PR CI means no merge and no release. Failed release packaging means no public release.

## Emergency pause

The existing repository variable `RUN_WF=false` pauses release publication. When unset or set to `true`, automatic publishing is enabled. Remove the variable or set it to `true` to resume.

## Scope

This automation applies to same-repository, non-draft PRs targeting `main`. Fork PRs and PRs explicitly labelled `no-automerge` or `do-not-merge` require manual handling.
