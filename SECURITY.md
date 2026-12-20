# Security Policy

## Supported Versions

Security fixes are provided for the latest commit on the `main` branch.

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, use **GitHub Private Vulnerability Reporting** under the repository's **Security → Advisories** tab (`Report a vulnerability`).

Please include:
- A clear description of the vulnerability and potential impact
- Steps to reproduce or a minimal proof of concept
- Any suggested mitigation or fix, if known

## Security Hardening Notes

- In Streamable HTTP mode, `compose.yaml` binds `127.0.0.1:8080` by default (`MCP_BIND_HOST=127.0.0.1`).
- Whenever binding beyond localhost, set a strong `MCP_API_KEY` (enforced via constant-time Bearer token comparison) and terminate TLS in front of the service.
- Both containers run as a non-root user (`uid=10001`).
