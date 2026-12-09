### Security

- A regression test pins that reading `needs_list` (worker-written questions) makes a Chat turn untrusted, so Autonomous mode asks before acting on it; the fix itself shipped with t937 (t977).
