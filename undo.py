#!/usr/bin/env python3
# git-undo-wizard — single-file, zero-deps Git undo helper
# License: MIT

import os, sys, subprocess, shutil
from pathlib import Path

ROOT = Path(os.getcwd())

# --------------- util ---------------
def run(cmd, cwd=None):
    """Return (rc, out) for a command."""
    try:
        out = subprocess.check_output(cmd, cwd=cwd or ROOT, stderr=subprocess.STDOUT)
        return 0, out.decode(errors="replace")
    except subprocess.CalledProcessError as e:
        return e.returncode, e.output.decode(errors="replace")

def git(*args):
    return run(["git", *args])

def is_git_repo():
    return (ROOT / ".git").exists()

def color(s, code):
    if "--no-color" in sys.argv or not sys.stdout.isatty():
        return s
    return f"\033[{code}m{s}\033[0m"

BOLD   = lambda s: color(s, "1")
GREEN  = lambda s: color(s, "32")
YELLOW = lambda s: color(s, "33")
RED    = lambda s: color(s, "31")
CYAN   = lambda s: color(s, "36")

def prompt_run(cmd, auto_yes=False):
    print("About to run:\n  " + BOLD(cmd))
    if auto_yes:
        ok = True
    else:
        ans = input("Proceed? [y/N] ").strip().lower()
        ok = ans == "y"
    if not ok:
        print(YELLOW("Skipped."))
        return 0
    rc, out = run(cmd.split())
    print(out, end="")
    if rc == 0:
        print(GREEN("✓ Done."))
    else:
        print(RED(f"✗ Failed with code {rc}"))
    return rc

def head_commit():
    rc, out = git("rev-parse", "HEAD")
    return out.strip() if rc == 0 else None

def last_commit_is_merge():
    rc, out = git("rev-list", "--parents", "-n", "1", "HEAD")
    if rc != 0: return False
    parts = out.strip().split()
    return len(parts) > 2  # commit + >=2 parents

def working_changes():
    rc, out = git("status", "--porcelain")
    if rc != 0: return []
    return [line.strip() for line in out.splitlines() if line.strip()]

def staged_changes():
    rc, out = git("diff", "--cached", "--name-only")
    if rc != 0: return []
    return [l.strip() for l in out.splitlines() if l.strip()]

def reflog():
    rc, out = git("reflog", "--date=relative", "--pretty=%h %cr %gs")
    return out.strip().splitlines() if rc == 0 else []

# --------------- actions ---------------
def undo_last(mode, auto_yes):
    if mode not in ("soft", "mixed", "hard"):
        print(RED("Invalid mode; use soft|mixed|hard")); return 1
    cmd = {
        "soft": "git reset --soft HEAD~1",
        "mixed": "git reset --mixed HEAD~1",
        "hard": "git reset --hard HEAD~1"
    }[mode]
    print(CYAN(f"Undo last commit ({mode})."))
    if mode == "hard":
        print(RED("This discards your working tree changes related to the last commit."))
    return prompt_run(cmd, auto_yes)

def unstage_all(auto_yes):
    print(CYAN("Unstage all changes (keep working tree)."))
    return prompt_run("git restore --staged .", auto_yes)

def restore_path(path, auto_yes):
    if not Path(path).exists():
        print(YELLOW("Path does not exist in working tree; will still restore from HEAD if tracked."))
    print(CYAN(f"Restore from HEAD: {path}"))
    return prompt_run(f"git restore --source=HEAD -- {path}", auto_yes)

def show_reflog():
    rows = reflog()
    if not rows:
        print(RED("No reflog entries or not a git repo."))
        return 1
    print(BOLD("Reflog (most recent first):"))
    for i, r in enumerate(rows[:50]):
        print(f"{i:>2}: {r}")
    return 0

def resurrect_branch(auto_yes):
    rows = reflog()
    if not rows:
        print(RED("No reflog entries or not a git repo."))
        return 1
    print(BOLD("Pick a reflog entry to resurrect branch from (checkout detached then create branch):"))
    for i, r in enumerate(rows[:30]):
        print(f"{i:>2}: {r}")
    try:
        idx = int(input("Index to checkout (or -1 to cancel): ").strip())
    except ValueError:
        print(YELLOW("Cancelled.")); return 0
    if idx < 0 or idx >= len(rows):
        print(YELLOW("Cancelled.")); return 0

    # extract short SHA (first token)
    sha = rows[idx].split()[0]
    print(CYAN(f"Checkout {sha} (detached) and create a new branch."))
    rc = prompt_run(f"git checkout {sha}", auto_yes)
    if rc != 0: return rc
    name = input("New branch name: ").strip()
    if not name:
        print(YELLOW("No name provided. Leaving you on detached HEAD.")); return 0
    return prompt_run(f"git switch -c {name}", auto_yes)

