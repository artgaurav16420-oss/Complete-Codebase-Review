# ADR-010: Credential-Name Filter Is a Word Rule

## Status

Accepted (unreleased; current release is v2.4.0)

## Context

The installer copies the skill into every detected agent config directory. A
checkout used to develop the skill can hold local credential stores, and
copying them would put a copy of a key or a token into each tool's skills
directory. The filter that keeps them out started as a list of whole names
(`.env`, `.secret`, `.credentials`) and an exact suffix list.

That rule misses the variants that actually exist in a checkout:

| Name | Kept by whole-name matching | Is a credential store |
|---|---|---|
| `credentials.yaml` | yes | yes |
| `.envrc.local` | yes | yes |
| `prod.env`, `staging.env` | yes | yes |
| `prod.env.local` | yes | yes |
| `aws-credentials.json` | yes | yes |
| `db-secrets.yaml` | yes | yes |
| `id_rsa_work` | yes | yes (private key) |

Extending the list is a losing game: each new name is a variation on the same
word, and a reviewer can only check a list they can read in one place.

## Decision

The filter is about the **words a file is named after**, not the whole name.
`_is_credential_name` lower-cases the name, splits it on `.`, `_` and `-`, and
drops a leading dot, then:

1. rejects a name that starts with a private-key prefix (`id_rsa`,
   `id_dsa`, `id_ecdsa`, `id_ed25519`) — the marker is at the front and the
   rest is a qualifier;
2. rejects a name that ends with a key-store suffix (`.pem`, `.key`, `.p12`,
   `.pfx`, `.keystore`, `.jks`);
3. rejects a name that carries a credential **word** whole: `env`, `envrc`,
   `direnv`, `netrc`, `npmrc`, `pypirc`, `htpasswd`, `credential`,
   `credentials`, `secret`, `secrets`.

Splitting into words is what makes the rule safe in both directions:
`aws-credentials.json` carries `credentials` and is rejected, while
`environment.py` carries `environment` (not `env`) and `secretary.md` carries
`secretary` (not `secret`), so both are kept. The environment extension is
covered wherever it sits: `prod.env` carries it as the extension, and
`prod.env.local` carries it as a token before the local-override suffix.

What is left out is reported after the copy
(`excluded (credential-like): <path>`), so an unexpected exclusion is visible
rather than silent.

## Consequences

- A new credential convention is usually a new sentence in
  `_CREDENTIAL_WORDS`, not a new special case.
- The rule errs toward exclusion. A documentation file whose name carries
  `env` as a whole word (`env-config.yaml`) is left out of the installed tree;
  that costs a file the agents do not need, while the opposite mistake copies
  a key.
- Tests pin both directions: the names that must match and the near-misses
  that must not.
- Directories are handled separately by `_SKILL_EXCLUDED` (`.aws`, `.ssh`,
  `.gnupg`, ...), because a whole credential directory is excluded on sight.
