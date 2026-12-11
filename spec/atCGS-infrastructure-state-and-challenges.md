# atCGS infrastructure state and challenges

Dec 11, 2026 · @flipoyo

## Next urgent steps: deploy HydrologicalTwin

atCGS deploys HydrologicalTwin first: HydrologicalTwinBetaSeries (HTBS) on a GATE of the infrastructure. MOLONARI was the design case. It proved identities, registers and sessions on 2026-11-05, but it is not the first deployment.

```mermaid
flowchart LR
  S1["1 · A real GATE<br/>asys apply on AlmaLinux 10"] --> S2["2 · HTBS gets its .atcgs gate<br/>OPX init HydrologicalTwinBetaSeries"]
  S4["4 · The twin operator's host level<br/>the sudo -iu question"] --> S2
  S2 --> S3["3 · cawaqs on GitLab<br/>keys outside GitHub"]
  S3 --> S5["5 · USRX proven on HTBS"]
  S3 --> S6["6 · ht-synthcase-1 bit for bit<br/>HTBS becomes ALIVE"]
  S6 --> S7["7 · Verify before publishing<br/>proofs, pinned gate release"]
```

- [ ] **1. Run a real GATE.** adminSys 0.3.0 has run on fakes only. Apply it on the AlmaLinux 10 server the RHEL layer was written from, declaring one TWIN for HTBS. *Done when* a second `asys apply` shows only `=` lines and the TWIN account, its private and public areas and its `.ukey` place exist. *In:* adminSys.
- [ ] **2. Give HTBS an atCGS gate.** `.config/htbs.cgs` mounts HTBS, cawaqs and `.memory`, and no `.atcgs`. `htbs-dev-beta.cgs` adds `.omniscience`, still with no `.atcgs`. Add the read-only `.atcgs` mount, as `examples/molo_*.cgs` do, then run `@cgs OPX init HydrologicalTwinBetaSeries`. *Done when* `@cgs OPX login HydrologicalTwinBetaSeries status` works on the GATE. *In:* HTBS and atCGS.
- [ ] **3. Reach cawaqs on GitLab.** HTBS cannot run without its forward model, `gitlab:cawaqs/cawaqs` (private, tag `cawaqs-4.4.3`). atCGS installs deploy keys on GitHub only: `ownerinit.deploy_keys` skips every repository that does not start with `github:`. Decide between GitLab deploy keys in atCGS and a documented manual key per grant. *Done when* a DEVX session clones cawaqs at its tag through the session agent. *In:* atCGS.
- [ ] **4. Settle the twin operator's host level.** A TWIN is installed as its own account with `sudo -iu <account>`, and only ORX has `sudo` (Scenarios, open question). *Done when* the GATE file or adminSys `docs/02` states what a twin OPX gets on the GATE. *In:* adminSys.
- [ ] **5. Prove USRX on HTBS.** No USR has logged in to a real twin yet. *Done when* a USRX on another host fetches, pulls and reads `status` of HTBS, and a push is refused. *In:* atCGS.
- [ ] **6. Resimulate ht-synthcase-1 bit for bit.** HTBS becomes ALIVE when its first twin is resimulated bit for bit from its invariant data and the compiled forward model (HTBS README). This is the acceptance test of the deployment. *In:* HTBS.
- [ ] **7. Verify before publishing.** Before any HTBS State is published or cited: route `verified` through ComplexGitSync's `InclusionProof` and `omniscience verify`, and tag atCGS releases with a release root so the gate HTBS mounts is pinned. *Done when* `omniscience verify` on an HTBS State answers through atCGS. *In:* atCGS and ComplexGitSync.

**Risk to fix or accept before admitting DEVX from outside the team.** A DEVX's `.memory` key opens the whole memory repository, which holds every twin's branch. Registers are signed, so a tampered one is refused, but other branches can be written (REFERENCE.md § 8).

**Not urgent for the first deployment.** With one GATE and one writer per memory branch, the papers' work can wait: ledger as a Merkle-DAG (paper 1), signed register merges (paper 3), range reconciliation (paper 4), Merkle Search Trees (paper 2). They become urgent when a second host writes the same memory branch or register.

## atCGS today and what finishing it requires

atCGS 1.14.1 on HT-BETA (commit `fed04a4`, 2026-12-02) is a working beta gate. It knows who you are, which profile you hold and which repositories you may touch. The next planned release is 2.0.0 (DevSpecConformity: classes, a Gate Python API mirrored by the CLI, logging, tests). What still separates it from a finished gate is the infrastructure layer the rest of this note describes.

