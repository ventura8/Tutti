### Changed

- Telemetry: a config error records its cause (`reason`: not_found, yaml_missing, not_mapping, hosts_and_machines,
  invalid), so failures of commands that could not load the config can be traced (t971).
