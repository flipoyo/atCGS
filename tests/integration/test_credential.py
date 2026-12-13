"""CredentialReport, the parts that run git or an ssh session: retired branches and the GitHub probe."""

import shutil
import unittest

from verbs_git_lab import TreesLab, git
from verbs_lab import OPX, REPO

from atcgs.credential import CredentialReport


class RetiredBranchTests(TreesLab):
    def test_a_retired_level_branch_is_named_and_a_live_one_is_not(self):
        memory = self.tree / ".cgitsync" / ".memory"
        self.assertIsNone(CredentialReport.retired_branch(self.tree))
        git(memory, "checkout", "-qb", "ComplexGitSync_cgs_opx")
        self.assertEqual(CredentialReport.retired_branch(self.tree), "ComplexGitSync_cgs_opx")

    def test_a_tree_without_git_is_not_retired(self):
        self.assertIsNone(CredentialReport.retired_branch(self.dir))


@unittest.skipUnless(shutil.which("ssh-agent") and shutil.which("ssh-add"), "needs ssh-agent")
class ProbeTests(TreesLab):
    def test_the_probe_tries_each_key_through_a_session_of_its_own(self):
        seen = []

        def test(session, repo):
            seen.append((repo, sorted(session.grants)))
            return not repo.endswith("/omniscience")

        def prober(tree, identity, ukey):
            return CredentialReport.probe_github(CredentialReport._read_tree("p", tree.path, identity, OPX.pub),
                                                 identity, ukey, test, self.ws)

        trees = [("master", self.ws_root), ("TEST-PROJ", self.tree)]
        report = CredentialReport.collect(OPX, self.ukey.read_bytes(), trees, OPX.pub, prober=prober)
        self.assertEqual({repo for repo, _ in seen}, {REPO.format(".memory"), REPO.format("omniscience")})
        verdicts = {(r["repo"].rsplit("/", 1)[-1], r["role"]): r["verdict"] for r in report["rows"]}
        self.assertEqual(verdicts[("omniscience", "USR")], "refused by GitHub")


if __name__ == "__main__":
    unittest.main()
