# Notes for agents working on CCS

## Versioning: every shipped change bumps the version

- `VERSION.txt` is the one place the version is written. `/health`, the
  `X-CCS-Version` header, the machines page, the start-up log line
  ("ccsweb X.Y.Z starting ...") and the package metadata all read it
  (`backend/ccsweb/version.py`). `frontend/package.json` mirrors it, and
  `backend/tests/test_version.py` fails if the two differ.
- Every change that ships (gets rolled out to a machine) bumps the version, in
  the same commit or the last commit before the rollout. Use semver:
  - patch (0.6.0 -> 0.6.1) for fixes and performance work that changes no behaviour
    someone relies on;
  - minor (0.6.1 -> 0.7.0) for features or behaviour changes;
  - major stays 0 until the owner says otherwise.
- Add the entry to `CHANGELOG.md` (Keep a Changelog) under a dated
  `## [X.Y.Z] - YYYY-MM-DD` heading, update the link references at the bottom,
  and leave an empty `## [Unreleased]` above it. Work that has not shipped yet
  goes under `[Unreleased]`.
- Tag the release commit with an annotated tag, `git tag -a vX.Y.Z -m "CCS X.Y.Z"`,
  and push the branch and the tag.
- Commit messages carry no AI attribution lines.