**Built and tested** ([REFERENCE.md § 2](https://github.com/flipoyo/atCGS/blob/HT-BETA/TUTOS/operator/REFERENCE.md)):

- Identity: Argon2id of login and password gives an Ed25519 key; `UID = sha256(IDPUB)`.
- Signed, hash-chained journals `identity.jsonl` and `access.jsonl` in `.cgitsync/.memory/.register`.
- One OPX pinned in `spec/opx.toml`; global identities, grants local to each project register.
- UniversalKey: one ssh key per repository, sealed in 8 KiB, the same file sshKeyGen's `genkey` reads.
- Sessions: keys loaded into a private ssh-agent for one command, never `~/.ssh`.
- The four MOLONARI twins, the design case, each gated by a read-only `.atcgs` mount.

**Declared but not built** ([ALPHA.md](https://github.com/flipoyo/atCGS/blob/HT-BETA/ALPHA.md) *Limits*, REFERENCE.md § 8, `spec/`):

| # | Limit today | Why it is an infrastructure problem | Concept that answers it | Lands in |
| --- | --- | --- | --- | --- |
| 1 | atCGS does not create or verify Merkle roots, `.gts` proofs or PoE; nothing is ever reported `verified` | A gate that cannot check a State cannot vouch for it | Inclusion proofs (RFC 9162), `omniscience verify` | atCGS calls ComplexGitSync's verifiers |
| 2 | A DEV's `.memory` key opens the whole memory repository, which holds every twin's branch | Git write access is the trust boundary | Paper 3: signatures, not deploy keys, decide what is accepted | atCGS signs, ComplexGitSync checks on read |
| 3 | A commit's author is the machine's git identity, not the session's UID | Who wrote an object is not in the object | Paper 3: each object signed by its author's key | `LedgerEntry` carries a UID signature |
| 4 | After `OPX publish`, a twin must pull before `admit`; a register line the published copy lacks is refused | An admit depends on an enrol the twin may not hold yet | Paper 1: an entry names what it depends on by hash; a host that lacks it fetches it | Access entries cite their identity entry |
| 5 | The `.omniscience` projection is `identity.jsonl` only, with no hash record and no access chain head | The forest register cannot cite atCGS's journals | Register leaf (foundations); paper 3 | `.omniscience` gets the access chain head |
| 6 | No version tag: releases are identified by commit subject | Twins mount `.atcgs` on a branch, not on a verified release | `H_RELEASE`: pin by release root, as `PinVerifier` does for cawaqs | atCGS releases tagged with a release root |
| 7 | USR login is not proven on a real tree | What a USR host must hold is undefined | Host and placement per role (infrastructure model) | USR proven on Debian, RHEL, arm64 |
| 8 | `{TWIN, NODE, DATA, CMP}` is specification only (`PROPOSED`, `NOT_PUBLISHED`) | Physical hardware enters the universe only through verified States | Needs rows 1, 2 and 5 first | `.omniscience` publication |

One OPX stays a single authority on purpose. Enrolment must be unique, and paper 5 says uniqueness needs one authority.

### Profiles, and the three things called node

atCGS rests on two families of profiles, defined in full in Profiles:

- **Host profiles** ORX, DEV, USR (adminSys 0.3.0). Maintenance of the physical infrastructure: Unix groups `as-orx`, `as-dev`, `as-usr` and the file systems of a GATE, declared in the GATE's TOML file.
- **Operating Space profiles** OPX, DEVX, USRX, PUB (atCGS 1.14.1, which still writes DEV and USR). Active use of a twin: operate, develop, use, read, granted in the twin's signed register.

Neither family implies the other: ORX on a GATE gives no right in a twin, and OPX of a twin gives no root on a GATE.

Three different things are called a node in this infrastructure. This note keeps them apart:

| Term | Layer | What it is | Governed by | Example |
| --- | --- | --- | --- | --- |
| **Host** | Infrastructure, physical | A machine that holds part of the universe: a GATE, a workstation | Host profiles ORX, DEV, USR | The AlmaLinux 10 GATE; Debian, RHEL and arm64 machines |
| **PRIME G NODE** | Infrastructure, logical | The second part of `G = {NAME, NODE, EDGE, OP}`: the repositories of an Operating Space. NAME is the graph's name and its Merkle hash, EDGE the mounts between repositories, OP the operations carried on those edges | The codes of the Operating Space profiles | The repositories HydrologicalTwinBetaSeries and cawaqs in HTBS |
| **Domain NODE** | Scientific domain, physical | An identified physical object in `{TWIN, NODE, DATA, CMP}`: HARDWARE (a sensor, an instrument) or RIVERBED. Not a repository; it keeps its identity when the instrument changes | Publication rules: an allowlisted projection, private locations never exposed | `SENSOR-001` and `RIVERBED-001` in MOLONARI, the design case |

How each family reads them:

- **Host profiles act on Hosts.** They decide who maintains a machine, never what lives in a twin.
- **Operating Space profiles are codes over PRIME G.** Each code is a four-bit vector over NAME, NODE, EDGE and OP: a 1 marks a part the level exposes (`op_boundary.py`). OPX `0000` exposes nothing; DEVX `1000` exposes NAME; USRX `1100` exposes NAME and the repositories (NODE); PUB `1111` exposes all four.
- **A domain NODE has no profile of its own.** Whether a physical object becomes visible is a publication decision, taken after a verified State and an authenticated OPX request ([OPERATING\_SPACE\_TWIN\_NODE\_DATA\_CMP.md](https://github.com/flipoyo/atCGS/blob/HT-BETA/spec/OPERATING_SPACE_TWIN_NODE_DATA_CMP.md)).

ComplexGitSync's `op_levels.py` already calls a GX4G caller "a node" that "may be another machine": in this note, that is a Host.

- [ ] **Open question:** which physical objects are the domain NODEs of HydrologicalTwin is not declared yet. The ontology was written for MOLONARI.

**Finalisation path.**

```mermaid
flowchart LR
  A["A · 2.0.0 DevSpecConformity<br/>Gate API, classes, tests<br/>already planned"] --> B["B · Verify before saying verified<br/>CGS proofs, access chain head,<br/>tagged releases"]
  B --> C["C · Signatures as the trust boundary<br/>signed L0 entries and checkpoints<br/>papers 1 and 3"]
  C --> D["D · Hosts in the universe<br/>Host objects, placement per role<br/>USR on Debian, RHEL, arm64"]
  C --> E["E · Domain publication<br/>TWIN, NODE, DATA, CMP<br/>to .omniscience"]
  D --> E
```

1. **A — 2.0.0 DevSpecConformity** (planned). The natural moment to give the Gate API typed classes for Identity, Grant, Host and signed Entry.
2. **B — Verify before saying `verified`** (rows 1, 5, 6). Route every verdict through ComplexGitSync's `InclusionProof` and `omniscience verify`, project the access chain head, tag releases with a release root. No new hashed format.
3. **C — Signatures as the trust boundary** (rows 2, 3, 4). Sign L0 entries and checkpoints with the session's UID key, with `parents` (papers 1 and 3). The `.memory` deploy key then stops being the security boundary. Needs ComplexGitSync's freeze exception.
4. **D — Hosts in the universe** (row 7). Host objects, placement per role, USR login proven on Debian, RHEL and arm64.
5. **E — Domain publication** (row 8). TWIN, NODE, DATA, CMP to `.omniscience`, passing the five-step acceptance test of [OPERATING\_SPACE\_TWIN\_NODE\_DATA\_CMP.md](https://github.com/flipoyo/atCGS/blob/HT-BETA/spec/OPERATING_SPACE_TWIN_NODE_DATA_CMP.md).

## Foundations: the hash stack and its vocabulary

CGS hashes along two axes. **Space** is what one state contains at one instant: repositories inside a GitTree, summarised by a Merkle tree into one root. **Time** is the succession of states: L0, the local ledger, links each state to the previous one by hash. H\_GLOBAL sits above both.

```mermaid
flowchart BT
  subgraph SPACE["Space: one state at one instant"]
    direction BT
    RA["H_REPO, repo A<br/>21 fields incl. commit_sha"] --> T["H_GITTREE<br/>RFC 9162 tree over the repo leaves"]
    RB["H_REPO, repo B"] --> T
    RC["H_REPO, repo C"] --> T
    T --> S["H_STATE = snapshot_hash = state_id<br/>+ project name, tree state, freeze manifest"]
  end
  subgraph TIME["Time: L0, the local ledger .lgr"]
    direction LR
    E1["entry n-1"] -->|prev| E2["entry n<br/>state_id, prev"]
  end
  S -->|recorded as state_id| E2
  NAME["project name"] -->|SHA-256| OS["os_id"]
  E2 -->|L0 tip| REC["Register leaf<br/>os_id, branch, state_id, gittree_root, L0 tip"]
  OS --> REC
  REC --> G["H_GLOBAL<br/>RFC 9162 tree over all accepted leaves of all projects"]
  OS -->|seed| REL["H_RELEASE<br/>commits + nested release roots, in the annotated tag"]
  RA -.->|commit_sha| REL
```

Read it bottom-up: each arrow means "is hashed into" or "is recorded in".

| Term | Meaning | In CGS |
| --- | --- | --- |
| Leaf | One item, hashed on its own | `H_REPO` (`GtsDocument.repo_leaf`); a register record (`OmniscienceRecord.leaf_digest`) |
| Merkle tree | Leaves hashed two by two, level after level, up to a single hash | `MerkleRoot._subtree` |
| Root (MerkleRoot) | The hash at the top of a tree. It changes if any leaf changes | `H_GITTREE`, `H_GLOBAL`, `H_RELEASE` |
| Hash chain | Each entry contains the hash of the previous one (`prev`); editing the past breaks every later link | L0 `.lgr` (`LedgerEntry`); the checkpoint chain of `_global` |
| Merkle-DAG | A hash chain where an entry may name several predecessors | Git commits; L0 after paper 1 |
| Inclusion proof (audit path) | The sibling hashes from one leaf up to the root. Proves the leaf is in the tree without the other leaves | `InclusionProof`, `GlobalInclusionProof` |
| Canonical form | One byte encoding per value, so every machine hashes the same bytes | `MerkleRoot.canonical_json`; leaves sorted by `relative_path` bytes |
| Domain separation tag | A prefix that says what kind of object is hashed, so a repo hash can never pass for a tree hash | `CGS:REPO:v1`, `CGS:NODE:v1` … 13 tags |
| Seed | A fixed value mixed into a root, so the root belongs to one project | `os_id = SHA-256(project name)` seeds `H_RELEASE` |
| RFC 9162 | Certificate Transparency 2.0: the recipe for an append-only log's Merkle tree and its proofs | What `MerkleRoot` follows for every tree |
| Forest | Several trees under one root | Over time: `H_GLOBAL`, every registered state of every project. At one instant: `H_RELEASE` with nested project roots |

Three common misreadings:

- **H\_GLOBAL does not come from the project name.** `os_id` does, and it seeds `H_RELEASE`. There is no MerkleSeed in CGS HT-BETA; `os_id` plays that role.
- **H\_STATE is not a repository's rev.** The rev (`commit_sha`) goes into `H_REPO`. `H_STATE` summarises the whole GitTree at one instant, above `H_GITTREE`.
- **L0 does not produce H\_GLOBAL locally.** L0 records `state_id` values, plus the tag name at a release. `H_GLOBAL` is computed in the shared register (`_global` branch); each of its leaves cites the tip of an L0.

## Persistence: where each hash lives

Every hash of the stack is persisted in Git, in one of two local mounts. `.memory` is the persistence of one GitTree; `.omniscience` is the local copy of the forest register.

| Store | Mounted at | Scope | Holds | Shared through |
| --- | --- | --- | --- | --- |
| Pending area | `.cgitsync/` | One workspace, since the last `memory push` | New L0 entries, States `state/<hash>.gts`, commit logs, Environment records `env/<hash>.toml` | Nothing until folded; run logs stay local |
| `.memory` | `.cgitsync/.memory` | One GitTree: one branch per project branch, e.g. `ComplexGitSync_HydrologicalTwinBetaSeries_HT-BETA` | The folded L0 (`.lgr`), States (H\_STATE), commit logs, Environment records | The private `.memory` repository |
| `.omniscience` | `.omniscience` in `CGSHOME` | The forest: every project | One branch per project with its register records; the `_global` branch with the checkpoints naming H\_GLOBAL | The private `omniscience` repository |

Two facts in the code matter for the model:

- **Reading a memory is already a union.** `pending.py` answers every question by reading the folded half (`.memory`) and the pending half (`.cgitsync`) as one set.
- **Everything is content-addressed.** States, Environment records and register records are files named by their own hash. Only L0 entries are still named by `seq`.

## The infrastructure model: a distributed, git-native Merkle universe

Your problem, stated formally: a universe of immutable objects named by their hash, partly copied onto hardware nodes, where the nodes are themselves objects of the universe. Each paper formalises one part of it.

```mermaid
flowchart TB
  subgraph U["Universe U: immutable objects, each named by its hash"]
    direction LR
    MEM[".memory, one branch per GitTree branch<br/>L0 entries, States, commit logs, Environment records"]
    OMN[".omniscience, the forest register<br/>records, checkpoints naming H_GLOBAL"]
    NOD["Host objects, missing today<br/>device key, environment_id, owner UID, role"]
    MEM -->|L0 tip cited by a record| OMN
    NOD -.->|would be registered in| OMN
  end
  DB["Debian node, amd64"] -->|holds a subset| U
  RH["RHEL node, amd64"] -->|holds a subset| U
  AR["arm64 node"] -->|holds a USR subset| U
  GR["Git remotes"] -->|hold a subset| U
  NOD -.->|describes| DB
  NOD -.->|describes| RH
  NOD -.->|describes| AR
```

Solid arrows exist today; dotted ones are what the model adds.

1. **Object.** An immutable value named by its hash: repo leaf, State, L0 entry, Environment record, register record, checkpoint, identity. Two nodes holding the same name hold the same bytes.
2. **Universe U.** All objects, with the links by which an object names others. U is a Merkle-DAG (paper 1); `.memory` and `.omniscience` are two regions of it.
3. **Host.** A piece of hardware holding a subset of U: its clones of `.memory` and `.omniscience`. Elsewhere in this note it is called a node. A host never edits an object; it only adds.
4. **Merge is union.** Objects never change, so merging two nodes is set union, and union gives the same result in any order. U is a grow-only set, the simplest CRDT (paper 1). `pending.py` already reads a memory this way.
5. **Heads.** What moves is which objects are current: the L0 tip of each GitTree branch, the checkpoint tip of `_global`. Two nodes writing apart create two heads; a merge object naming both closes them (papers 1 and 3).
6. **Authority.** An object is accepted when an atCGS identity whose role (OPX, DEV, USR) allows it has signed it. Every node checks this, with no arbiter (paper 3). Rules that need uniqueness keep one authority: the OPX pin, release names (paper 5).
7. **Anti-entropy.** Two nodes find which objects the other lacks. Git's fetch negotiation does it today; papers 4 and 2 do it outside Git.
8. **Hardware in the universe.** A node must itself be an object, so that which hardware holds what becomes data in U, verified like everything else.

**Hardware today.** `TreeEnvironment` records a machine kind: architecture, OS, libc, kernel, tools. Each L0 entry cites its digest. Debian and RHEL differ in libc version, and amd64 and arm64 in architecture and pixi platform (linux-64, linux-aarch64), so each gets its own Environment record. Two machines of the same kind and setup share one Environment hash, so no object names an individual device. sshKeyGen's `genkey` makes an ssh key per machine, and atCGS derives a person's identity key from login and password. Neither registers a device.

**What the model adds.** A Host object: device public key, `environment_id`, owner UID and role, signed by the owner's atCGS key and registered in `.omniscience`. Placement, meaning which node holds which subset, then becomes part of U.

Questions the model must answer:

- [ ] **Device identity.** Which key names a device (for example the public half of its sshKeyGen key), and who signs its enrolment.
- [ ] **Placement per role.** Which subset of U a USR node such as an arm64 node must hold to verify its own work. Inclusion proofs let it keep roots without all leaves.
- [ ] **Retention.** A grow-only universe on a small arm64 node: which objects a node may drop while keeping their hashes, so proofs still hold. This is the open retention decision for state directories and entries.
- [ ] **Authority boundaries.** Which rules converge on their own (paper 3) and which need one authority (paper 5).

## The five papers at a glance

Your code already handles space well. Repository, GitTree, State and forest root hash the same way on every machine. The papers are about time across many machines: how two devices' histories join, who decides the order, and how devices compare.

Papers 1 and 3 solve problems BETA will meet. Papers 2 and 4 are scale tools to keep in reserve. Paper 5 gives the words for the decision that comes first.

| # | Paper | Concept to take | Purpose in your system | Where it lands | When |
| --- | --- | --- | --- | --- | --- |
| 1 | [Merkle-CRDTs](https://arxiv.org/abs/2004.00107) (Sanjuán et al., 2020) | Merkle-Clock: each entry names all its parents by hash; the DAG is the clock | A Debian node and a RHEL node both write one memory offline, then merge without losing a side | ComplexGitSync: `LedgerEntry`, `LedgerStore`, `ChainVerifier`, `MemoryMergeOperation` | BETA |
| 2 | [Merkle Search Trees](https://inria.hal.science/hal-02303490) (Auvolat, Taïani, 2019) | A tree whose shape depends only on its key set; O(log N) update and diff | Keep the forest root `H_GLOBAL` cheap if the register grows large | ComplexGitSync: `GlobalIndex.root`, `MerkleRoot.global_root` | Only if measured slow |
| 3 | [Byzantine Eventual Consistency](https://arxiv.org/abs/2012.00472) (Kleppmann, Howard, 2020) | Signed updates linked by hash converge among untrusted peers, with no majority vote | The register stops relying on GitHub to order writers; forks merge instead of being refused | ComplexGitSync: `GlobalCheckpoints`, `RegisterAppender`; atCGS: `journal.py`, `pin.py` | After paper 1 |
| 4 | [Range-Based Set Reconciliation](https://arxiv.org/abs/2212.13567) (Meyer, 2023) | Compare fingerprints of sorted ranges; split only where they differ | Two devices find the records each lacks, at a cost set by the difference | ComplexGitSync: a new pure helper in `MerkleRoot` | Only if sync leaves Git |
| 5 | [Designing Data-Intensive Applications](https://www.oreilly.com/library/view/designing-data-intensive-applications/9781098119058/), 2nd ed., ch. 6 and 10 (Kleppmann, Riccomini, 2026) | Replication topologies; consistency models | Name the model CGS runs today and the one BETA needs | A design decision, no code | First |

```mermaid
flowchart LR
  P5["5 · DDIA ch. 6 and 10<br/>choose the consistency model"]
  P1["1 · Merkle-CRDTs<br/>Merkle-Clock"]
  P3["3 · Byzantine Eventual Consistency<br/>signed hash graphs"]
  P2["2 · Merkle Search Trees<br/>order-free set root"]
  P4["4 · Range-Based Set Reconciliation<br/>range fingerprints"]
  subgraph CGS["ComplexGitSync"]
    L["Ledger .lgr<br/>LedgerEntry · LedgerStore · ChainVerifier"]
    M["MemoryMergeOperation"]
    G["Register _global<br/>GlobalCheckpoints · RegisterAppender"]
    I["GlobalIndex.root → H_GLOBAL"]
    R["MerkleRoot<br/>new range_fingerprint"]
  end
  subgraph AT["atCGS"]
    J["journal.py · pin.py<br/>Ed25519 signatures"]
  end
  P5 -->|decides| P1
  P5 -->|decides| P3
  P1 --> L
  P1 --> M
  P3 --> G
  P3 --> J
  P2 -.->|reserve| I
  P4 -.->|reserve| R
```

Paper 5 decides. Papers 1 and 3 change the ledger and the register. Papers 2 and 4 stay in reserve, shown dotted.

sshKeyGen carries the ssh transport keys and stays outside this work. HydrologicalTwinBetaSeries is the test bench: two devices, one memory branch.

## 1. Merkle-CRDTs: your ledger becomes a Merkle-DAG

**Concept.** A Merkle-Clock replaces a counter or a timestamp with the DAG itself. Each new entry names, by hash, every head it has seen. Merging two replicas is the union of their DAGs, and the result does not depend on arrival order.

**Why you need it.** HTBS on HT-BETA writes one memory branch, `ComplexGitSync_HydrologicalTwinBetaSeries_HT-BETA`, from every machine. If a Debian node and a RHEL node both commit offline, each extends `.lgr` from the same head. Today those two chains cannot join.

```mermaid
flowchart LR
  subgraph Today["Today: one prev per entry"]
    direction LR
    a41["041"] --> a42d["042 Debian"]
    a41 --> a42r["042 RHEL"]
    a42r -.->|kept only as Git history| ax["outside the chain verify checks"]
  end
  subgraph After["With paper 1: parents"]
    direction LR
    b41["041"] --> b42d["042 Debian"]
    b41 --> b42r["042 RHEL"]
    b42d --> b43["043 merge entry<br/>parents: both 042"]
    b42r --> b43
  end
  Today ~~~ After
```

Arrows follow time. Today the RHEL node's 042 drops out of the verified chain; with `parents`, entry 043 keeps both sides.

**Today in your code (ComplexGitSync).**

- `LedgerEntry.prev` holds one hash (`tree/memory/ledger_entry.py`).
- `LedgerStore` names files `<seq:06d>.toml`, so both devices write `000042.toml` (`tree/memory/ledger_store.py`).
- `MemoryMergeOperation` keeps one side's ledger whole. The other side survives only as a second Git parent, outside the chain `verify` checks (`tree/operations/memory_merge.py`).

**What to build.**

1. `LedgerEntry`: `prev` becomes a sorted `parents` tuple, as ledger schema 2. An entry with one parent hashes exactly as today, so every existing chain still verifies.
2. `LedgerStore`: name each entry file by its `entry_hash`, as `MemoryStates` already names States.
3. `ChainVerifier` (`tree/memory/integrity.py`): check a DAG. Every parent must be present, with no cycle, and `seq` = 1 + the largest parent `seq`.
4. `MemoryMergeOperation`: write one merge entry whose parents are both heads, instead of setting one side aside.

## 2. Merkle Search Trees: a forest root that stays cheap

**Concept.** Each key's level in the tree comes from its own hash, from the number of leading zero digits. The same set of keys always gives the same tree and root, whatever the insertion order. An update rewrites one path, O(log N), and two roots are compared by descending only where hashes differ.

```mermaid
flowchart TB
  o1["insert k9, k1, k7, k3 …"] --> root
  o2["insert k1, k2, k3, k4 …"] --> root
  subgraph T["The same tree for any insertion order"]
    root["level 1 node: k3 · k7<br/>their hash starts with one zero"]
    n1["level 0: k1 · k2"]
    n2["level 0: k4 · k5 · k6"]
    n3["level 0: k8 · k9"]
    root --> n1
    root --> n2
    root --> n3
  end
```

In `H_GLOBAL`, each key would be one registration. Its level comes from its own hash, so the tree and its root ignore insertion order.

**Why you might need it.** `H_GLOBAL` is your forest root over every registered branch head of every Operating Space. Each checkpoint recomputes it.

**Today in your code (ComplexGitSync).**

- `GlobalIndex.root` sorts every record and rebuilds an RFC 9162 tree through `MerkleRoot.global_root` (`omniscience/global_index.py`). That is already deterministic, which is the property that matters most.
- Its cost is O(N) per checkpoint.
- `InclusionProof` and `GlobalInclusionProof` already give per-leaf proofs, which an MST would also give.

**What to build.** Nothing now. If checkpoints become slow, `GLOBAL_SCHEMA = 2` swaps the RFC 9162 tree for an MST behind `GlobalIndex.root`, and schema-1 roots still verify. The proof benefit is already in your code: wire `OperatingSpace.inclusion_proof` into `verify`, so a node holding part of a tree checks its part alone.

## 3. Byzantine Eventual Consistency: a register that no longer needs GitHub to order writers

**Concept.** In an open network a majority vote fails, because an attacker can create as many peers as it likes. The paper shows that many applications need no vote. Each update is signed and names its predecessors by hash, and peers exchange these hash graphs until they hold the same set. Every honest peer converges, however many peers misbehave. The paper also says which rules can be kept this way and which still need one authority.

**Why you need it.** BETA targets heterogeneous Linux nodes, Debian and RHEL on amd64 and arm64, that work offline. Two devices, or two people with OPX or DEV rights, may extend the register while apart.

```mermaid
sequenceDiagram
  participant D as Debian node
  participant R as Git remote, _global branch
  participant H as RHEL node
  Note over D,H: Both offline, both hold checkpoint C7
  D->>D: write C8d, parent C7
  H->>H: write C8r, parent C7
  alt Today
    D->>R: push C8d
    R-->>D: fast-forward, accepted
    H->>R: push C8r
    R-->>H: refused, not a fast-forward
    H->>R: rebuild on C8d and push again
    Note over R: The remote decided the order
  else With paper 3
    D->>H: exchange signed hash graphs, directly or through the remote
    H->>H: check atCGS signatures
    H->>R: write C9, parents C8d and C8r, signed
    Note over D,H: Same checkpoints and H_GLOBAL on both, no arbiter needed
  end
```

Today the Git remote orders the two writers. With paper 3, signatures and hash links let both devices agree without an arbiter.

**Today in your code.**

- ComplexGitSync: `RegisterAppender` pushes fast-forward only, so the Git remote decides the order (`omniscience/omniscience_appender.py`).
- ComplexGitSync: `GlobalCheckpoints.chain` refuses a chain with two heads as "it forked" (`omniscience/omniscience_checkpoints.py`).
- atCGS already holds the other half. `journal.py` keeps Ed25519-signed entries with `prev = sha256(previous entry)`, checked against the one OPX key in `pin.py`.

**What to build.**

1. Sign each checkpoint with the atCGS identity key, the way `journal.py` signs journal entries.
2. `GlobalCheckpoints.extend`: a checkpoint may have two parents and cover the records of both heads. A second head becomes a merge; `rewritten` and `contradicted` stay findings.
3. Keep one authority where the paper says it is needed: the single OPX pin, and anything that must be unique, such as a release tag name.
4. Harden the leaf for an adversary. `commit_sha` is SHA-1 in most repositories. Require Git's SHA-256 object format, or add a SHA-256 digest of the commit's tree to the leaf as `integrity_schema` 3.

## 4. Range-Based Set Reconciliation: devices find what the other lacks

**Concept.** Both sides sort their items and send a fingerprint of a range. Equal fingerprints close that range. Unequal ones are split and compared again, until small ranges are sent item by item. The cost follows the size of the difference, not the size of the sets.

```mermaid
sequenceDiagram
  participant A as Debian node
  participant B as arm64 node
  A->>B: fingerprint of all records, range a to z
  B-->>A: differs. Fingerprints of a to m and of m to z
  Note over A: a to m matches, closed
  A->>B: m to z differs. Fingerprints of m to s and of s to z
  B-->>A: m to s matches. s to z is small, here are its items r1, r2
  A->>B: you lack r3 in s to z
  Note over A,B: Only the range that differs is sent item by item
```

The cost follows the difference between the two sets, not their size.

**Why you might need it.** A node syncing register records, States or ledger entries must learn what it is missing without receiving everything.

**Today in your code (ComplexGitSync).** All of this travels in Git branches: `.memory` for the ledger and States, `_global` for the register. Git's fetch negotiation already exchanges only the missing objects. While sync goes through Git, you do not need this paper.

**What to build.** Only if devices sync outside Git, for example node to node with no Git remote. Then add a pure `MerkleRoot.range_fingerprint(leaf_digests, lo, hi)` in `merkle/merkle_root.py`. Your leaves are already sorted bytes, so no root and no schema changes.

## 5. DDIA chapters 6 and 10: name the model before building

**Concept.** Chapter 6 sorts replication into single-leader, multi-leader and leaderless. Chapter 10 separates linearizability (one global order, which needs consensus) from causal consistency (only cause before effect, which works offline).

**Why you need it.** Papers 1 and 3 only make sense once you decide that CGS moves from one leader to several.

**Today in your code.** CGS is single-leader. The Git remote is the leader, and a fast-forward push is its compare-and-swap. That is why `GlobalCheckpoints` refuses forks and `MemoryMergeOperation` keeps one side.

```mermaid
flowchart LR
  subgraph Now["Today: single leader"]
    direction TB
    D1["Debian"] --> R1["Git remote = leader<br/>fast-forward push = compare-and-swap"]
    H1["RHEL"] --> R1
    A1["arm64"] --> R1
  end
  subgraph Beta["BETA: several leaders"]
    direction TB
    D2["Debian"] <--> H2["RHEL"]
    H2 <--> A2["arm64"]
    D2 <--> R2["Git remote<br/>one peer among others"]
    H2 <--> R2
    A2 <--> R2
    K["One authority kept<br/>OPX pin, release names"] -.- R2
  end
  Now ==>|decision record| Beta
```

BETA moves the ledger and the register to several leaders, and keeps one authority only where uniqueness requires it.

**What to build.** A one-page decision record before any ticket:

- Ledger and register: causal consistency, forks merged (papers 1 and 3).
- One authority kept: the OPX pin and release names.

## Order of work

Four steps for BETA, two in reserve. Each step names its paper and its tool.

1. **Decide the consistency model** (paper 5). A decision record, no code.
2. **Ledger as a Merkle-DAG** (paper 1). ComplexGitSync: `LedgerEntry`, `LedgerStore`, `ChainVerifier`, `MemoryMergeOperation`.
3. **Signed register that merges forks** (paper 3). atCGS signing applied to ComplexGitSync's `GlobalCheckpoints.extend`.
4. **Partial verification on a node** (your own RFC 9162 code). `verify` calls `OperatingSpace.inclusion_proof`.
5. In reserve: range reconciliation (paper 4) if sync leaves Git; a Merkle Search Tree (paper 2) if checkpoints get slow.

```mermaid
flowchart LR
  S1["1 · Consistency decision<br/>paper 5"] --> S2["2 · Ledger as Merkle-DAG<br/>paper 1"]
  S2 --> S3["3 · Signed register, forks merged<br/>paper 3"]
  S4["4 · Partial verification<br/>RFC 9162, already in MerkleRoot"]
  S3 --> T["Acceptance test<br/>ht-synthcase-1 on Debian, RHEL and arm64"]
  S4 --> T
  S5["Reserve<br/>paper 4 if sync leaves Git<br/>paper 2 if checkpoints get slow"] -.-> T
```

Steps 1 to 3 form a chain. Step 4 can run in parallel. The reserve waits on measurements.

Acceptance test: run `ht-synthcase-1` of HydrologicalTwinBetaSeries on three nodes: Debian amd64, RHEL amd64 and an arm64 machine. All commit offline, then sync. It passes when all three end with one verified ledger and the same `H_GLOBAL`.

Feature freeze: steps 2 and 3 change hashed formats and each needs the owner's exception. Step 4 adds a flag to `verify`, the one command the freeze allows.

## Reference: what HT-BETA already computes

ComplexGitSync on HT-BETA (9.6.0, commit `28a271e`, 2026-12-09) already builds an eight-level Merkle structure. Every hash goes through one Ring-0 class, `MerkleRoot`. In space it is a forest; in time it is still a line.

```mermaid
flowchart BT
  RL["Repo leaf: 21 fields, commit_sha<br/>GtsDocument.repo_leaf, repo_leaf_hash"] -->|hashed into| GT["GitTree root H_GITTREE<br/>MerkleRoot.gittree_root, by relative_path"]
  GT --> ST["State H_STATE (snapshot_hash)<br/>GtsDocument.compute_snapshot_hash"]
  ST --> RG["Register leaf, one branch head<br/>OmniscienceRecord.leaf_digest"]
  RG --> FR["Forest root H_GLOBAL<br/>GlobalIndex.root, RFC 9162, sorted keys"]
  LC["Ledger chain .lgr<br/>LedgerEntry.prev: one parent each"] -->|names state_id| ST
  CC["Checkpoint chain<br/>GlobalCheckpoints: fork refused"] -->|names H_GLOBAL| FR
  RL -->|commit_sha| RR["Release root H_RELEASE<br/>release_root: commits, nested roots"]
```

Ledger chain and checkpoint chain: one parent per entry. Papers 1 and 3 turn them into DAGs.

Space is already a forest with deterministic roots. The two histories beside it, ledger and checkpoints, still allow one parent per entry.

| Level | What it commits to | Class · method | Module | Ring |
| --- | --- | --- | --- | --- |
| Repo leaf | 21 fields of one repository: identity, refs, `commit_sha`, sync and worktree state; `data` in schema 2 | `GtsDocument.repo_leaf` → `MerkleRoot.repo_leaf_hash` | [tree/gts\_document.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/tree/gts_document.py) | 0 |
| GitTree root `H_GITTREE` | Leaves sorted by `relative_path` bytes, RFC 9162 tree | `MerkleRoot.gittree_root`, `OperatingSpace.gittree_root` | [merkle/merkle\_root.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/merkle/merkle_root.py), [operating\_space.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/operating_space/operating_space.py) | 0 / 2 |
| State `H_STATE` (`snapshot_hash`) | Project name, tree state, `gittree_root`, freeze manifest | `GtsDocument.compute_snapshot_hash` → `MerkleRoot.state_hash`; stored by `MemoryStates` | gts\_document.py, [tree/memory/states.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/tree/memory/states.py) | 0 / 1 |
| Ledger chain | One entry per operation: `seq`, `prev`, `state_id`, argv, toolchain, commit log | `LedgerEntry.build_next`, `LedgerStore`, `ChainVerifier` | [tree/memory/ledger\_entry.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/tree/memory/ledger_entry.py), ledger\_store.py, integrity.py | 0 / 1 |
| Register leaf | One registered branch head: `os_id`, branch, `state_id`, `gittree_root`, ledger tip, memory commit | `OmniscienceRecord.os_state_hash`, `.record_hash`, `.leaf_digest` | [omniscience/omniscience\_record.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/omniscience/omniscience_record.py) | 0 |
| Forest root `H_GLOBAL` | Every accepted registration, sorted by `os_id`, branch, `state_id`, record hash | `GlobalIndex.root` → `MerkleRoot.global_root` | [omniscience/global\_index.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/omniscience/global_index.py) | 0 |
| Checkpoint chain | Each checkpoint names its parent, `H_GLOBAL` and the records it covers | `GlobalCheckpoints.chain` / `.extend`, `RegisterAppender` | [omniscience\_checkpoints.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/omniscience/omniscience_checkpoints.py), omniscience\_appender.py | 3 |
| Release root `H_RELEASE` | Each repository's commit or a nested project's release root, seeded by `os_id` | `MerkleRoot.release_root`, `ReleaseLink`, `PinVerifier` | merkle\_root.py, [tree/release\_link.py](https://github.com/flipoyo/ComplexGitSync/blob/HT-BETA/src/ComplexGitSync/tree/release_link.py), orchestre/pin\_verifier.py | 0 / 3 |

The four checks from our earlier discussion, against the code:

- **Identity in the parent: done.** `relative_path` is inside each leaf and is the sort key; a duplicate path raises `MerkleError`.
- **Canonical order: done.** `MerkleRoot._ordered` sorts by UTF-8 bytes; JSON is canonicalised with sorted keys.
- **Domain separation: done.** 13 tags, `CGS:REPO:v1` to `CGS:RELEASE:v1`, one per hash kind.
- **Hash function: partly.** SHA-256 everywhere above the leaf, but `commit_sha` accepts 40-hex SHA-1 commits.

Other building blocks already present:

- **Inclusion proofs.** `InclusionProof` and `GlobalInclusionProof` give RFC 9162 audit paths and keep the path private. `OperatingSpace.inclusion_proof` is not called by any command yet.
- **Verify.** `cgitsync verify check` and `memory verify` report the 15-member `Finding` enum. `STATE_DIGEST_MISMATCH`, `REPO_HASH_MISMATCH` and `GITTREE_ROOT_MISMATCH` name the level that changed (`orchestre/memory_facts.py`).
- **Atomic, one file per entry.** `LedgerStore` writes `<seq:06d>.toml` through `os.link`, which fails if the name exists.
- **Fork detection.** `GlobalCheckpoints.chain` refuses a chain with two heads; `omniscience verify` reports `rewritten` or `contradicted`.
- **Proof-of-Existence levels.** `PoE` over {NAME, NODE, EDGE, OP} with OPX, DEV, USR, PUB (`orchestre/op_levels.py`).
- **Signed hash chains in atCGS** (HT-BETA `fed04a4`). `atcgs/journal.py` keeps identity and access journals: append-only, Ed25519-signed, `prev = sha256(previous entry)`. `atcgs/pin.py` holds the one OPX key they are checked against.
- **sshKeyGen** (HT-BETA `4bb1871`). `genkey` reads and grows the UniversalKey files atCGS writes; it adds no hashing of its own.
- **HydrologicalTwinBetaSeries** (HT-BETA 0.3.0). A consumer only: an Operating Space of order 1, with cawaqs pinned by `cawaqs-4.4.3` as a nested scale Parent. Its release root is checked at install.

## Premises to verify before acting

Check these against live HT-BETA in Phase 0, before any ticket is written from this note.

- [ ] **adminSys was not read.** `github.com/flipoyo/adminSys` is either not found or not accessible from this session, so nothing in it is covered here.
- [ ] **Is the repo leaf meant to be content-only?** `GtsDocument.repo_leaf` hashes 21 fields, including `sync_state`, `worktree_state` and `is_reachable`. Two trees with identical content but different sync status get different `repo_hash` values. If content identity is the intent, a content-only digest (e.g. the commit's tree id) should sit beside the leaf.
- [ ] **Is concurrent writing a BETA use case?** Papers 1 and 3 matter only if two devices write the same memory branch or register while apart. If "keep one side" is the accepted BETA policy, they wait.
- [ ] **How large is the `_global` index today?** The number of accepted records decides whether paper 2 is ever needed.
- [ ] **Which object format do the pinned repositories use?** For example `cawaqs-4.4.3`. SHA-1 commits keep item 4 of paper 3 open.
- [ ] **Freeze exceptions.** Order-of-work steps 2 and 3 change hashed formats; each needs its own exception, as `cgitsync-9.6.0` recorded its fifth.


---

## Profiles: hosts and Operating Spaces

### Abstract — read this first

**What this is.** A guide to the two families of profiles in the DigitalTwin infrastructure. **Host profiles** (ORX, DEV, USR) govern a machine. **Operating Space profiles** (OPX, DEVX, USRX, PUB) govern a twin.

**Why it exists.** The names look alike and mirror each other, but they answer different questions. Mixing them up asks the wrong person for the wrong right in the wrong place.

**What you will find.** This tab sets the two families side by side and explains why they are distinct. Its sub-tabs give one family each, then worked scenarios around HydrologicalTwinBetaSeries.

**Who it is for.** Anyone who administers a GATE, operates a twin, develops in one or uses one.

**What you need to do with it.** Before asking for a right, find which family it belongs to.

**Naming.** In the code of 2026-12-11, atCGS 1.14.1 still writes the Operating Space profiles OPX, DEV, USR and PUB. DEVX and USRX are the target names that keep them apart from the host levels DEV and USR of adminSys 0.3.0.

### The two families at a glance

A host profile lets you maintain a machine; an Operating Space profile lets you act on a twin. Each has its own tool, its own source of truth and its own lock.

|  | Host profiles | Operating Space profiles |
| --- | --- | --- |
| Names | ORX, DEV, USR | OPX, DEVX, USRX, PUB |
| Governs | A machine: a GATE of the infrastructure | An Operating Space: a twin made of Git repositories |
| Nature | Maintenance of the physical infrastructure | Active use: operate, develop, use, read |
| Declared in | The GATE's TOML file, in the private repository of GATEs | The twin's register: `access.jsonl` in `.cgitsync/.memory/.register` |
| Enforced by | Unix: groups `as-orx`, `as-dev`, `as-usr`, `sudo` or `wheel`, directory modes | atCGS: signed journals, one ssh key per repository in the UniversalKey, a session agent |
| Tool | adminSys: `asys plan`, `asys apply` | atCGS: `request`, `admit`, `revoke`, `login` |
| Reach | One machine | One twin; the identity behind it is global |
| Public profile | None: the public has no account on a host | PUB: reads what is public, cannot log in |

```mermaid
flowchart LR
  P["One person<br/>login + password → UID"]
  subgraph HOST["Host profile · adminSys"]
    G["GATE TOML<br/>level = ORX, DEV or USR"] --> UX["Unix groups and directories<br/>as-orx · as-dev · as-usr"]
  end
  subgraph OS["Operating Space profile · atCGS"]
    R["Twin register<br/>access.jsonl, signed"] --> K["ssh keys per repository<br/>UniversalKey, session agent"]
  end
  P -->|Unix account, group member| UX
  P -->|grant in the register| R
  UX -->|maintain| M["the machine"]
  K -->|act on| T["the twin's repositories"]
```

Two locks, two keys. adminSys never reads the atCGS register, and atCGS never touches Unix groups.

### Why they are distinct

The two families differ in what they are about, not only in what they allow. That is why their names stay apart even where their rights look alike.

- **Different objects.** A host profile acts on the substrate: packages, services, accounts, file systems. An Operating Space profile acts on the content: the repositories, States and releases of a twin.
- **Different moments.** A host profile serves maintenance: install, update, harden, prepare places. An Operating Space profile serves use: operate, develop, query.
- **Different sources of truth.** The host level is read from the GATE TOML only, never from the atCGS register (adminSys decision D3). An Operating Space profile is read from the twin's register only.
- **Different evidence.** A host profile is proved by Unix group membership on that machine. An Operating Space profile is proved by a signed journal line, chained by hash and checked against the pinned OPX key.
- **Different reach.** A host profile holds on one machine. An atCGS identity holds everywhere, but its grants hold in one twin each.

In the terms of the infrastructure model in State and next steps: host profiles govern the Hosts, the places where objects live. Operating Space profiles govern who may add which objects to the universe.

### The mirror, pair by pair

Each host level mirrors an Operating Space profile in spirit, and neither one implies the other. Holding ORX on a GATE gives no right in a twin; being OPX of a twin gives no root on a GATE.

| Host | Operating Space | Shared idea | What differs |
| --- | --- | --- | --- |
| ORX | OPX | Runs things | ORX has root through `sudo` or `wheel`, and the `/var` and `/dat` file systems of a GATE. OPX runs a twin: install, commit, push, tag, release, promote; it needs no root. |
| DEV | DEVX | Changes things | DEV is the group `as-dev`: it writes `/data` and the public area of each twin, `/data/twin/<account>`. DEVX commits, pushes, branches and merges on the repositories it is granted. |
| USR | USRX | Uses things | USR is the group `as-usr`: its own `/home` only. USRX fetches, pulls and reads status; it writes nothing. |
| none | PUB | Reads what is public | No account on any host. PUB reads public repositories and `.omniscience`, and cannot log in. |

Above both families sits one key: the **atCGS OPX**, pinned in `spec/opx.toml`. It alone enrols, publishes, admits and revokes identities. It belongs to neither family: it is the authority that hands out Operating Space profiles.


---

## Host profiles: ORX, DEV, USR

A host profile says what a person may do to a machine of the infrastructure. It comes from [adminSys](https://github.com/flipoyo/adminSys/tree/HT-BETA) 0.3.0, `src/adminsys/levels.py`.

**Status.** Everything here is tested on fake machines only. No container or real server has yet run `asys apply` ([Install-a-GATE](https://github.com/flipoyo/adminSys/blob/HT-BETA/TUTOS/Install-a-GATE.md)). Running it on a real GATE is urgent step 1.

### What a GATE is

A GATE is a server of the DigitalTwin infrastructure that hosts TWINs, HydrologicalTwinBetaSeries first. adminSys owns its hardware level: OS, packages, firewall, sshd, Unix accounts, groups and file-system layout. TWINs belong to atCGS and ComplexGitSync; keys and identities belong to sshKeyGen and atCGS.

### The three levels

A GATE is declared at one level. The level becomes Unix groups and directories, with owner, group and mode.

| Level | Unix groups | Directories (owner:group, mode) | Used for |
| --- | --- | --- | --- |
| ORX | `as-orx`, plus `wheel` (RHEL family) or `sudo` (Debian family) | `/var` root 0755 · `/dat` root:as-orx 2770 · `/home` root 0755 | Maintaining the machine, with root |
| DEV | `as-dev` | `/data` root:as-dev 2770 · `/home` root 0755 | Working on the shared and public data |
| USR | `as-usr` | `/home` root 0755 | Using one's own home only |

Mode 2770 means: the group reads and writes, others see nothing, and new files keep the directory's group.

### Where a TWIN lives on a GATE

The role `twin-host` (included in `gate`) prepares each TWIN's places. `ACCOUNT` is the TWIN's Unix account, named in the GATE file.

```mermaid
flowchart TB
  ROOT["/"]
  ROOT --> VAR["/var · root 0755<br/>level ORX"]
  ROOT --> DAT["/dat · root:as-orx 2770<br/>level ORX"]
  ROOT --> DATA["/data · root:as-dev 2770<br/>level DEV"]
  ROOT --> HOME["/home · root 0755<br/>every level"]
  VAR --> VTW["/var/twin · root 0755"]
  VTW --> VT["/var/twin/ACCOUNT<br/>private area · ACCOUNT 0750"]
  ROOT --> DTW["/data/twin · root:as-dev 2775<br/>made when the GATE has a TWIN"]
  DTW --> DTA["/data/twin/ACCOUNT<br/>public area · ACCOUNT:as-dev 2770"]
  HOME --> UK["/home/ACCOUNT/.ukey<br/>empty · ACCOUNT 0700"]
```

The private area holds what must stay hidden; the public area holds the TWIN's input and output, open to the `as-dev` group. The `.ukey` place is made empty: sshKeyGen and atCGS fill it.

### Declaring a GATE

One TOML file per GATE, kept in a private repository of GATEs, never in adminSys. Example with invented names:

```toml
[gate]
name = "gate-example"
level = "ORX"                      # ORX, DEV or USR, in capitals
roles = ["base", "ssh-harden", "gate"]

[[twin]]
cgs = "github:example-org/ExampleTwin:example.cgs"
account = "exampletwin"            # the Unix account that holds the Operating Space
```

Then, on the GATE: `bin/sys plan gate-example.toml` shows every change and its shell command; `sudo bin/sys apply gate-example.toml` runs them. Run twice, the second run changes nothing.

### Who gets a level

adminSys creates the groups but never decides who joins them. The GATE's administrator puts each person in `as-orx`, `as-dev` or `as-usr`, following [docs/02](https://github.com/flipoyo/adminSys/blob/HT-BETA/docs/02-accounts-and-access.md). Linux has no nested groups, so a person who needs two levels' folders is given both groups.

### What a host profile never does

- It never reads a secret or writes a private key.
- It never installs a TWIN: atCGS installs it as the TWIN's own account, never as root.
- It never reads the atCGS register, and it never decides an Operating Space profile.

### Limits today

- Tested on fakes only; Debian has run on fakes only.
- Parity with `bin/sys base` is not proven, so `bin/sys` stays the bootstrap.
- The roles do not reproduce the system upgrade, the package index refresh, extra repositories or skipping a missing package.


---

## Operating Space profiles: OPX, DEVX, USRX, PUB

An Operating Space profile says what a person may do in one twin: a tree of Git repositories that ComplexGitSync installs and records as one, HydrologicalTwinBetaSeries first. It comes from [atCGS](https://github.com/flipoyo/atCGS/tree/HT-BETA) 1.14.1, which writes DEVX and USRX as DEV and USR.

### The four profiles

| Profile | Code | In a twin, it can | It cannot |
| --- | --- | --- | --- |
| OPX, operator | `0000` | Run the twin: install, commit, push, tag, release, promote branches | Admit, revoke, enrol or publish anyone |
| DEVX, developer | `1000` | Fetch, pull, commit, push, branch, merge on the repositories it is granted | Write to the gate or the published identities; admit anyone |
| USRX, user | `1100` | Fetch, pull, status | Write anything |
| PUB, public | `1111` | Read what is public | Log in |

The code is a four-bit Proof-of-Existence vector over NAME, NODE, EDGE and OP (`PoE` in ComplexGitSync's `orchestre/op_levels.py`). Its sum counts how many of the four parts the level exposes: none for OPX, all four for PUB.

### One atCGS OPX, many project OPX

atCGS has exactly one OPX: the key pinned in `spec/opx.toml`, held by the owner. Only that key enrols identities, publishes them, and admits or revokes anyone in any twin. Being OPX *of a project* is a grant like DEVX or USRX: it lets you run that twin, not admit people.

### Identity is global, rights are local

You register once with atCGS, and every twin then knows who you are. You hold no right on a twin until the operator grants it in that twin's register. Being DEVX on one twin gives you nothing on another, and a subtwin needs its own admit.

Two journals hold this, each line signed and chained by `prev = sha256(previous line)`:

- `identity.jsonl`: who exists (enrol, rotate, revoke). Global, published to `.omniscience` by the atCGS OPX.
- `access.jsonl`: who may do what, where (grant, revoke). Local to each twin's register, and private.

### From newcomer to session

```mermaid
sequenceDiagram
  participant N as Newcomer
  participant O as atCGS OPX
  participant R as Twin register
  participant G as Git host
  N->>N: request: one new ssh key per repository, sealed in the UniversalKey
  N->>O: registration file, public data only
  O->>R: enrol the identity and grant the role, both lines signed
  O->>G: install the public key as a deploy key, write for OPX and DEVX, read-only for USRX
  N->>R: login: identity and grant checked against the pinned OPX key
  R-->>N: keys of the granted repositories loaded in a private ssh-agent
  N->>G: cgitsync over ssh, for one command, then the agent is killed
```

The login and password give an Ed25519 identity key through Argon2id; `UID = sha256(public key)`. Nothing secret is stored: the same login and password always give the same key. The UniversalKey holds the private ssh keys, one per repository and role, and only that login and password open it.

A role asked at registration is a template: every repository of the twin's `.cgs` gets it, except atCGS and omniscience, which stay USRX.

The deploy-key step works for GitHub repositories only. For HTBS, cawaqs lives on GitLab, so its key is not installed by atCGS today (urgent step 3).

### How ComplexGitSync sees a tree

ComplexGitSync has its own, coarser notion: `TreeProfile` is DEV when an installed tree holds a private repository, and USER otherwise. It describes what a tree holds, not what a person may do. HTBS, which holds the private cawaqs, is a DEV tree.

### Limits today

From [REFERENCE.md § 8](https://github.com/flipoyo/atCGS/blob/HT-BETA/TUTOS/operator/REFERENCE.md):

- No USRX has logged in to a real twin yet. A DEVX did, on MOLO-HRDW, the design case, on 2026-11-05.
- A commit's author is the machine's git identity, not the session's UID: atCGS decides who may push, it does not sign commits.
- A DEVX's `.memory` key opens the whole memory repository, which holds every twin's memory branch.
- After `OPX publish`, a twin must `pull` before `admit`, or the new identity is not there yet.


---

## Scenarios: who holds which profile

Five people around one twin, HydrologicalTwinBetaSeries (HTBS), hosted on one GATE, `gate-example`, under the example account `htbs`. Each needs a host level, an Operating Space profile, or both, and asks a different person for each.

| Person | Host level on the GATE | Profile in HTBS | What they do | Why the other one is not enough |
| --- | --- | --- | --- | --- |
| Infrastructure admin | ORX | None needed | Installs adminSys in `/opt/adminSys`, applies the GATE file, creates the `htbs` account and its areas | ORX gives no right in the twin |
| Twin operator | See the open question below | OPX | Installs HTBS as the `htbs` account, commits, tags, releases | A project OPX cannot admit anyone: only the atCGS OPX can |
| Hydrologist developer | DEV, to write the public area `/data/twin/htbs` | DEVX | Pushes code to HTBS and reads cawaqs at its pinned tag to run CaWaQS | DEVX on HTBS gives nothing on another twin |
| User | USR, or no account at all | USRX | Fetches, pulls, reads status; receives answers in their own space | Writes nothing; a USER tree holds no private repository, so no cawaqs |
| Public reader | None | PUB | Reads the public HTBS repository and `.omniscience` | Cannot log in |

### Which profile do I need?

```mermaid
flowchart TD
  Q1{"Do you change the machine itself?<br/>packages, services, accounts, file systems"}
  Q1 -->|yes| ORX["Host level ORX on that GATE<br/>ask the GATE administrator"]
  Q1 -->|no| Q2{"Do you act on a twin's repositories?"}
  Q2 -->|no, I only read public content| PUB["PUB<br/>nothing to ask"]
  Q2 -->|yes| Q3{"Do you run it: install, release, promote?"}
  Q3 -->|yes| OPX["OPX of that twin<br/>granted by the atCGS OPX"]
  Q3 -->|no| Q4{"Do you change its code or data?"}
  Q4 -->|yes| DEVX["DEVX of that twin<br/>plus host DEV if you work in /data on the GATE"]
  Q4 -->|no| USRX["USRX of that twin"]
```

Two questions, two requests: a host level from the GATE's administrator, an Operating Space profile from the atCGS OPX.

### Common mistakes

- Asking the GATE administrator for a right in a twin, or the atCGS OPX for `sudo`.
- Assuming that ORX on a GATE makes you OPX of the twins it hosts. It does not.
- Assuming that a project OPX can admit a newcomer. Only the atCGS OPX can.
- Assuming that a grant in a twin carries over to its subtwins. Each subtwin has its own register: admit there too.

### Open question

- [ ] **Which host level does a twin operator need?** A TWIN is installed by atCGS as the TWIN's own account (`sudo -iu <account>` in Install-a-GATE, step 6). `sudo` comes only with ORX today, so a twin OPX who is not the GATE's administrator has no declared way to act as that account. This is urgent step 4.
