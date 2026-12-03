# Manual release policy

AstraKeys does not automatically merge pull requests and does not automatically publish releases.

## Pull request handling

- CI checks PRs, but a successful check never merges a PR by itself.
- Changes remain in a reviewable pull request until a maintainer merges them.
- Bug-fix and feature-agent automation may create PRs, but it must not merge them, change release versions, create tags, or publish releases.
- Human review is required before merging.

## Release handling

The `.github/workflows/build.yml` workflow is triggered only by `workflow_dispatch` from the `main` branch. A maintainer must explicitly start it from GitHub Actions.

When manually started, it:
- calculates the next version (or accepts an explicit version);
- updates version metadata;
- compiles and lints the project;
- runs regression tests;
- builds and smoke-tests AstraKeys Full and Lite on Windows;
- generates SHA-256 files, build manifests and provenance attestations;
- publishes one GitHub Release only after both editions pass.

A normal issue, PR, push to `main`, CI success, or automatic feedback batch cannot publish a release.

## Emergency pause

Set the repository variable `RUN_WF=false` to block even manually dispatched release runs. When unset or `true`, manually dispatched release builds are allowed.

## Ownership

Only a maintainer should manually merge reviewed PRs and deliberately dispatch a release. The feedback agent is limited to creating code changes and reviewable PRs.
