### Fixed

- A repository-key step that fails on a machine now says the machine's own error (for example `ssh-keygen: command not found`) and its exit code; the deploy-key test uses a fake `ssh-keygen`, so it passes on hosts without openssh-client (t968).
