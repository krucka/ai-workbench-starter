# Where the workbench lives

**The rule:** the workbench, its clones and its worktrees sit on a local drive, in a folder nothing
syncs. Not in OneDrive, iCloud Drive, Dropbox, Google Drive or any other synced folder, and not in
Desktop, Documents or Pictures, which those services often take over.

A good place is a folder directly in your own user folder: `%USERPROFILE%\ai-workbench` on Windows,
`~/ai-workbench` on macOS and Linux. Check any folder before you use it (without one, it checks the
folder you are in):

```text
python system/location.py <folder>
```

## Why

A git repository is many small files that have to change together. A sync service copies them one at
a time, while git is still writing, and copies its own older versions back. Git's FAQ says not to
sync any part of a repository this way, because it can corrupt it: missing objects, changed files,
broken branches (<https://git-scm.com/docs/gitfaq>, "How do I sync a working tree across systems?").
A workbench set up inside OneDrive on a work computer failed for this reason.

It is easy to be in a synced folder without knowing. On Windows, a company can move Desktop, Documents
and Pictures into OneDrive with no question asked
(<https://learn.microsoft.com/en-us/sharepoint/redirect-known-folders>), and the folder still shows up
as "Documents".

## Moving a workbench out of a synced folder

The agent does this with the owner there; the owner makes the clicks in step 2.

1. Commit the work in progress on its branch. With a remote, push every branch.
2. The owner pauses syncing (OneDrive: its icon by the clock, then Pause syncing) and, on the
   workbench's folder, chooses "Always keep on this device", so every file is really on this computer.
3. Copy the whole folder to the new place. A fresh clone would leave behind what git does not track:
   private folders, `scratch/`, stashes and uncommitted work.
   - Windows: `robocopy "<old folder>" "<new folder>" /E`. Exit codes 0 to 7 mean it worked; 1 is
     the usual one.
   - macOS and Linux: `cp -a "<old folder>" "<new folder>"`. The new folder must not exist yet.
4. In the new folder, run `git fsck --full`, `git status` and `git branch -a`. The last two must match
   the old folder. Lines that say "dangling" are harmless. Any error means syncing already damaged the
   repository: with a remote, clone it fresh into another folder and bring over only the private
   folders and `scratch/`; without one, stop and show the owner.
5. If `git worktree list` shows worktrees, repair each one: `git worktree repair <its new path>`. Until
   then a copied worktree still writes to the **old** repository, and the check above says so for its
   folder. The command prints what it found wrong ("gitdir incorrect") and fixes it. Afterwards the list
   must show only new paths.
6. Fix what names the old folder: a hook in `.claude/settings.json`, `system/reflect/sibling_repos.json`,
   a personal `~/.claude/CLAUDE.md`, desktop shortcuts. Then the check above must find no synced folder.
7. The owner opens the agent in the new folder from now on. Rename the old one so nobody opens it out
   of habit. It may stay where it is, still synced, until the owner deletes it after some days of work
   in the new one.
8. Agree on a second copy (below). The synced folder may have been the only one.

## Keep a second copy

Outside a synced folder, nothing copies the workbench for you. In order of preference:

1. **A remote** (GitHub or a company git server). Agents push their branches as they go.
2. **A backup program** that keeps dated copies of the folder.
3. **A bundle**: one file that holds the whole history. Git writes it once and never changes it, so a
   synced folder or a network drive is a fine place for it, if the owner's data rules allow:

   ```text
   git bundle create "<synced folder>/ai-workbench.bundle" --all
   git bundle verify "<synced folder>/ai-workbench.bundle"
   ```

   `git clone "<synced folder>/ai-workbench.bundle" <new folder>` restores it. A bundle holds what was
   committed, so it leaves out uncommitted work and the private folders.
