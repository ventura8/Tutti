### Fixed

- The random-kill durability test no longer fails on a loaded machine: it waits for the writer's first whole write before the kills start, since a kill during the writer's start-up left no file to read; the atomic writer itself was not at fault (t972).
