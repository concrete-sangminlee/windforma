from pathlib import Path
import tempfile
import unittest

from windforma.provenance import CASE_FILES, case_checksums, observe_run


HEADER = """Build  : _87ed40d2-20251219 OPENFOAM=2512 version=2512
Arch   : "LSB;label=32;scalar=64"
nProcs : 2
"""


class ProvenanceTest(unittest.TestCase):
    def test_matches_builds_and_ranks(self):
        result = observe_run(HEADER, (HEADER, HEADER), 2)
        self.assertEqual(result["openfoam_version"], "2512")
        self.assertEqual(result["observed_mpi_ranks"], 2)
        with self.assertRaisesRegex(ValueError, "different builds"):
            observe_run(HEADER, (HEADER.replace("2512", "2412"),), 2)
        with self.assertRaisesRegex(ValueError, "requested 1 ranks"):
            observe_run(HEADER, (), 1)

    def test_checksums_change_when_a_case_dictionary_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name in CASE_FILES:
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            before = case_checksums(directory)
            (directory / "system/fvSchemes").write_text("different")
            after = case_checksums(directory)
            self.assertEqual(
                [name for name in before if before[name] != after[name]],
                ["system/fvSchemes"],
            )
