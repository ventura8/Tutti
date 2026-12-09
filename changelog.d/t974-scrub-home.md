### Fixed

- Telemetry scrubbing removes your home folder wherever it is (for example `/tmp/hcm-home` in a container), plus the home at start and the account's home, not only paths under `/home/<user>` (t974).
