### Fixed

- The Codex usage reader says "closed without a rate limits response" also when the app-server exits before the
  first request is written, instead of a broken-pipe error (and a second one from closing its input); the test of
  that case covers both orders, so it no longer fails one run in many (t967).
