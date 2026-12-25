# Contributing to Operation JARVIS

This repository contains an experimental, Windows-first local AI runtime and an academic security gateway. Feedback on a clean installation, reproducibility, or a policy behavior is especially valuable.

## Start with a small task

- Report a missing dependency or a setup step that assumes the maintainer's workstation.
- Report a reproducible bug in the deterministic demo, using only the supplied synthetic fixtures.
- Improve the setup documentation or add a regression test for a clearly described expected policy decision.

Read the [README](README.md) and [threat model](docs/THREAT_MODEL.md) first. Do not run experiments against personal files, shared services or systems you do not own.

## Reporting bugs

Open an [issue](https://github.com/greekgodakshay-cmyk/operation_jarvis/issues/new) with:

- Commit SHA, operating system and Python version.
- Whether you used the offline demo or a live local model.
- Exact steps, expected behavior and actual behavior.
- Sanitized error output or test summary (PASS, FAIL, SKIPPED).

Never include credentials, tokens, private database records, personal memory or unsanitized logs. For a security vulnerability, follow [SECURITY.md](SECURITY.md).

## Proposed changes

Keep changes small and explain what they fix. Run the relevant demo checks if your environment is ready and report the exact results, including skipped checks. If you cannot run them, state that clearly. Avoid introducing dependencies on absolute workstation paths, personal files or credentials.

Selected original runtime modules are covered by the scoped [Apache 2.0 license](LICENSE). Check the exact scope before proposing or redistributing code; contributions must be yours to submit under the applicable terms. The independently licensed commercial skill and third-party components retain their own terms. Documentation feedback and issue reports are welcome.
