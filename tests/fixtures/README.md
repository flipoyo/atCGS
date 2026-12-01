# Test fixtures

`genkey-0.4.3.ukey` is a UniversalKey sealed by genkey (sshKeyGen) 0.4.3 on 2026-12-01, copied
from sshKeyGen's `tests/fixtures/`. It was made with the `test` KDF profile and the public test
credentials of the shared vectors (`me@x.org` / `correct horse battery staple 42`): it guards
nothing. `tests/test_identity_layer.py` checks that atCGS opens it, as genkey opens the files
atCGS writes: the two tools share one file (sshKeyGen's AdditionalSpecs §3).
