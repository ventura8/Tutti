### Fixed

- A failed `tutti dispatch build` now gives the last line of the build's own log as its reason (for example MSBuild's `MSB1003: Specify a project or solution file`), not just `exit 1`, so a build pointed at the wrong folder is visible on the dispatch card (t450).
