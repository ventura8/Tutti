# Dependency updates and vulnerability reports

`tutti/depbots.py` turns the dependency bots' pull requests and the repositories' vulnerability reports into autopilot
tasks, for every repo under `autopilot.repos`. It reads through the `gh` login already on the machine; Tutti holds no
token of its own and never prints one.

## What is read

A code-scanning 404 reporting “no analysis found” counts as zero reports. Other read errors appear in security status.

| Source | How it is published | How Tutti reads it |
| --- | --- | --- |
| GitHub Dependabot updates | pull requests by `dependabot[bot]` on `dependabot/...` branches | `gh pr list` |
| Cursor's dependency agent (Anybump, cloud agents) | pull requests by `cursor[bot]` on `cursor/...` branches | `gh pr list`, kept when the title or branch reads as a bump, upgrade, CVE or security fix (`depbots.bots[].match`) |
| GitHub Dependabot alerts | the repository's Security tab | `gh api repos/<o>/<r>/dependabot/alerts` |
| Code scanning (CodeQL and others) | the Security tab | `gh api repos/<o>/<r>/code-scanning/alerts` |
| Cursor Security Review / Bugbot | review comments by `cursor[bot]`; there is no alerts API | `gh api repos/<o>/<r>/pulls/<n>/comments` for the open pull requests only (current comments, at most 30 pull requests), kept when the comment reads as a security finding; the severity is only a leading label |
| Greptile | review comments by `greptile-apps[bot]` (the dashboard's own Security Review API/MCP and webhooks require a Greptile API key or public webhook endpoint) | the same comments, same filter |

The repo's GitHub name is `autopilot.repos.<name>.github`, else its `origin` remote. Bots and scanners are config
(`depbots.bots`, `depbots.scanners`: name, authors, branch prefixes, a title regex), so another bot is a config entry.
The author must match even when a branch prefix matches.

## What becomes a task

- A major, grouped or failing bump: one task, `Dependency update: <title> (#n)`. Its note tells the worker to bring the
  bot's branch in (`git fetch origin <branch> && git diff HEAD...FETCH_HEAD | git apply --3way --index`), run the
  check and fix what breaks (code, lockfile, override, pin). The result lands by the repo's `land` policy and review;
  the bot closes its own pull request once the bump is on the base.
- Green patch and minor bumps: one task per repo, `Land the open patch and minor dependency bumps`, listing them all.
- Reports: deduped per package (Dependabot), rule and file (code scanning) or file and first line (Cursor, Greptile),
  ranked critical, high, medium, low, queued worst first as `Fix <severity> vulnerability: <title>`.
- A queued task whose pull request closed or whose alert GitHub marked fixed is dropped by itself, only by a read that
  started after it was queued, and only when the
  source that made it was read in full: an unreadable or capped source (403, a bad answer, 500+ open pull requests,
  more than 30 open pull requests or a full page of comments) keeps its tasks. Reports are ranked worst first (`rank`). GitHub closes a
  Dependabot or code-scanning alert when the fix reaches the default branch.

The autopilot reads every `depbots.every_minutes` (default 360) while it is on; `tutti security scan` reads now and
`tutti security` prints the last read. The dashboard's **Dependencies and security** card shows the counts, the worst
severity, the top reports, the bot pull requests and links to each repo's pull requests and Security tab.

## What needs the owner

- Dependabot alerts off, or `gh` without the `security_events` scope: the card names the repo and links
  `https://github.com/<o>/<r>/settings/security_analysis`, or says to run `gh auth refresh -s security_events`.
- Code scanning not set up is not an error; the Security tab link leads to its setup.
- Cursor's and Greptile's reviews appear only where their GitHub apps are installed on the repository.

## Dashboard reports: Cursor and Greptile

Research into whether Cursor (Bugbot, Security Review, vulnerability scans dashboard) and Greptile expose an API, webhook,
export or email digest that `tutti/depbots.py` can ingest directly:

- **Cursor (Bugbot and Security Review):**
  - **Alerts / findings API:** None. Cursor's Admin API covers team usage and billing metrics, not Bugbot or Security Review
    findings.
  - **Webhooks:** Cursor's webhooks (`X-Webhook-Signature`, `X-Webhook-Event: statusChange`) notify on Cloud Agent lifecycle
    events, not security or Bugbot findings.
  - **Export / email digest:** No native findings export (SARIF/JSON/CSV) or email digest is offered; dashboard findings are
    surfaced in the web UI, optional Slack notifications and GitHub pull request review comments.
  - **Decision:** Keep reading Cursor findings from open pull request review comments (`cursor[bot]`) through `gh`.
- **Greptile (Security Review):**
  - **Dashboard & export:** `app.greptile.com` (`Security -> Overview`) lists open findings by severity (P0/P1/P2) with
    manual dashboard export, and no email digest for automated ingestion.
  - **API / MCP & webhooks:** Greptile exposes an authenticated API/MCP interface (supporting security-finding filters) and
    Pro-tier webhooks (`whsec_` signing secrets). Both require an organization-scoped Greptile API key or a public HTTPS
    webhook receiver.
  - **Decision:** Keep reading Greptile findings from open pull request review comments (`greptile-apps[bot]`) through `gh`,
    because Tutti holds no third-party API tokens of its own and does not require a public webhook endpoint. If an owner later
    wants dashboard-only findings beyond open pull requests, that would require an explicit opt-in credentialed adapter.
## Dependabot auto-merge policy

`dependabot.auto_merge` controls which Dependabot pull requests Tutti automation (`tutti/fill.py`, `tutti/selfimprove.py`)
may auto-merge: `patch`, `minor` (default), or `none`.

- Major-version bumps are always refused unless the pull request carries the `owner-approved` label.
- When `dependabot.auto_merge` is `patch`, minor and major bumps wait for `owner-approved`; when `none`, every Dependabot
  pull request waits for `owner-approved`.
- Whenever Tutti refuses to auto-merge a Dependabot pull request under this policy, it leaves the pull request open and
  posts a comment stating that it waits for the owner.
