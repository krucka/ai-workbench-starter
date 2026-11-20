# Optional: an AI reviewer on every pull request

A second model reviewing each PR catches what the agent that wrote it cannot see in its own work.
This page describes the loop; the reviewer itself is a GitHub app or action you choose (for example
GitHub Copilot code review, the Claude Code GitHub Action, Cursor Bugbot, or CodeRabbit). Setting
one up, and any cost it carries, is the owner's decision.

## The loop

1. The agent pushes the branch and opens the PR, then summarizes what changed and names its own
   weak points: what is unverified, assumed, or tested only in the easy case. The reviewer's
   rules tell it to check those first.
2. The reviewer reviews. A PR is not finished when it is opened; it is finished when the reviewer
   has reviewed its latest commit and every finding is addressed.
3. The agent reads every finding, fixes the real ones, and pushes. A finding judged not real gets a
   reply with evidence, never silence, and never a fix that merely narrows the claim.
4. Repeat within the round caps:
   - **Documentation or record PRs** (nothing executes): one round. Fix what is real; the fix
     commit rides on the PR without another review.
   - **Code PRs** (anything that executes): up to five rounds. At five, stop and ask the owner
     whether to continue or land as is.
5. The owner merges. The agent never does.

## Waiting for a review

Do not poll by hand, and do not ask the owner to watch. If the reviewer reports as a GitHub check,
`gh pr checks <number> --watch` waits until the checks finish. Read inline review comments through
the API, because `gh pr view --comments` leaves them out:

```text
gh api --paginate repos/<owner>/<repo>/pulls/<number>/comments
```

## Rules for the reviewer

`docs/templates/reviewer-rules.md` is a starting rules file. Copy it to wherever your reviewer
reads its instructions (for Cursor Bugbot that is `.cursor/BUGBOT.md`; for others, see the
reviewer's documentation) and adjust it to the workbench.

## Addressing findings

- Assume the finding applies to the code you just wrote, too: new code is often copied from the
  old.
- Fix the most severe findings first. The most serious class is a failure that reports success.
- A finding that shows past evidence was invalid means the evidence is regenerated, not
  footnoted, and any claim made from it is corrected out loud.
- Record what the finding taught in a `Lesson:` trailer on the fixing commit.
