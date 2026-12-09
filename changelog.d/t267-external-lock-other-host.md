### Fixed

- A device run no longer fails or hangs when `devices.<d>.external_lock` names a path whose folder is not on the device's machine (a path written for another host): the lock is skipped with a note naming the fix, the command runs, and the refresh loop never creates the file (t267).