def revert_merge(auto_yes):
    if not last_commit_is_merge():
        print(YELLOW("HEAD is not a merge commit. Pick a merge commit SHA to revert."))
    sha = input("Merge commit SHA to revert (empty for HEAD): ").strip() or "HEAD"
    print(CYAN(f"Revert merge {sha} (no-commit, you may need to resolve conflicts)."))
    return prompt_run(f"git revert -m 1 {sha}", auto_yes)

def amend_msg(msg, auto_yes):
    if not msg:
        print(RED("--amend-msg requires text")); return 1
    print(CYAN("Amend last commit message."))
    return prompt_run(f'git commit --amend -m "{msg}"', auto_yes)

def squash_last(n, auto_yes):
    try:
        n = int(n)
    except:
        print(RED("--squash expects an integer N")); return 1
    if n < 2:
        print(YELLOW("Nothing to squash; N should be ≥ 2.")); return 1
    print(CYAN(f"Squash last {n} commits into one (interactive rebase)."))
    print("Tip: In the editor, mark the first as 'pick' and others as 'squash' or 'fixup'.")
    return prompt_run(f"git rebase -i HEAD~{n}", auto_yes)

# --------------- detection ---------------
def smart_menu(auto_yes):
    if not is_git_repo():
        print(RED("Not a Git repository (no .git directory).")); return 1

    changes = working_changes()
    staged = staged_changes()
    head = head_commit()

    print(BOLD("Detected state:"))
    print(f"  HEAD: {head or 'unknown'}")
    print(f"  Staged changes: {len(staged)}")
    print(f"  Working changes: {len(changes)}")
    print(f"  HEAD is merge commit: {last_commit_is_merge()}")

    options = []
    # heuristics
    if head:
        options.append(("Undo last commit (soft, keep staged)", lambda: undo_last("soft", auto_yes)))
        options.append(("Undo last commit (mixed, unstage)", lambda: undo_last("mixed", auto_yes)))
        options.append(("Undo last commit (hard, discard)", lambda: undo_last("hard", auto_yes)))
    if staged:
        options.append(("Unstage everything (keep changes)", lambda: unstage_all(auto_yes)))
    if changes:
        options.append(("Restore a path from HEAD", lambda: restore_path(input("Path to restore: ").strip(), auto_yes)))
    options.append(("Show reflog entries", lambda: show_reflog()))
    options.append(("Resurrect a deleted branch", lambda: resurrect_branch(auto_yes)))
    if last_commit_is_merge():
        options.append(("Revert the last merge commit", lambda: revert_merge(auto_yes)))
    options.append(("Amend last commit message", lambda: amend_msg(input("New message: ").strip(), auto_yes)))
    options.append(("Squash last N commits", lambda: squash_last(input("N: ").strip(), auto_yes)))
    options.append(("Exit", lambda: 0))

    print("\n" + BOLD("What do you want to do?"))
    for i, (label, _) in enumerate(options):
        print(f"  {i}) {label}")

    try:
        choice = int(input("\nSelect [0-{}]: ".format(len(options)-1)).strip())
    except:
        print(YELLOW("No selection. Exiting.")); return 0

    if 0 <= choice < len(options):
        return options[choice][1]()
    else:
        print(YELLOW("Invalid choice.")); return 1

# --------------- cli ---------------
def main():
    import argparse
    p = argparse.ArgumentParser(description="git-undo-wizard — safe, exact Git undo commands")
    p.add_argument("--yes", action="store_true", help="auto-confirm execution (non-interactive)")
    p.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    p.add_argument("--undo-last", choices=["soft","mixed","hard"], help="undo last commit in chosen mode")
    p.add_argument("--unstage-all", action="store_true", help="unstage everything (keep working tree)")
    p.add_argument("--restore", metavar="PATH", help="restore a path from HEAD")
    p.add_argument("--reflog", action="store_true", help="show reflog")
    p.add_argument("--resurrect", action="store_true", help="resurrect a deleted branch from reflog")
    p.add_argument("--revert-merge", action="store_true", help="revert a merge commit (prompts for SHA)")
    p.add_argument("--amend-msg", metavar="TEXT", help="amend last commit message")
    p.add_argument("--squash", metavar="N", help="squash last N commits via interactive rebase")
    args = p.parse_args()

    if not is_git_repo():
        print(RED("Not a Git repository (no .git directory).")); return 1

    # direct actions
    if args.undo_last:
        return undo_last(args.undo_last, args.yes)
    if args.unstage_all:
        return unstage_all(args.yes)
    if args.restore:
        return restore_path(args.restore, args.yes)
    if args.reflog:
        return show_reflog()
    if args.resurrect:
        return resurrect_branch(args.yes)
    if args.revert_merge:
        return revert_merge(args.yes)
    if args.amend_msg is not None:
        return amend_msg(args.amend_msg, args.yes)
    if args.squash:
        return squash_last(args.squash, args.yes)

    # default: interactive detection menu
    return smart_menu(args.yes)

if __name__ == "__main__":
    sys.exit(main())
