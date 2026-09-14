from __future__ import annotations
import importlib.util, sys, unittest
from pathlib import Path
MODULE_PATH = Path(__file__).parents[1] / "bin" / "crossrepo.py"
SPEC = importlib.util.spec_from_file_location("crossrepo", MODULE_PATH)
assert SPEC and SPEC.loader
crossrepo = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = crossrepo
SPEC.loader.exec_module(crossrepo)
def repo(name, owner="acme", fork=False, archived=False):
    return crossrepo.Repo(f"{owner}/{name}", name, owner,
        f"https://github.com/{owner}/{name}.git", "main", True, fork, archived)
class CrossRepoTests(unittest.TestCase):
    def test_safe_segment_blocks_traversal(self):
        for value in ("../escape", "a/b", "", ".hidden"):
            with self.assertRaises(crossrepo.CrossRepoError): crossrepo.safe_segment(value)
    def test_filters_sort_and_fail_closed(self):
        selected = crossrepo.select_repos(
            [repo("zeta"), repo("fork", fork=True), repo("old", archived=True), repo("alpha")],
            owner="ACME", excludes=set(), include_forks=False, include_archived=False)
        self.assertEqual([item.name for item in selected], ["alpha", "zeta"])
    def test_excludes_short_and_full_names(self):
        selected = crossrepo.select_repos([repo("one"), repo("two"), repo("three")],
            owner="acme", excludes={"two", "acme/three"},
            include_forks=False, include_archived=False)
        self.assertEqual([item.name for item in selected], ["one"])
    def test_path_preserves_boundary(self):
        self.assertEqual(repo("service").path, "repos/acme/service")
if __name__ == "__main__": unittest.main()
