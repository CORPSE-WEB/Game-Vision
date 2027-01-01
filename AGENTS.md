# Game Vision development instructions

These instructions apply to the entire repository in every future Codex session. Follow this workflow for **every development task, bug fix, feature addition and UI modification**. A task is incomplete until the local installed application has been successfully updated and verified.

Never overwrite existing user data or interrupt active gameplay without permission. Inspect the checkout, active development branch, remote, local installation and running sessions before changing anything. Preserve uncommitted user work. Keep credentials, personal data, models, recordings, backups and private learning files out of Git.

## Mandatory completion workflow

1. Run automated tests and the live application tests relevant to the change. Use the repository checks, including `./quality.sh`, and test controls only in single-player, private or explicitly permitted environments. Distinguish simulated tests from actual gameplay.
2. Diagnose and resolve introduced regressions. Repeat the affected checks and the complete test suite after corrections.
3. Back up the existing local Game Vision installation, launcher and application data before installing. Verify the backup and retain a rollback option.
4. Preserve all AI models, learning data, checkpoints, game profiles and user settings. Verify existing data by checksum and keep private copies local.
5. Update the installed application with the existing verified `./reinstall-game-vision.sh` script. Respect its session lock. Use `GV_KEEP_BACKUPS=1` to retain recovery copies.
6. Compare the installed entry point and application modules with the tested checkout, accounting for the installer’s managed-file header. Check installed imports and verify that preserved data is intact.
7. Launch the updated application through the existing desktop shortcut and confirm that it opens the expected version successfully. Use an isolated test display when appropriate.
8. Update the application version and changelog when appropriate, along with affected documentation. If a change affects installed code, repeat verification and installation for that final source.
9. Review the diff and staged files for unintended changes and private data. Commit the completed changes with descriptive messages.
10. Push the verified commits to the active GitHub development branch. Do not force-push.
11. Update the existing pull request with the changes, actual test evidence and limitations. Do not automatically merge into `main`.
12. Report installation and launcher verification, test results, commit hash, branch, pull request and remaining issues.

## Failure handling

If testing or installation fails, diagnose the failure, correct it and rerun verification. Restore the last working installation from its verified backup if necessary. Keep user data intact and obtain permission before any operation that would overwrite user data or interrupt gameplay. If a required step is blocked, report the blocker and incomplete steps explicitly. Never claim an unverified installation or a failed check as complete.
