### Fixed

- `tutti run` no longer crashes with FileNotFoundError when its run folder was removed (t257): the exit code file
  makes its folder, a missing log reads as empty, and a missing report says where the log is and to rerun the task.
