# Public release security gate

The repository must remain private until the owner approves publication. A passing build or a clean current tree is not a history audit.

## Local, read-only inventory

From the canonical checkout, fetch every advertised branch and tag without switching, merging or resetting the working tree:

```sh
git fetch origin '+refs/heads/*:refs/remotes/origin/*' --tags
git rev-parse --is-shallow-repository
git for-each-ref --format='%(refname)' refs/remotes/origin refs/tags
```

If shallow, fetch with --unshallow before scanning. Install Gitleaks from its official distribution (https://github.com/gitleaks/gitleaks) using a trusted platform package or verified build. Run from the repository root:

```sh
umask 077
mkdir -p security-reports
gitleaks git --log-opts="--all --full-history -m" --redact=100 --report-format=json --report-path=security-reports/history.json .
```

Review scanner exit status, findings and errors locally. Treat findings as sensitive, even when redacted. Never upload raw reports. Scan untracked developer files separately with a trusted scanner if needed. Git patch scanning does not establish that binary archives, release assets, LFS objects, old workflow logs or inaccessible refs are clean. Review these separately, including admin distribution archives. Inspect any archives in an isolated environment without executing their contents. Do not exclude findings simply because they are historical.

## Credential response and publication

- Rotate or revoke known exposed database credentials before publication. Coordinate the replacement with every dependent service, verify readiness, then revoke the old credential. Never put credentials in commands recorded in history, commit messages or logs.
- Verify storage permissions, Firebase API restrictions and deployed rules, authorization boundaries and the search quota. Firebase client configuration is not equivalent to a private service account key.
- Review all branches, tags, releases, pull requests, Actions logs/artifacts and administrative archives. A .gitignore update cannot remove already tracked files or old history.
- Keep admin assets, production credentials, signing material and private operational records outside any public repository. Obtain explicit approval before branch deletion, history rewriting or visibility changes.
- Require owner review and restrict production deployment credentials before accepting outside contributions. Do not grant untrusted pull requests production secrets.
- Complete licensing and third-party provenance review separately.

Reference: https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository

This document is a release gate, not a certification that the repository is clean.
