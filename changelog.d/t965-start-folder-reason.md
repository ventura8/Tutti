### Fixed

- The autopilot names a start folder that is not a git work tree instead of "the run ended without a report": a local
  start stays queued with the reason on the task and an `autopilot.not_started` telemetry count, and a remote run's
  refusal is environment (not counted, never parks). Each failed attempt's telemetry has a `reason` code (t965; folds
  t871 and t875).
