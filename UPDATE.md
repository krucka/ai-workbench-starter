# UPDATE: bring an existing workbench up to this version of the kit

You are an AI agent. Your **owner** has a workbench that was set up from an older version of this kit
and wants what has changed since. This file is the whole procedure. Read all of it first.

You do not need to study both repositories and work out the differences. That is done:

- `CHANGES.md` (next to this file) lists every change since each version: why it was made, who needs
  it, and what it asks for in a workbench that already exists.
- `bootstrap/update.py` finds which of the workbench's files a change touches and whether the owner
  has changed them, and writes only what is safe.

## Ground rules

- The workbench's own rules hold throughout: its `AGENTS.md`, its release gates, its way of merging.
  Nothing here overrides them.
- An update is an offer. The owner may take all of it, some, or none, and what they changed on purpose
  stays changed.
- Nothing leaves the computer. The update only downloads the kit.
- Use the workbench's own Python command (its `AGENTS.md` names it) where this file says `<python>`.

## Step 1: get this version next to the workbench

Work in the workbench's root folder, with nothing uncommitted. Make a branch for the update, named the
way the workbench names them (for example `claude/update-workbench-kit`). Then put the kit in
`scratch/`, which git ignores:

```text
git clone <link the owner gave you> scratch/workbench-kit
```

No git access to that address? On its web page, choose **Code**, then **Download ZIP**, for this
version, and the same on the **Tags** page for the version the workbench has. Unzip both into
`scratch/`, rename the new one's folder to `workbench-kit`, and add `--old-kit scratch/<the older one>`
to each `update.py` command below.

Run the workbench's own tests once now (step 6 has the command), so that a failure later is known to
be new.

## Step 2: see what is different

```text
<python> scratch/workbench-kit/bootstrap/update.py
```

It changes nothing. It prints the workbench's version, the numbered changes since, and one line for
each file:

| It says | Meaning |
|---|---|
| `add`, `replace` | New, or still exactly as the old kit had it. Safe to write. |
| `merge` | The owner changed the file too, in another place. Both changes fit together. |
| `by hand` | The owner changed the same lines, or a change here could not be undone with git. The line says which. You write this one yourself, in step 5. |
| `remove` | Dropped from the kit and never changed here. |
| `left` | Not in this workbench any more, or dropped from the kit and changed here. Left alone. |
| `same` | Already there. |

**If it says to move the workbench first, do that before anything else**, with the owner, following
`scratch/workbench-kit/docs/where-it-lives.md`. An older workbench does not have the check that guide
uses, so run the kit's: `<python> scratch/workbench-kit/system/location.py`. The copy brings the new
branch and the kit in `scratch/` along: go on with step 2 in the new place. Step 4 refuses to write
anything until then.

**If it says to ask the owner first**, the check could not read something it needed. Ask whether
OneDrive or another service syncs this folder. If they are sure nothing does, add
`--owner-says-not-synced` in step 4, which refuses without it. If they are not sure, move the workbench.

## Step 3: tell the owner, and ask

Read the entries in `CHANGES.md` for the versions it listed. Then tell the owner in plain words: one
line for each change, with what it would do for them and whether you suggest taking it. Say which of
their rule files (`AGENTS.md`, the doctrine) would change. Ask which changes they want.

## Step 4: write what is safe

```text
<python> scratch/workbench-kit/bootstrap/update.py --apply
```

Read `git status` and `git diff` afterwards. For a change the owner did not want, put its files back
(`git restore <file>`, or delete a new one). Where one file carries several changes, take out only the
lines of the one they did not want.

## Step 5: do the rest of each change

For each change the owner took:

1. Write its `by hand` files. The report prints the command that shows what the kit changed in each.
   Keep the owner's wording and add what is new, or take the kit's text where the owner prefers it.
2. Do what its entry says under **In your workbench**. Files alone are not the whole change.

## Step 6: check

```text
<python> -m unittest discover -s system/tests
```

All tests must pass. New tests can fail on something the workbench already had, such as a rule file
that is too long: the message says what to do. Fix the cause, never the test.

## Step 7: record it and finish

1. Add a line at the end of `docs/setup-record.md`, under the heading `## Kit updates` (add the heading
   if it is missing, as it is in a workbench from 0.1.0). The next update starts from this line, so keep
   its form:

   ```text
   - YYYY-MM-DD: updated to kit version X.Y.Z. Left out: <change numbers and why, or nothing>.
   ```

2. Run step 2 again. It must now say there is nothing to update.
3. Commit everything on the branch with the workbench's own trailers, and finish the way its
   `AGENTS.md` says: a pull request, or a summary for the owner. Merging waits for their yes.
4. Delete `scratch/workbench-kit`.

## If something goes wrong

- **"does not hold v0.1.0"**: the clone was shallow. Delete it and clone again without `--depth`.
- **"not a whole copy"**, or files that differ and are not in `CHANGES.md`: a copy of the kit is
  incomplete or was changed. Windows can refuse a long file name while unzipping, for example. Delete it
  and get it again, nearer the top of the drive if that was the cause.
- **"uncommitted changes" or "is on main"**: commit the work in progress, and make the branch.
- **To start over**: `git restore .`, delete the files listed as `add`, and run step 4 again. Nothing
  outside the branch was touched.
