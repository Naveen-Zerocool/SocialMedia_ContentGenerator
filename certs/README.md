# Extra trusted certificates (optional)

Put PEM certificates (`*.crt`) here to make the Docker image trust them, both
while building and while the app runs.

Use this when antivirus HTTPS scanning (for example Avast Web Shield) or a
company proxy replaces website certificates with its own; otherwise `pip`
and calls to the Claude API fail with `CERTIFICATE_VERIFY_FAILED`.

Only add certificates your computer already trusts. `*.crt` files here are
git-ignored because they are specific to your machine.
