# SECURITY

- JWT authentication with environment-backed secret.
- Server-side RBAC and role checks.
- Account status rechecked on authenticated requests.
- Audit logging for major clinical/admin actions.
- Development credentials are explicitly marked and must not be used in production.
- Production startup rejects a missing `VITALX_SECRET_KEY`.
- External integrations are adapter boundaries and should be authenticated and network-restricted when deployed.

This package is not a security certification. Conduct organization-specific penetration testing, threat modeling, backup/restore testing and privacy/legal review before real deployment.
