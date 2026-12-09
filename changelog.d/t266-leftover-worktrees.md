### Fixed

- Old run worktrees with changes no longer pile up (t266): the clean-up of `tutti-run-*` worktrees untouched for 14 days
  now also removes one with changes, after saving them, untracked files included, as
  `<state>/worktree-leftovers/<name>.patch` (`git apply` restores them); a worktree whose patch cannot be written is left.
