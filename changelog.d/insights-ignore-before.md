### Changed

- Insights, self-improvement and AI assist skip events older than `telemetry.ignore_before` (default: when #4268 stopped
  the test suite's fake crashes leaking into telemetry); the report says how many it ignored. The file is untouched (t975).
