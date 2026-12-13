# @cgs — PRIME CGS entry point

The `@cgs` name is simultaneously a **Pixi task** and a **Python decorator**.
Its `OpFrontier` accepts exactly four case-sensitive System Layer selectors,
`PRIME CGS = {OPX, DEV, USR, PUB}`. Raw `cgitsync` verbs are **not** top-level
`@cgs` commands: they are reachable only behind an authorized `OPX`/`DEV`
selector, then passed unchanged to `ComplexGitSync.cli.main`, which routes
mutating operations via `RoutedClient -> Op`.

Inner version: `1.14.1` (SemVer 2.0.0). Its single source is `atcgs.__version__`;
`@cgs --version` prints it. The alpha line (`CGS-ALPHA`, `X.Y.Z-alpha`) ended at 1.13.2-alpha:
since then atCGS is on `HT-BETA`, in plain SemVer. This file keeps its name.

**Build name.** The project is `CGS`; its build is the executable in the Pixi
environment, named `cgs` (`@cgs` and `cgitsync` are two names for that one
build). The name is lower-case(project), or `build-name` when set, in
`pixi.toml` `[tool.cgs]`. Commit subjects are `<build-name>-<version>`:
`atcgs.commit_subject()`. The Python distribution is `atcgs` (`pyproject.toml`), whose
console script is `cgs`.

**Pixi only.** `@cgs` and the scripts refuse to start outside this repository's
Pixi environment (`PIXI_PROJECT_ROOT`, exit `2`). `pixi.toml` keeps the pinned
ComplexGitSync's channels, platforms, Python and tools, and `ruff.toml` its lint
rules, so `@cgs` and `cgitsync` share one environment. Every command is a task:
`cgs`, `cgitsync`, `test`, `lint`, `contract-inspect`, `identity-demo`, `local-remote`,
`deploy-keys`, and, in the development Operating Space only, `bump-version` and `check-spectree`.

```bash
pixi install
pixi run cgs --help
pixi run cgs --version    # ComplexGraphSync 1.14.1 (local, no cgitsync)
pixi run cgs OPX transition   # emits .gts OPX DEV .cgs (evidence: unverified)
pixi run cgs DEV transition   # emits .cgs DEV USR .toml
pixi run cgs USR transition   # emits .toml USR PUB .omniscience
pixi run cgs PUB answer       # read-only PUBLIC answer: .poe {.omniscience, .cgs, *G}
pixi run cgs USR mount omniscience   # resolve the PUBLIC mount
# Stateful operations need an explicit owner grant (OPX and/or DEV):
ATCGS_AUTHORIZE=OPX pixi run cgs OPX bootstrap example.cgs
ATCGS_AUTHORIZE=DEV pixi run cgs DEV status
ATCGS_AUTHORIZE=DEV pixi run cgs DEV release freeze "ALPHA release" --dry-run
ATCGS_AUTHORIZE=OPX,DEV pixi run cgs DEV mount cgitsync   # resolve the PRIVATE mount
ATCGS_AUTHORIZE=DEV pixi run cgs DEV env check --cgs .config/cgs-dev-beta.cgs
# Identity and access (REFERENCE.md § 6); logins and passwords are asked, never passed:
pixi run identity-demo                      # the whole flow on throwaway data
pixi run local-remote                       # the same against a local sshd: DEV pushes, USR only fetches
# The register is .cgitsync/.memory/.register (identity.jsonl + access.jsonl); ATCGS_REGISTER overrides it.
ATCGS_AUTHORIZE=OPX pixi run cgs OPX init                  # prints the key to pin, then enrols OPX
pixi run cgs DEV request req.json github:flipoyo/atCGS DEV  # new ssh key, sealed in your UniversalKey
ATCGS_AUTHORIZE=OPX pixi run cgs OPX admit req.json        # enrol + grant
pixi run cgs DEV login cgs                                 # cgs.cgs + the DEV keys in a private agent
pixi run test
pixi run lint
```

Exit codes: `0` success, `1` a tool failed (`gh`, `git` or `cgitsync`; one line,
no traceback), `2` rejected request (unknown selector, raw verb,
override such as `level=PUBLIC`), `3` unauthorized (missing grant, or `USR`/`PUB`
asking for `.cgitsync`).

## Selectors

| Selector | Alone (`transition`; `answer` for PUB) | With a command |
| --- | --- | --- |
| `OPX` | emit `.gts OPX DEV .cgs` | authorized `cgitsync` operation, or `mount cgitsync`/`mount omniscience` |
| `DEV` | emit `.cgs DEV USR .toml` | authorized `cgitsync` operation, or `mount cgitsync`/`mount omniscience` |
| `USR` | emit `.toml USR PUB .omniscience` | `mount omniscience` only |
| `PUB` | PUBLIC answer (terminal layer) | `mount omniscience` only |

- Exactly three edges exist; `PUB` is terminal. Skipped, reversed or invented
  edges are refused by `OpFrontier.emit`.
- `ATCGS_AUTHORIZE` is operator configuration, never read from the request
  arguments. It may grant only `OPX` and/or `DEV`; `USR` cannot be elevated
  and is always denied `.cgitsync`.
