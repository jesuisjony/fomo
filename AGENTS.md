# AGENTS.md

## Commands

- Check everything: `./scripts/verify.sh`. CI runs the same script.

## Gotchas

- This repo is public. Never commit wallets, keys, credentials, or trading limits. Those come from environment variables, Worker secrets, or a gitignored local file. Only a `.example` file with placeholders may be committed.
- Do not redeploy the live Worker or change its forwarding or brake settings unless an issue explicitly asks for that.

## Decisions not in the repo

- Open PRs ready, not as drafts, and enable auto-merge (`gh pr merge --auto --squash`).
- Never weaken, skip or delete a test to make CI pass. If a test blocks you, stop and report it.
- If `main` is red, fix it first.
- Merge the base into a head branch instead of rebasing, except when restacking a child after its parent merges.
- No code comments.
- Everything committed is in English.
- Agent commits end with an AI co-author trailer.
- A review finding names file:line and a concrete failure scenario. Without a scenario, leave it out.
- Formal verification stays declined unless Jhonny asks for it.
