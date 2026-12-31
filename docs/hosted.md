---
title: "Share the MCP server with a team over HTTP"
description: "Run one shared Aetheris instance over MCP streamable HTTP: installation, configuration, bearer token or OAuth authentication, and limits."
---

# Hosted mode

`aetheris serve --http` runs the same seven tools over MCP streamable HTTP, so one instance can serve several people or machines. A hosted server never reads a disk: your assistant sends the contents of the files it wants checked.

Use the [stdio server](installation.md) on your own machine. Run hosted mode only when you operate a shared instance behind a reverse proxy.

## Install

Install the package with the `hosted` extra, which adds the Sentry SDK for error reporting. The HTTP server itself comes with the `mcp` dependency.

```bash
pip install "adryserage-aetheris[hosted]"
aetheris serve --http
```

Or build the Docker image from a checkout of the repository:

```bash
docker build -t aetheris-hosted .
docker run --env-file aetheris.env -p 8080:8080 aetheris-hosted
```

The image runs `aetheris serve --http` as an unprivileged user (UID 10001) and listens on port 8080. It includes `curl` for container health checks.

## Configuration

The server reads its configuration from environment variables when it starts. A missing or invalid variable stops it with exit code 2 and a message that names the variable, never its value.

| Variable | Required | Meaning |
| --- | --- | --- |
| `AETHERIS_PUBLIC_URL` | yes | Public URL of the server as clients see it, such as `https://mcp.example.com/aetheris`. It must use `https`, except on `localhost` or `127.0.0.1`, and have no query or fragment. |
| `AETHERIS_ALLOWED_HOSTS` | yes | Comma-separated host names accepted in the `Host` and `Origin` headers, such as `mcp.example.com,localhost`. |
| `MCP_TOKEN` | yes | Service key, at least 32 characters. A request that sends it as its bearer token is accepted. |
| `OAUTH_ISSUER` | yes | Origin of the OAuth authorization server, such as `https://mcp.example.com`. Same URL rules as `AETHERIS_PUBLIC_URL`. |
| `PORT` | no | Port to listen on. Default: `8080`. |
| `SENTRY_DSN` | no | Turns on error reporting to Sentry or a compatible service. Off when unset. |
| `SENTRY_ENVIRONMENT` | no | Environment name sent with errors. Default: `production`. |
| `SOURCE_COMMIT` | no | Release name sent with errors, such as the deployed commit. |

The path of `AETHERIS_PUBLIC_URL` (`/aetheris` in the example) is removed from incoming requests. The server answers the same routes whether your proxy keeps that prefix or strips it.

## Routes

| Route | Authentication | Response |
| --- | --- | --- |
| `GET /health` | none | `{"status": "ok"}`, for health checks. |
| `GET /.well-known/oauth-protected-resource` | none | Protected resource metadata ([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)) |
| `GET /.well-known/oauth-protected-resource/mcp` | none | The same metadata |
| `/mcp` | bearer token | The MCP endpoint, stateless, with JSON responses |

The metadata names `<base>/mcp` as the resource and `OAUTH_ISSUER` as the only authorization server.

## Authentication

Every request to `/mcp` needs an `Authorization: Bearer <token>` header. The server accepts the token in two cases:

- It equals `MCP_TOKEN`. The comparison takes constant time.
- The authorization server confirms an active session for it. The server calls `GET <OAUTH_ISSUER>/api/auth/mcp/get-session` with the token and accepts a JSON answer that has a `userId` and no `accessTokenExpiresAt` in the past.

The answer is cached for 60 seconds under the SHA-256 hash of the token, so a revoked token can still pass for up to one minute. When the authorization server times out after 10 seconds or answers with a 5xx status, the request is refused and nothing is cached.

The session check does not say which account the token belongs to: any active session on the authorization server opens the hosted instance. Keep that server limited to the people who should use Aetheris.

A request without a valid token gets a 401 response with `WWW-Authenticate: Bearer resource_metadata="<base>/.well-known/oauth-protected-resource"` (plus `error="invalid_token"` when a token was sent), so an MCP client can discover where to sign in.

