### Fixed

- Insights' slowest commands leave out the ones that wait or serve by design (`wait`, `dashboard`, `mcp`, `tunnel`,
  `quiet wait`), so `tutti wait run` lasting as long as its run no longer files a latency task (t883).
