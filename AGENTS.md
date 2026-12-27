# AGENTS.md

## Packaging and Offline Packages

- **Only package when the user explicitly requests packaging / offline packages / a release**
  (standard wheel, offline wheel, portable package, updating release artifacts). Do not package
  automatically when the user has not asked, even if you changed a skill, documentation or version
  number; after making changes, only report the changes and wait for the user to decide whether to
  package.
- When packaging (`scripts/build_offline_wheel.py` builds the standard/offline wheel,
  `scripts/build_portable.ps1` builds the portable package), **run it in the background** (for example
  with a tool background job such as `run_in_background`); do not block waiting in a single
  foreground call, since it may exceed the foreground timeout.
- Record the job id after starting, continue with independent work, and read the background output
  to confirm the result when it finishes; on failure, inspect the full log before retrying.
- After the build completes, verify that the new version artifacts in `dist/` and `release/` and the
  skill/docs inside the packages are in sync.
