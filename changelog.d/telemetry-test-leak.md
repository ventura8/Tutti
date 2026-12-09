### Fixed

- Telemetry: a command run with a broken config recorded under the real home even when its caller gave another HOME, so the
  test suite's fake crashes filed "tutti X fails" tasks (t334, t818, t870).