## Connecting a client

Give your client the public URL followed by `/mcp`. With the service key:

```bash
claude mcp add --transport http aetheris https://mcp.example.com/aetheris/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

Without the header, a client that supports OAuth finds the authorization server from the 401 response and opens the sign-in page.

## Tools in hosted mode

The seven tools keep their names, and the [review flow](review-flow.md) stays the same. Three tools take file contents instead of paths on disk:

| Tool | Hosted arguments | Difference from stdio |
| --- | --- | --- |
| `plan_review` | `files` (each with a `path` and, optionally, its `content`), `preset`, `agents` | No `scope`, `base` or `paths`: there is no git and no disk. Agents are chosen from the file names you send, and from the contents you include. |
| `run_checks` | `agent`, `files` (each with a `path` and its full `content`) | No `base`: every package of the files is checked. Checks run on the contents you send. For `dependency`, send `aetheris.toml` too if the project has a [licence policy](agents.md#licence-policy). |
| `check_reachability` | `package`, `version`, `ecosystem`, `files` (each with a `path` and its full `content`), `import_names` | No `base` or `root`. Only the files you send are searched: send every file that names the package, its manifest and its lockfile. |

`list_agents`, `get_rules`, `get_playbook` and `synthesize_report` take the same arguments as in [Tools](tools.md).

A path you send is only a label. It must be relative, with no `..`, no NUL byte and no drive letter. `run_checks` and `check_reachability` refuse the same path twice in one call; `plan_review` counts it once.

## Limits

- At most 100 files per call to `plan_review`, `run_checks` or `check_reachability`.
- At most 1 MiB per file. A file whose content looks binary is skipped.
- At most 4 MiB per request body. A larger request gets a 413 response.

Split a larger review into several `run_checks` calls.

## Request checks

- A `Host` header that is not in `AETHERIS_ALLOWED_HOSTS` gets a 421 response, which blocks DNS rebinding.
- A browser `Origin` header that is not in the list gets a 403 response.

## What the server keeps and logs

- Nothing you send is stored. Each request is handled on its own, and the file contents are dropped once the answer is sent.
- Logs never contain file contents or paths. For each `run_checks` call, the server logs the agent, the number of files, their total size and the duration. For `check_reachability`, it logs the same without the agent, and never the package. The access log is off.
- Error reports, when `SENTRY_DSN` is set, keep only the HTTP method and the URL without its query string. They carry no user, no breadcrumbs and no local variables, so the files you sent never reach them.
- In hosted mode, the only outgoing calls apart from the session check are those of the `osv_lookup`, `depsdev_lookup` and `scorecard_lookup` checks of the dependency agent and of `check_reachability`: package names, ecosystems, versions and advisory ids to the [OSV API](https://osv.dev), the names of the PHP packages to the [Packagist API](https://packagist.org/apidoc), CVE ids to the [EPSS API](https://www.first.org/epss/), the download of the [CISA KEV catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog), and the ecosystem, name and version of the npm and PyPI packages to the [deps.dev API](https://docs.deps.dev/api/v3/). `scorecard_lookup` sends the `owner/repo` name of the GitHub repositories that the direct ones declare to the [OpenSSF Scorecard API](https://scorecard.dev), `api.scorecard.dev`: send the lockfile, or the manifests of the whole workspace, so that it leaves out your private members. The content of `aetheris.toml` goes to no service. The public data on vulnerabilities (advisories, catalog, EPSS scores) is kept in memory for 24 hours; the packages you send, their repositories and what deps.dev says of them are not, and nothing is written to disk. `unverified_package`, which asks the npm and PyPI registries in local mode, does not run here: the server cannot see the settings of your private registries, and could send their names. When packages are outside the list of popular ones, `errors` says so. The VulnCheck KEV option is always off: the server ignores `VULNCHECK_API_TOKEN`, so that its token does not serve every user.
