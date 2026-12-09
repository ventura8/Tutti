### Added

- The autopilot fails an orphaned run (its process gone, no report, older than `autopilot.orphan_minutes`, default 120) with reason `orphaned` instead of holding its slot for hours, and releases the device leases taken for its task (t969).
