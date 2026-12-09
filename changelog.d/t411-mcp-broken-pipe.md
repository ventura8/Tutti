### Fixed

- `tutti mcp` over stdio stops cleanly when its client closes the pipe mid-reply, instead of crashing with a `BrokenPipeError` (t411).
