# Changelog

Versions follow [Semantic Versioning](https://semver.org). The version is written in
`atcgs/__init__.py`, `pyproject.toml`, `pixi.toml`, `spec/contracts.toml` and the user
documents; `tests/unit/test_version.py` keeps them equal. Up to 1.13.2-alpha the history is in the
commit subjects (`cgs-<version> ...`).

## 2.0.0

atCGS becomes class-first, with one Python API that its command line mirrors. **The command
line breaks** (a MAJOR): the old spellings below are refused with a one-line pointer to the new
form, and nothing is executed. Registers, UniversalKeys, pins and `.cgs` files written by 1.x
are read unchanged: no frozen byte moved (`atCGS/glyph/v1`, the register lines, the
UniversalKey layout, the pin, `spec/contracts.toml`).

| 1.x | 2.0.0 |
|---|---|
| `cgs OPX`, `cgs DEV`, `cgs USR` | `cgs <LAYER> transition` |
| `cgs PUB` | `cgs PUB answer` |
| `cgs <LAYER> .omniscience`, `.cgitsync` | `cgs <LAYER> mount omniscience`, `mount cgitsync` |
| `cgs <LAYER> request OUT REPO ROLE ...` | `cgs <LAYER> request keys OUT REPO ROLE ...` |
| `cgs <LAYER> request --register P=R ... [--name N] OUT.toml` | `cgs <LAYER> request register OUT.toml P=R ... [--name N]` |
| `cgs <LAYER> generate-ukey [--tree P] [--out F] [--plan]` | `cgs <LAYER> ukey regenerate [same options]` |
| `cgs <LAYER> generate-ukey --from PATH`, `cgs OPX init --from PATH` | `cgs <LAYER> ukey adopt PATH` |

Unchanged: `env show|check`, `user-credential`, `intake`, `onboard LIST --plan`, `enrol`,
`admit`, `revoke`, `publish`, `login TWIN [op ...]`, `--version`, and the delegated cgitsync
operations (`status`, `view-tree`, `bootstrap`, `initialise`, `env`, `release`), now generated
from ComplexGitSync's own parser. `--help`, `-h` and `--version` are no longer delegated: argparse
gives help at every level, and `--version` is the root option.

- **Python API.** `atcgs.Gate(layer, *, env=None, prompter=None, github=None)` has one method
  per command-line action, returns the dict the command prints, and documents its exceptions.
  A login or a password never crosses it: an injected `Prompter` asks them.
- **Command line.** Built with `argparse` from `Gate.ACTIONS` and `Gate.ALLOWED`, and checked
  against the CLI grammar by `tests/unit/test_cli_grammar.py` and against `Gate` by
  `tests/unit/test_api_mirror.py`. New root option `--quiet`.
- **Class-first modules.** `commands.py` is removed; `Workspace`, `AccessDesk`, `Login`,
  `CredentialReport`, `UkeyRecovery`, `OwnerInit`, `Onboarding`, `Intake`, `GitHub`, `Pin`,
  `UniversalKey`, `Register`, `Grant`, `State` and the others replace the module functions;
  every module has `__all__`. `pixi run check-oo` keeps the five lists empty.
- **Logging.** Standard `logging`, handlers set by `cli.py` alone, on stderr at `INFO`;
  `--quiet` drops `INFO` and keeps warnings, errors and the `atcgs.audit` events. No secret is
  ever logged (S1, S2).
- **Tests.** `tests/unit/` and `tests/integration/`; `pixi run test` runs both, new
  `pixi run test-unit` and `pixi run test-integration`.

## 1.14.1

- **Dev tooling moved.** `contract_check.py` leaves `scripts/` for the private `.dev` mount
  (`.agent/.local/.dev/scripts/`), next to `bump_version.py`; `pixi run contract-inspect` and
  the tests follow it. New `pixi run agentic` (`--help` lists the owner commands, `--check`
  compares them with the orders in `CLAUDE.md`), run by `check-spectree`.
- **Agent layer.** Follows the shared patterns of 2026-12-02: the owner commands
  `transfer ticket`, `write DevPlanTicket` and `plan`, the rule that nobody writes outside the
  Operating Space, and commit messages without apostrophe, double quote, backtick or `$`.
  `update agent` now also finds a shared mount that was cloned afresh and is newer than the
  local level. No change under `atcgs/`.

## 1.14.0

atCGS leaves the alpha line: it is on `HT-BETA`, in plain SemVer. This release breaks the
alpha interface (the owner chose a MINOR for it); every later break is a MAJOR.

- **Package.** New `pyproject.toml`: the distribution `atcgs`, with the console script `cgs`.
  `pixi run cgs` runs `python -m atcgs`. ComplexGitSync comes from git on `HT-BETA`, declared
  once in `pyproject.toml` and pinned by `pixi.lock`; new task `pixi run cgitsync`.
- **One environment.** `@cgs/pixi.toml` and `scripts/cgs.py` are removed: atCGS always runs
  the pinned ComplexGitSync, never the `./ComplexGitSync` checkout of the workspace.
- **Workspace.** `.config/cgs-dev-beta.cgs` replaces `examples/cgs-alpha.cgs`: project `cgs`
  on `HT-BETA`, ComplexGitSync mounted read-only on `HT-BETA`, and the agentic layer of
  ComplexGitSync (`.agent/`), as sshKeyGen and adminSys. `pixi run cgs OPX init` installs it.
  `POEX.cgs` is removed. `CLAUDE.md` and `AGENT.md` at the root link into `.agent/.local/.claude/`.
- **Branch.** `CGS-ALPHA` → `HT-BETA` everywhere: `OPX init` refuses an atCGS behind
  `origin/HT-BETA`, the MOLONARI gates (`examples/molo_*.cgs`) mount `.atcgs` on `HT-BETA`,
  the TUTOS clone `HT-BETA`, the master register is on `ComplexGitSync_cgs_HT-BETA`. A
  workspace whose memory is still on `ComplexGitSync_cgs_CGS-ALPHA` is a retired branch: it is
  never the master. What to do: `git checkout HT-BETA && git pull` in your atCGS clone.
- **GLYPH → UniversalKey**, as genkey (sshKeyGen) 1.0.0, so the two tools share one file
  again. The file is `~/.cgs/.ukey/<uid>.ukey` (`ATCGS_UKEYS` moves the folder); the verb is
  `generate-ukey` (was `generate-glyph`); the JSON key is `ukey`; the modules are `atcgs.ukey`
  and `atcgs.ukeygen`. The bytes are unchanged (`atCGS/glyph/v1`, `CGSG`): a file written by
  1.13.2-alpha opens as it is. The first command that needs it moves an existing
  `~/.cgs/.glyph/<uid>.glyph` (or `$ATCGS_GLYPHS/<uid>.glyph`) to the new place, once, and
  says so. A file sealed by genkey opens in atCGS (`tests/fixtures/genkey-0.4.3.ukey`).
- **Documentation checked automatically.** `bump-version` writes every version mention,
  `pyproject.toml` included. New `tests/test_docs.py`: a verb, a login operation, a module, a
  script or a `.cgs` file that REFERENCE.md does not name fails the suite. New task
  `pixi run check-spectree` (development Operating Space only): every spec reachable from
  `CLAUDE.md`, every rule cited in the digest.
- **Development.** `pixi run bump-version` now runs the private script of the development
  Operating Space (`.agent/.local/.dev`), so a plain clone or a gate cannot cut a release. The
  planning tickets left the public repository (`local/` removed) for the private
  `.agent/.local/.dev/DevTickets/`.
- README: an *LLM assistance* section; status beta.
