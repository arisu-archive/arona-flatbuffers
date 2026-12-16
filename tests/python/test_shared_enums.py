import importlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / ".scripts" / "shared_enums.py"
PYTHON_ROOT = ROOT / "python"


def run_shared_enums(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class SharedEnumsScriptTests(unittest.TestCase):
    def make_sample_tree(self, tmp: Path) -> tuple[Path, Path]:
        flat_dir = tmp / ".schema" / "flatdata"
        excel_dir = tmp / ".schema" / "excel"
        flat_dir.mkdir(parents=True)
        excel_dir.mkdir(parents=True)

        # Two genuine shared FlatData enums (one with Python & Go keywords).
        write_text(
            flat_dir / "StatType.fbs",
            "namespace FlatData;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
        )
        write_text(
            flat_dir / "Tag.fbs",
            "namespace FlatData;\n\nenum Tag: int {\n    None = 0,\n    go = 1,\n    if = 2,\n}\n",
        )
        # Identical-content enum in flatdata that is a genuine local namesake in excel (no marker).
        write_text(
            flat_dir / "LocalSame.fbs",
            "namespace FlatData;\n\nenum LocalSame: int {\n    Zero = 0,\n    One = 1,\n}\n",
        )
        # Same-named table in flatdata and excel.
        write_text(
            flat_dir / "SharedTableName.fbs",
            "namespace FlatData;\n\ntable SharedTableName {\n    id: long;\n}\n\nroot_type SharedTableName;\n",
        )

        # Marked foreign FlatData enums emitted in excel.
        write_text(
            excel_dir / "StatType.fbs",
            "// arona-unflatd: source-enum FlatData.StatType\nnamespace MX.Data.Excel;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
        )
        write_text(
            excel_dir / "Tag.fbs",
            "// arona-unflatd: source-enum FlatData.Tag\nnamespace MX.Data.Excel;\n\nenum Tag: int {\n    None = 0,\n    go = 1,\n    if = 2,\n}\n",
        )
        # Genuine local namesake enum with identical content (NO source-enum marker).
        write_text(
            excel_dir / "LocalSame.fbs",
            "namespace MX.Data.Excel;\n\nenum LocalSame: int {\n    Zero = 0,\n    One = 1,\n}\n",
        )
        # Foreign enum from a non-FlatData namespace (must NOT collapse to ../flatdata).
        write_text(
            excel_dir / "OtherEnum.fbs",
            "// arona-unflatd: source-enum Other.OtherEnum\nnamespace MX.Data.Excel;\n\nenum OtherEnum: int {\n    Alpha = 0,\n    Beta = 1,\n}\n",
        )
        # Same-named table in excel.
        write_text(
            excel_dir / "SharedTableName.fbs",
            "namespace MX.Data.Excel;\n\ntable SharedTableName {\n    id: long;\n}\n\nroot_type SharedTableName;\n",
        )
        # Consumer table with multiple imports, scalar & vector references, and local namesake.
        write_text(
            excel_dir / "ConsumerExcel.fbs",
            'include "LocalSame.fbs";\n'
            'include "OtherEnum.fbs";\n'
            'include "StatType.fbs";\n'
            'include "Tag.fbs";\n\n'
            "namespace MX.Data.Excel;\n\n"
            "table ConsumerExcel {\n"
            "    id: long;\n"
            "    primary_stat: StatType;\n"
            "    all_stats: [StatType];\n"
            "    tag: Tag;\n"
            "    tags: [Tag];\n"
            "    local_kind: LocalSame;\n"
            "    local_kinds: [LocalSame];\n"
            "    other_kind: OtherEnum;\n"
            "}\n\n"
            "root_type ConsumerExcel;\n",
        )
        return flat_dir, excel_dir

    def test_canonicalize_collapses_only_marked_flatdata_enums_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            flat_dir, excel_dir = self.make_sample_tree(tmp)

            res = run_shared_enums(
                "canonicalize",
                "--flatdata-dir",
                str(flat_dir),
                "--excel-dir",
                str(excel_dir),
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            # Shared FlatData enum duplicates removed from excel.
            self.assertFalse((excel_dir / "StatType.fbs").exists())
            self.assertFalse((excel_dir / "Tag.fbs").exists())

            # Genuine local namesakes and non-FlatData foreign enums preserved.
            self.assertTrue((excel_dir / "LocalSame.fbs").exists())
            self.assertTrue((excel_dir / "OtherEnum.fbs").exists())
            self.assertTrue((excel_dir / "SharedTableName.fbs").exists())

            consumer = (excel_dir / "ConsumerExcel.fbs").read_text(encoding="utf-8")
            self.assertIn('include "../flatdata/StatType.fbs";', consumer)
            self.assertIn('include "../flatdata/Tag.fbs";', consumer)
            self.assertIn('include "LocalSame.fbs";', consumer)
            self.assertIn('include "OtherEnum.fbs";', consumer)
            self.assertIn("primary_stat: FlatData.StatType;", consumer)
            self.assertIn("all_stats: [FlatData.StatType];", consumer)
            self.assertIn("tag: FlatData.Tag;", consumer)
            self.assertIn("tags: [FlatData.Tag];", consumer)
            self.assertIn("local_kind: LocalSame;", consumer)
            self.assertIn("local_kinds: [LocalSame];", consumer)
            self.assertIn("other_kind: OtherEnum;", consumer)

            # Rerun on already-canonicalized schema tree must be a clean no-op.
            after_first = snapshot_tree(tmp / ".schema")
            res2 = run_shared_enums(
                "canonicalize",
                "--flatdata-dir",
                str(flat_dir),
                "--excel-dir",
                str(excel_dir),
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(snapshot_tree(tmp / ".schema"), after_first)

    def test_export_flat_view_and_generate_aliases_including_keyword_escapes(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            flat_dir, excel_dir = self.make_sample_tree(tmp)
            res = run_shared_enums(
                "canonicalize",
                "--flatdata-dir",
                str(flat_dir),
                "--excel-dir",
                str(excel_dir),
            )
            self.assertEqual(res.returncode, 0, res.stderr)

            flat_view = tmp / "flat-view"
            res_view = run_shared_enums(
                "export-flat-view",
                "--flatdata-dir",
                str(flat_dir),
                "--excel-dir",
                str(excel_dir),
                "--output-dir",
                str(flat_view),
            )
            self.assertEqual(res_view.returncode, 0, res_view.stderr)
            self.assertTrue((flat_view / "StatType.fbs").exists())
            self.assertIn("namespace MX.Data.Excel;", (flat_view / "StatType.fbs").read_text())
            view_consumer = (flat_view / "ConsumerExcel.fbs").read_text(encoding="utf-8")
            self.assertIn('include "StatType.fbs";', view_consumer)
            self.assertIn("primary_stat: StatType;", view_consumer)
            self.assertIn("all_stats: [StatType];", view_consumer)
            self.assertIn("local_kind: LocalSame;", view_consumer)

            # Simulate canonical flatc Go & Python outputs for StatType and Tag (including Go keyword escapes).
            go_flat = tmp / "go" / "flatdata"
            go_excel = tmp / "go" / "excel"
            py_root = tmp / "python"
            write_text(
                go_flat / "StatType.go",
                "package flatdata\n\ntype StatType int32\n\nconst (\n"
                "\tStatTypeNone StatType = 0\n"
                "\tStatTypeAttackPower StatType = 2\n"
                "\tStatTypeMoveSpeed StatType = 13\n"
                ")\n\nvar EnumNamesStatType = map[StatType]string{}\n"
                "var EnumValuesStatType = map[string]StatType{}\n",
            )
            write_text(
                go_flat / "Tag.go",
                "package flatdata\n\ntype Tag int32\n\nconst (\n"
                "\tTagNone Tag = 0\n"
                "\tTaggo_  Tag = 1\n"
                "\tTagif_  Tag = 2\n"
                ")\n\nvar EnumNamesTag = map[Tag]string{}\n"
                "var EnumValuesTag = map[string]Tag{}\n",
            )
            write_text(
                py_root / "FlatData" / "StatType.py",
                "class StatType(object):\n    None_ = 0\n    AttackPower = 2\n    MoveSpeed = 13\n",
            )
            write_text(
                py_root / "FlatData" / "Tag.py",
                "class Tag(object):\n    None_ = 0\n    go = 1\n    if_ = 2\n",
            )

            res_alias = run_shared_enums(
                "generate-aliases",
                "--flatdata-dir",
                str(flat_dir),
                "--excel-dir",
                str(excel_dir),
                "--go-flatdata-dir",
                str(go_flat),
                "--go-excel-dir",
                str(go_excel),
                "--go-module-name",
                "github.com/arisu-archive/arona-flatbuffers/go",
                "--python-dir",
                str(py_root),
            )
            self.assertEqual(res_alias.returncode, 0, res_alias.stderr)

            go_stat = (go_excel / "StatType.go").read_text(encoding="utf-8")
            self.assertIn("type StatType = flatdata.StatType", go_stat)
            self.assertIn("StatTypeAttackPower StatType = flatdata.StatTypeAttackPower", go_stat)
            self.assertIn("var EnumNamesStatType = flatdata.EnumNamesStatType", go_stat)
            self.assertIn("var EnumValuesStatType = flatdata.EnumValuesStatType", go_stat)
            self.assertNotIn("= 2", go_stat)

            go_tag = (go_excel / "Tag.go").read_text(encoding="utf-8")
            self.assertIn("Taggo_  Tag = flatdata.Taggo_", go_tag)
            self.assertIn("Tagif_  Tag = flatdata.Tagif_", go_tag)

            py_stat = (py_root / "MX" / "Data" / "Excel" / "StatType.py").read_text(encoding="utf-8")
            self.assertIn("from FlatData.StatType import StatType", py_stat)
            self.assertFalse((go_excel / "LocalSame.go").exists())
            self.assertFalse((py_root / "MX" / "Data" / "Excel" / "LocalSame.py").exists())

    def test_rejects_missing_and_conflicting_canonical_and_malformed_inputs(self):
        cases = [
            (
                "missing_canonical",
                lambda f, e: (f / "StatType.fbs").unlink(),
            ),
            (
                "conflicting_values",
                lambda f, e: write_text(
                    f / "StatType.fbs",
                    "namespace FlatData;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 99,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "conflicting_underlying_type",
                lambda f, e: write_text(
                    f / "StatType.fbs",
                    "namespace FlatData;\n\nenum StatType: short {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "canonical_is_table",
                lambda f, e: write_text(
                    f / "StatType.fbs",
                    "namespace FlatData;\n\ntable StatType {\n    id: int;\n}\n",
                ),
            ),
            (
                "canonical_wrong_namespace",
                lambda f, e: write_text(
                    f / "StatType.fbs",
                    "namespace Other;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "canonical_itself_has_source_marker",
                lambda f, e: write_text(
                    f / "StatType.fbs",
                    "// arona-unflatd: source-enum Other.StatType\nnamespace FlatData;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "malformed_marker_syntax",
                lambda f, e: write_text(
                    e / "StatType.fbs",
                    "// arona-unflatd: source-enum StatType\nnamespace MX.Data.Excel;\n\nenum StatType: int {\n    None = 0,\n}\n",
                ),
            ),
            (
                "marker_on_second_line",
                lambda f, e: write_text(
                    e / "StatType.fbs",
                    "\n// arona-unflatd: source-enum FlatData.StatType\nnamespace MX.Data.Excel;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "marker_on_table_file",
                lambda f, e: write_text(
                    e / "SharedTableName.fbs",
                    "// arona-unflatd: source-enum FlatData.SharedTableName\nnamespace MX.Data.Excel;\n\ntable SharedTableName {\n    id: long;\n}\n",
                ),
            ),
            (
                "marker_name_mismatch",
                lambda f, e: write_text(
                    e / "StatType.fbs",
                    "// arona-unflatd: source-enum FlatData.OtherStat\nnamespace MX.Data.Excel;\n\nenum StatType: int {\n    None = 0,\n    AttackPower = 2,\n    MoveSpeed = 13,\n}\n",
                ),
            ),
            (
                "path_traversal_include",
                lambda f, e: write_text(
                    e / "ConsumerExcel.fbs",
                    'include "../../etc/passwd.fbs";\nnamespace MX.Data.Excel;\ntable ConsumerExcel {\n    id: long;\n}\n',
                ),
            ),
            (
                "conflicting_local_alongside_canonical_include",
                lambda f, e: (
                    (e / "StatType.fbs").unlink(),
                    (e / "Tag.fbs").unlink(),
                    write_text(
                        e / "StatType.fbs",
                        "namespace MX.Data.Excel;\n\nenum StatType: int {\n    None = 0,\n}\n",
                    ),
                    write_text(
                        e / "ConsumerExcel.fbs",
                        'include "../flatdata/StatType.fbs";\nnamespace MX.Data.Excel;\ntable ConsumerExcel {\n    stat: FlatData.StatType;\n}\n',
                    ),
                ),
            ),
            (
                "unqualified_field_for_canonical_include",
                lambda f, e: (
                    (e / "StatType.fbs").unlink(),
                    (e / "Tag.fbs").unlink(),
                    write_text(
                        e / "ConsumerExcel.fbs",
                        'include "../flatdata/StatType.fbs";\nnamespace MX.Data.Excel;\ntable ConsumerExcel {\n    stat: StatType;\n}\n',
                    ),
                ),
            ),
            (
                "qualified_field_missing_canonical_include",
                lambda f, e: (
                    (e / "StatType.fbs").unlink(),
                    (e / "Tag.fbs").unlink(),
                    write_text(
                        e / "ConsumerExcel.fbs",
                        "namespace MX.Data.Excel;\ntable ConsumerExcel {\n    stat: FlatData.StatType;\n}\n",
                    ),
                ),
            ),
        ]

        for label, mutate in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                flat_dir, excel_dir = self.make_sample_tree(tmp)
                mutate(flat_dir, excel_dir)
                before = snapshot_tree(tmp / ".schema")
                res = run_shared_enums(
                    "canonicalize",
                    "--flatdata-dir",
                    str(flat_dir),
                    "--excel-dir",
                    str(excel_dir),
                )
                self.assertNotEqual(res.returncode, 0, f"expected failure for {label}")
                self.assertIn("shared_enums error:", res.stderr, f"unexpected error for {label}: {res.stderr}")
                self.assertEqual(snapshot_tree(tmp / ".schema"), before, f"partial write on failure for {label}")


class RepositorySharedEnumsContractTests(unittest.TestCase):
    def import_module(self, name: str):
        inserted = False
        py_root = str(PYTHON_ROOT)
        if py_root not in sys.path:
            sys.path.insert(0, py_root)
            inserted = True
        try:
            return importlib.import_module(name)
        finally:
            if inserted and py_root in sys.path:
                sys.path.remove(py_root)

    def test_stat_type_and_sibling_enums_share_identity_and_values(self):
        self.assertFalse((ROOT / ".schema" / "excel" / "StatType.fbs").exists())
        self.assertFalse((ROOT / ".schema" / "excel" / "ConquestConditionType.fbs").exists())
        self.assertFalse((ROOT / ".schema" / "excel" / "MultipleConditionCheckType.fbs").exists())

        flat_stat_mod = self.import_module("FlatData.StatType")
        excel_stat_mod = self.import_module("MX.Data.Excel.StatType")
        self.assertIs(excel_stat_mod.StatType, flat_stat_mod.StatType)
        self.assertEqual(excel_stat_mod.StatType.__module__, "FlatData.StatType")

        stat = excel_stat_mod.StatType
        self.assertEqual(stat.None_, 0)
        self.assertEqual(stat.MaxHP, 1)
        self.assertEqual(stat.AttackPower, 2)
        self.assertEqual(stat.DefensePower, 3)
        self.assertEqual(stat.HealPower, 4)
        self.assertEqual(stat.MoveSpeed, 13)
        for wrong in ("AttackRange", "CriticalRate", "EvasionRate", "Hp", "LifeStealRate", "ShotTime"):
            self.assertFalse(hasattr(stat, wrong), f"unexpected minigame-only StatType.{wrong}")

        for enum_name in ("ConquestConditionType", "MultipleConditionCheckType"):
            flat_mod = self.import_module(f"FlatData.{enum_name}")
            excel_mod = self.import_module(f"MX.Data.Excel.{enum_name}")
            self.assertIs(getattr(excel_mod, enum_name), getattr(flat_mod, enum_name))

    def test_excel_python_object_api_and_registry_round_trip(self):
        try:
            import flatbuffers  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("flatbuffers runtime not installed in bare Python environment")

        stat = self.import_module("MX.Data.Excel.StatType").StatType
        squad = self.import_module("FlatData.SquadType").SquadType
        apc_mod = self.import_module("MX.Data.Excel.ApcSlotDefineExcel")
        raid_mod = self.import_module("MX.Data.Excel.MultiFloorRaidStatChangeExcel")
        helper = self.import_module("MX.Data.Excel.flatdatas_helper")

        apc = apc_mod.ApcSlotDefineExcelT(
            apcSlotDefineId=101,
            apcSlotSquadType01=[squad.Main, squad.Support],
            statType01=stat.AttackPower,
            statType02=stat.MoveSpeed,
        )
        builder = flatbuffers.Builder(0)
        builder.Finish(apc.Pack(builder))
        packed = bytes(builder.Output())
        restored = apc_mod.ApcSlotDefineExcelT.InitFromPackedBuf(packed)
        self.assertEqual(restored.statType01, stat.AttackPower)
        self.assertEqual(restored.statType02, stat.MoveSpeed)
        self.assertEqual(list(restored.apcSlotSquadType01), [squad.Main, squad.Support])
        self.assertIsInstance(helper.get_flat_data_by_name("apcslotdefineexcel"), apc_mod.ApcSlotDefineExcelT)

        raid = raid_mod.MultiFloorRaidStatChangeExcelT(
            statChangeId=202,
            statType=[stat.AttackPower, stat.MoveSpeed],
        )
        builder2 = flatbuffers.Builder(0)
        builder2.Finish(raid.Pack(builder2))
        restored_raid = raid_mod.MultiFloorRaidStatChangeExcelT.InitFromPackedBuf(bytes(builder2.Output()))
        self.assertEqual(list(restored_raid.statType), [stat.AttackPower, stat.MoveSpeed])
        self.assertIsInstance(
            helper.get_flat_data_by_name("multifloorraidstatchangeexcel"),
            raid_mod.MultiFloorRaidStatChangeExcelT,
        )


if __name__ == "__main__":
    unittest.main()
