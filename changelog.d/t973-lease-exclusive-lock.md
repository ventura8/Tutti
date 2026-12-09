### Fixed

- Two requesters can no longer both get a device's lease (t973). The lease lock was `mkdir`, which is not exclusive
  under uutils coreutils (Ubuntu's default `mkdir` since 25.10: it checks, then creates): on a WSL machine the race test
  double-granted 2 times in 30, and bare `mkdir` races 541 in 1000. The lock is now a file bash creates with noclobber
  (`O_EXCL`); a lock directory left by an older Tutti is cleared as stale after a minute. The waitlist page test now
  says plainly when node is not installed instead of failing with FileNotFoundError.
