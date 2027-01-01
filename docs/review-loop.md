# Reviews: another model first, then the reviewer on the pull request

A second model catches what the agent that did the work cannot see in it. So finished work is
reviewed by another model before its pull request opens, or, in a workbench without a remote, before
the owner is asked to merge. Where the owner has set up an AI reviewer on pull requests as well, that
one looks once, at the end.

## The review by another model

1. **Do the work and test it.** A review is no substitute for the tests.
2. **Recommend a reviewer, and ask.** Take a model of another maker than your own where the owner has
   one, otherwise the strongest other model there is. Say which one, why in half a sentence, and what
   it will cost. **Only the owner's yes starts it.** One yes covers all rounds with that model. When
   the owner says no, as for a small change, say so in the pull request.
3. **Let the owner read along.** In an app whose sub-agents can run on that model, start the reviewer as
   a sub-agent: the owner opens it and reads what it tries and finds. Otherwise start that model's own
   command line tool where the owner can watch it, or give the owner the text for a second chat.
4. **Tell the reviewer** what the work is for and what must be true for it to be right, what was already
   checked, and your own weak points: what is unverified, assumed, or tested only in the easy case. Its
   rules are in `docs/templates/reviewer-rules.md`. It reads, runs and tries to break things, says for
   each finding what shows it, and changes nothing itself.
5. **Check every finding before you act on it.** When it is real, fix it whole, not only the case that
   was named. When it is not, say why, with what you ran or read.
6. **How many rounds** depends on what the work is:
   - **Record work** (write-ups, records, reference documents: nothing that executes): one review.
     Fix what is real; nobody looks at the fixes.
   - **All other work** (scripts, tools, apps, anything that executes, and the agents' rule files): the
     same reviewer looks at the fixes, until a round finds nothing real, five rounds at most. Then stop
     and ask the owner.

## Optional: an AI reviewer on every pull request

This one is a GitHub app or action the owner chooses (for example GitHub Copilot code review, the
Claude Code GitHub Action, Cursor Bugbot, or CodeRabbit). Setting one up, and any cost it carries, is
the owner's decision.

1. Push the branch and open the PR. Summarize what changed, what the first review found, and the weak
   points that are left. The reviewer's rules tell it to check those first.
2. The reviewer looks once. Do not move on to the next task while that is outstanding.
3. Read every finding, fix the real ones, and push. A finding judged not real gets a reply with
   evidence, never silence, and never a fix that merely narrows the claim.
4. Then the PR is done. The reviewer looks again only when the owner asks for it. Some reviewers come
   back after every push by themselves: read what they say, and fix what is real.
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
