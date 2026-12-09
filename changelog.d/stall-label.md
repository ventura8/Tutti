### Changed

- Telemetry report: "Stall causes" is now "Stalled waits by kind": `grep` or `run` is the kind of wait whose job went quiet,
  not a fault, so self-improvement no longer files tasks to fix a wait kind (t863).
