# Automatic feedback batches

AstraKeys batches eligible GitHub Issues in groups of three and asks GitHub Copilot cloud agent to prepare one reviewable pull request for each batch.

## Which issues enter a batch

- Bug and crash reports from any author.
- Feature suggestions only when the original reporter is the current repository owner (`sqeuka`) or the legacy login `SMisha2` (case-insensitive).
- Closed issues, pull requests, and issues already carrying the feedback:batched label are skipped.

The batcher processes the oldest eligible reports first. If six or more are waiting, it creates more than one batch in the same workflow run.

## One-time repository setup

The automation does not contain a maintainer token. The repository owner must configure it:

1. Make sure GitHub Copilot cloud agent is available for the account and enabled for this repository.
2. Create a fine-grained personal access token scoped only to this repository (`sqeuka/AstraKeys`).
3. Give the token the minimum permissions required by GitHub's Copilot issue-assignment API:
   - Metadata: read
   - Actions: read and write
   - Contents: read and write
   - Issues: read and write
   - Pull requests: read and write
4. Open Settings → Secrets and variables → Actions and add a repository secret named COPILOT_AGENT_TOKEN containing that token.
5. After saving the secret, open Actions → Batch feedback for Copilot → Run workflow once to process any reports that were already queued.

Do not put the token in source code, an issue, a commit, or the distributed EXE.

## What happens at the threshold

When three eligible issues are waiting, the workflow creates a [Feedback batch] issue and assigns copilot-swe-agent[bot] with instructions to:
- inspect all three original reports and the current code;
- fix reproducible bugs;
- implement suggestions only from the current repository owner (`sqeuka`) or the legacy `SMisha2` login;
- add regression tests and run the project's checks;
- open a single PR against main.

The agent is explicitly told not to merge, close original issues, push directly to main, change release versions, or publish a release. Every PR remains subject to human review.

If COPILOT_AGENT_TOKEN is missing, the source issues receive feedback:waiting-for-agent and remain queued. The workflow can be started manually after the secret is configured.

## Service and plan requirements

The workflow uses GitHub's Copilot issue-assignment API. Copilot cloud agent must be enabled for the repository, and the token must belong to an account with an eligible Copilot plan. GitHub may change API availability, subscription requirements, and permission names; the workflow will report an API error rather than silently marking a batch as processed.
