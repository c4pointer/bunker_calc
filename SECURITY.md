# Security

## Supported versions

Only the [latest release](https://github.com/c4pointer/bunker_calc/releases/latest)
gets fixes.

## Report a vulnerability

Please do not open a public issue. Use
[Report a vulnerability](https://github.com/c4pointer/bunker_calc/security/advisories/new)
on GitHub, only the maintainer can read it. Without a GitHub account write to
the email address at the end of the [Readme](Readme.md#developer).

Describe what an attacker can do, the version of the app, and the steps or the
file that show it. You will get an answer as soon as possible, and credit in the
release notes if you want it.

Of special interest are:

- imported files (tables, workbooks, vessels, old databases) that crash the app,
  exhaust its memory or change data they should not;
- anything that lets the app accept an update from someone else;
- the build and release workflow.

A wrong calculation is a bug, not a vulnerability: please open an issue.