- `PUB` never imports ComplexGitSync, needs no `cgitsync` bootstrap and never
  mutates a GitRepo.
- Emitted transitions and mount views report `evidence: unverified`, or
  `unavailable` when no PUBLIC mount is configured. No independent
  `.omniscience` verifier exists yet, so nothing is ever reported `verified`.

## The environment feature

`cgitsync env show|check` reaches cgitsync through OpFrontier like any other
verb (`OPX`/`DEV`, with `ATCGS_AUTHORIZE`). `.config/cgs-dev-beta.cgs` declares the
`[environment]` (Python from `pixi.toml`, Git, Pixi, manifests `pixi.toml` and `pyproject.toml`,
`environment_root = "root"`), so the drift `env check` reports for @cgs is the
one cgitsync reports for itself. `tests/test_layers.py` keeps it in step.

## The workspace tree: .config/cgs-dev-beta.cgs

`.config/cgs-dev-beta.cgs` is the one tree the Owner installs, and the development Operating
Space of atCGS: project `cgs` on `HT-BETA`, with the agentic layout of ComplexGitSync (as
sshKeyGen and adminSys). There is no level branch (`opx`, `dev`, `usr`) and no level file: what a
DEV or a USR gets is the role template of `request register` (TUTO 1 C2). The name is not a
level file for ComplexGitSync, which reads `<project>-<xxx>.cgs` as branch `xxx` only for a
three-character `xxx`. There is no PUB install file any more: a plain clone of atCGS is one.

| Mount | Owner |
| --- | --- |
| `ComplexGitSync`: the tool, on `HT-BETA` | read-only |
| `.omniscience`: `github:flipoyo/omniscience`, the ledger, branch `cgs_HT-BETA` | writable |
| `.cgitsync/.memory`: `.register`, atCGS's master register (`ATCGS_REGISTER` overrides it), branch `ComplexGitSync_cgs_HT-BETA` | writable |
| `.agent/.distant`: `.ticketing`, `DevSpec`, `DocSpec` | read-only |
| `.agent/.local`: `.dev`, `.localSpec`, `.claude`, branch `cgs_HT-BETA` | writable |

```bash
pixi run cgitsync bootstrap .config/cgs-dev-beta.cgs cgs
```

The Operating Space reads `.omniscience` and `.cgitsync`. `.cgitsync` is not a
mount: it is cgitsync's own directory, which no tree mounts ComplexGitSync into.
The tree mounts ComplexGitSync at `./ComplexGitSync` instead, read-only: atCGS runs the
ComplexGitSync its `pixi.lock` pins, never this checkout.
`.omniscience` holds the ledger at the tree's root, the way the gate holds the
register in a GX4G Operating Space. The mount points are separate Git
repositories, listed in `.gitignore` with `.cgitsync/`.

## @cgs mounts

`@cgs` mounts are **unrelated** to `@cgitsync` GitTree/Memory mounts. The
PRIVATE mount is `.cgitsync` (formerly `.computo`). They are declared in an operator TOML file
named by `ATCGS_MOUNTS`:

```toml
[[mount]]
name = ".omniscience"         # PUBLIC, must be read-only
repository = "github:<owner>/<public-repo>"
ref = "main"
commit = "<full 40- or 64-hex commit id>"
policy = "PUBLIC"

[[mount]]
name = ".cgitsync"             # PRIVATE, OPX/DEV with ATCGS_AUTHORIZE only
repository = "github:<owner>/<private-repo>"
ref = "main"
commit = "<full commit id>"
policy = "PRIVATE"
writable = true
```

Refused: any name other than `.omniscience`/`.cgitsync`, a policy that differs
from the frozen binding, a writable PUBLIC mount, a ref not pinned to a full
commit, local paths, `file:`/`ssh:` URLs, path traversal, unknown fields,
duplicate names and one GitRepo backing both PUBLIC and PRIVATE. Error
messages name the mount, never the repository. The PUBLIC view exposes only
`repository`, `commit` and `evidence`.

## Limits

- `@cgs` does **not** create or verify Merkle roots, `.gts` proofs or PoE, and
  does not fetch GitRepos: mount resolution is declarative.
- It does **not** implement CGS-BETA, GX4G or `*G` requestability.
- PRIME G is `{NAME, NODE, EDGE, OP*}`. ComplexGitSync's existing `Op` remains authoritative.
- `cgitsync release freeze` tags `<project-name>-<version>`, where the version
  comes from the **target GitTree root's** `pixi.toml`, not `atCGS/pixi.toml`.
  `--force-tag` is an existing ComplexGitSync override, never set by the adapter.
- The dependency is ComplexGitSync on `HT-BETA`, declared once in `pyproject.toml`; the
  committed `pixi.lock` pins its commit, so no branch update silently replaces its
  invariants. `pixi update complexgitsync` moves the pin, on purpose.
- Test `release freeze` in a disposable GitTree before permitting pushes to a
  production project. Even an accepted request can still fail safely inside
  `cgitsync` because of workspace/integrity/permission guards.
- This is a **breaking `@cgs` API change** (raw verbs → selectors) for `@cgs`
  callers only; ComplexGitSync state requires no migration.
