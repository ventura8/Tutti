### Fixed

- The dashboard's probe round no longer crashes with ConfigError while the config file is broken by an edit (t255): it
  keeps the last good config and the page says why, as an edit seen between rounds already did.
