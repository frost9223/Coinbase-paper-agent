# Security Policy

## Coinbase Paper Agent — North Signal AI Analytics

We take the security and privacy of our users, contributors,
and application seriously. We encourage responsible reporting
of potential security vulnerabilities.

## Scope

This security policy covers:

- Paper trading simulations and backtesting
- User authentication and account recovery
- Portfolio storage and synchronization
- API integrations and market data handling
- Database security and user privacy
- AI analytics and research features
- Subscription and payment integrations
- Application configuration and dependencies

## Reporting a Vulnerability

Please report suspected security vulnerabilities privately
through GitHub Security Advisories.

[Report a vulnerability privately](https://github.com/frost9223/Coinbase-paper-agent/security/advisories/new)

Do not disclose sensitive security information through public
issues, pull requests, discussions, or comments.

If private reporting is unavailable, open a GitHub issue
requesting a private security contact without including
any vulnerability details.

## What to Include in Your Report

Please provide the following information where available:

- A description of the security concern
- The affected feature, page, or component
- The affected version or commit
- What you observed and the expected behavior
- The potential impact on users or the application
- Relevant screenshots with sensitive information removed

Never include passwords, API keys, private keys, authentication
tokens, recovery codes, or personal financial information.

## Responsible Disclosure

We ask security researchers and contributors to:

- Respect user privacy and confidentiality.
- Use local environments and disposable test accounts.
- Use simulated funds and synthetic test data.
- Avoid disrupting application availability.
- Never access or modify another user's information.
- Never execute real financial transactions during testing.
- Allow reasonable time for investigation and remediation
  before publicly disclosing a vulnerability.

This policy does not authorize testing of third-party services
or production systems without explicit permission.

## Credential and Data Protection

Contributors must never commit or publicly disclose:

- Coinbase API credentials
- Database connection strings
- Supabase secret keys
- OpenAI API keys
- Stripe secret keys
- Environment files containing secrets
- Authentication tokens or session cookies
- Private user information or portfolio backups

If you discover exposed credentials, report their location
privately without sharing the credential values.

## Paper Trading Safety

The paper trading simulator is intended for education,
research, strategy development, and simulated trading.

- Simulated trades must remain separate from real-money trades.
- Testing must never require real funds.
- Simulated performance does not guarantee future results.
- The application does not provide financial advice.
- Contributors must preserve existing trading safeguards.

## Security Updates

Security-related changes should receive priority based on
their severity, potential impact, and risk to users.

Users are encouraged to keep their installations and
dependencies up to date.

## Third-Party Services

Coinbase Paper Agent may integrate with external services.

Security concerns involving third-party platforms should
also be reported through their respective official security
reporting channels.

## Acknowledgments

We appreciate responsible security researchers, developers,
and community members who help improve the security and
reliability of Coinbase Paper Agent.

Thank you for helping keep our community safe.
