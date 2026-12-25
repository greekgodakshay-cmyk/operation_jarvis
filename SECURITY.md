# Security policy

Operation JARVIS is a research and academic prototype. The deterministic demo gateway is a narrower test surface than the full desktop assistant. Do not assume its application-level sandbox provides operating-system isolation or production-grade protection.

## Safe evaluation

- Keep testing on an authorized machine with synthetic, disposable data.
- Use the loopback-only demo and its supplied fixtures.
- Inspect policy decisions and approval diffs independently of model explanations.
- Do not expose the demo server to the public internet or connect it to private accounts for security testing.

The [threat model](docs/THREAT_MODEL.md) documents the intended controls and assumptions. The [README](README.md) distinguishes the custom test suite from the full AgentDojo benchmark.

## Reporting a vulnerability

If GitHub's private vulnerability reporting is available, use the repository's [Security tab](https://github.com/greekgodakshay-cmyk/operation_jarvis/security). If it is unavailable, open a minimal issue requesting a private reporting channel, without exploit details or sensitive information.

Include the affected revision, environment, minimal synthetic reproduction, expected and observed security behavior, and potential impact. Redact all secrets, personal data and local paths. Do not test against third-party systems without authorization.

No security response-time or supported-version guarantee is currently published.
