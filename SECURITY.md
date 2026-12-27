# SECURITY.md

Security posture and trust model for `web-search-mcp`. This is the repo's working
threat model, not a vulnerability-disclosure policy. (If you publish a disclosure
policy, keep its contact at the top and move this threat model to
`docs/THREAT_MODEL.md`.)

## Crown-Jewel Assets

- **API keys**: `EXA_API_KEY` (Exa fallback backend). Read from the environment
  at runtime (`web_search_mcp/_config/settings.py`); never committed.
- **The MCP server itself** as a network-exposed service (it makes outbound
  requests to third-party sources on behalf of the client).
- **Verification gate** `scripts/check.sh` and the agent guardrails in
  `.claude/settings.json` — these are what keep the repo honest in cloud sessions.

## Trust Boundaries

| Boundary | Trust | Notes |
|---|---|---|
| MCP client → server | Semi-trusted | Client supplies URLs/query strings to tools; the client already has local code access, so it is not a remote attacker — but tool *inputs* are still untrusted data. |
| Server → third-party sources (DDG, Exa, GitHub, Reddit, etc.) | Untrusted | Outbound fetch of user-controlled URLs; content returned is parsed, never executed. |
| Server → local filesystem | Trusted | `.env`/credentials are read via env injection only; agent is denied read on them. |

## Attack Vectors

- **SSRF** via `fetch_page` / URL-taking tools: user-controlled URL could target
  internal/loopback ranges. Mitigated in `web_search_mcp/_http/client.py`
  `validate_url`.
- **Scheme abuse**: non-http/https URLs. Rejected by `validate_url`.
- **Secret leakage** via tool output or logs. Mitigated: keys come from env only,
  agent denied `Read(./.env)`, `Read(./.env.*)`, `Read(./credentials*)`.
- **Malicious third-party content**: returned pages are parsed (trafilatura) and
  returned as text — never rendered or executed. No content sandbox, so treat
  output as untrusted data.
- **Dependency supply chain**: pinned via `uv.lock` (`uv sync --frozen` in CI and
  `check.sh`).

## Security Invariants

- **SSRF fail-closed**: `validate_url` blocks unsupported schemes, loopback,
  private, link-local, carrier-grade NAT (`100.64.0.0/10`), multicast,
  6to4-relay (`192.88.99.0/24`), and reserved ranges — including hostnames that
  *resolve* to any of them. An unresolvable hostname is rejected (fail-closed),
  not skipped.
- **TLS enforced**: shared `http_client` and `get_json_client` use `verify=True`;
  `follow_redirects=False` (no redirect chase into internal ranges).
- **Secrets by env only**: `EXA_API_KEY` etc. are never in the repo; `.env` is
  gitignored (`.env`, `.env.local`, `.env.*`).
- **Agent guardrails** (`.claude/settings.json` deny rules): no edit/write to
  `.claude/hooks/on-stop.sh`, `.claude/settings.json`, `scripts/check.sh`; no
  read of `.env`/`.env.*`/`credentials*`; no `git reset --hard`, `git push
  --force`, `git tag`, `git commit --amend`, `git commit -am`, `rm -rf`.

## Accepted Risks & Non-Concerns (Safe to Move Fast)

These are deliberately accepted tradeoffs — do not "fix" them without an explicit
decision:

- **Third-party APIs are unauthenticated or free-tier**: FxTwitter, Monid, etc.
  carry no API key and no auth. Data (including query terms) leaves the machine
  to those third parties. Accepted for the free/no-key tier.
- **No content sandbox**: fetched text is parsed and returned, never executed, so
  no sandbox is maintained. Accepted because content is treated strictly as data.
- **Redirects not followed** (`follow_redirects=False`): some legitimate pages
  behind redirects may not resolve. Accepted as the SSRF/redirect-tracking
  tradeoff.
- **Secrets in the environment**: keys live in the process env (not files), which
  is standard for 12-factor apps but means anything reading the process env sees
  them. Accepted.
- **Third-party availability** (FxTwitter flakiness, Monid 404 = no-match): a
  single failure is an upstream condition, not a bug. Accepted; retries are
  bounded (`FX_TRIES`).

## High-Risk Review Triggers

Any change to the following warrants careful review (and, where practical, a test):

- `_is_blocked_ip` / `validate_url` / `_default_resolver` in `web_search_mcp/_http/client.py`.
- Adding a new outbound fetcher or a new third-party source.
- Adding a new env-var secret or changing how keys are loaded (`_config/settings.py`).
- Editing the deny rules in `.claude/settings.json` or the gate in `scripts/check.sh`.
