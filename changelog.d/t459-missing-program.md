### Fixed

- A command that cannot find a program it starts (not installed, not on PATH) or a file it opens now says which one, why it stopped and the fix, and exits 127 or 1, instead of crashing with a FileNotFoundError traceback (t459).
