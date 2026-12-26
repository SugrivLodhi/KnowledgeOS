# 0006. Short-lived JWT access tokens + rotating refresh cookie

* Status: Accepted
* Date: 2026-12-25

## Context
The SPA-style frontend calls the API, through a same-origin rewrite, with streaming requests. We
want stateless request auth, the ability to revoke, and no token in `localStorage`.

## Decision
* **Access token**: an HS256 JWT that lives 15 minutes and is held only in memory by the client.
* **Refresh token**: random, 14 days, stored **hashed**, sent as an httpOnly, SameSite=Lax cookie
  (`kos_refresh`, Secure in production) scoped to `/api/v1/auth`. It rotates on every use.
* **Reuse detection**: presenting an already-rotated token revokes its whole token family.
* **CSRF on refresh and logout**: double-submit, with the `kos_csrf` cookie echoed in the
  `X-CSRF-Token` header.
* Passwords use Argon2id.
* The client deduplicates concurrent refreshes (single flight).

## Alternatives considered
* **Server sessions only**: simple revocation, but every request needs a store lookup, and a
  separate scheme would still be needed for streaming.
* **Long-lived JWT in localStorage**: exposed to XSS and cannot be revoked.
* **An external IdP** (Auth0, Keycloak): a good future path for SSO/SAML, but out of scope for v1.

## Consequences
* A stolen access token is useful for at most 15 minutes. A stolen refresh token is caught on reuse.
* Logging out everywhere means revoking every refresh family.
* SSO can be added later as another way to issue the same tokens.

## References

* [RFC 7519: JSON Web Token](https://datatracker.ietf.org/doc/html/rfc7519)
* [RFC 9700: OAuth 2.0 Security Best Current Practice (refresh token rotation and reuse detection)](https://datatracker.ietf.org/doc/html/rfc9700)
* [OWASP: JSON Web Token cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_for_Java_Cheat_Sheet.html)
* [OWASP: password storage cheat sheet (Argon2id)](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
* [OWASP: CSRF prevention cheat sheet (double-submit cookie)](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
* [PyJWT documentation](https://pyjwt.readthedocs.io/)
