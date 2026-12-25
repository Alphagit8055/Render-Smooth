# Security Policy

## Supported versions

Only the latest release receives security fixes. Please update before reporting an issue that may
already be fixed.

| Version | Supported |
| --- | --- |
| Latest release | Yes |
| Older releases | No |

## Reporting a vulnerability

Please **do not** open a public issue for a security problem.

Report it privately through GitHub: go to the repository's **Security** tab and choose
**Report a vulnerability**. If that is not available, contact the maintainer on Telegram at
[@Alpha0NemesiSS](https://t.me/Alpha0NemesiSS).

Include:

- the version or commit you tested
- steps to reproduce, and what the impact is
- anything that shows the behaviour (logs with personal details removed)

You can expect an acknowledgement within a few days. Fixes are released as soon as they are tested.

## Scope

In scope:

- any way the app changes system settings without a backup, or cannot undo a change
- any code path that injects code into, hooks, or reads or writes memory or files of another process
- any way the app reaches anti-cheat or protected processes
- privilege escalation or unsafe handling of the Administrator prompt
- code execution through the web UI bridge or the local web server

Out of scope: problems that need an attacker who already has administrator access to the PC, and
issues in Windows, WebView2, GameLoop, MuMu, or PresentMon themselves (please report those to their
vendors).
