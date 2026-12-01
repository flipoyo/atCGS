# Changelog

Versions follow [Semantic Versioning](https://semver.org). The version is written in
`atcgs/__init__.py`, `pyproject.toml`, `pixi.toml`, `spec/contracts.toml` and the user
documents; `tests/test_version.py` keeps them equal. Up to 1.13.2-alpha the history is in the
commit subjects (`cgs-<version> ...`).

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
