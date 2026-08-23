from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.persistence.saved_cases import (
    CURRENT_SCHEMA_VERSION,
    SavedCaseVersionError,
    build_saved_case_document,
    default_saved_case_filename,
    read_saved_case,
    saved_case_to_dict,
    upgrade_saved_case_payload,
    write_saved_case,
)
from whrs_orc.solvers.screening_case import OrcHeaterStageInput
from whrs_orc.ui.benchmark_cases import get_benchmark_case


class SavedCaseTests(unittest.TestCase):
    def test_saved_case_roundtrip_preserves_case_inputs(self) -> None:
        benchmark = copy.deepcopy(get_benchmark_case("design_efficiency_target"))

        with tempfile.TemporaryDirectory() as temp_dir:
            target_path = Path(temp_dir) / "design-case.whrs.json"
            write_saved_case(
                target_path,
                benchmark.inputs,
                source_label=benchmark.display_name,
                note=benchmark.summary,
            )
            loaded = read_saved_case(target_path)

        self.assertEqual(loaded.case_inputs.case_name, benchmark.inputs.case_name)
        self.assertEqual(loaded.case_inputs.boiler_mode, benchmark.inputs.boiler_mode)
        self.assertEqual(loaded.case_inputs.boiler_design_driver, benchmark.inputs.boiler_design_driver)
        self.assertEqual(loaded.source_label, benchmark.display_name)
        self.assertEqual(loaded.note, benchmark.summary)

    def test_default_saved_case_filename_slugifies_case_name(self) -> None:
        filename = default_saved_case_filename("Benchmark - Balanced Performance")

        self.assertEqual(filename, "benchmark-balanced-performance.whrs.json")

    def test_saved_case_roundtrip_preserves_orc_heater_stage_inputs(self) -> None:
        benchmark = copy.deepcopy(get_benchmark_case("balanced_performance"))
        benchmark.inputs.orc_heater_stage_count = 2
        benchmark.inputs.orc_heater_stages = [
            OrcHeaterStageInput(stage_name="Preheater", target_wf_outlet_temp_c=130.0),
            OrcHeaterStageInput(stage_name="Vaporizer", target_wf_outlet_temp_c=150.0),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            target_path = Path(temp_dir) / "multistage-case.whrs.json"
            write_saved_case(target_path, benchmark.inputs)
            loaded = read_saved_case(target_path)

        self.assertEqual(loaded.case_inputs.orc_heater_stage_count, 2)
        self.assertEqual(len(loaded.case_inputs.orc_heater_stages), 2)
        self.assertEqual(loaded.case_inputs.orc_heater_stages[0].stage_name, "Preheater")

    def test_saved_case_roundtrip_preserves_net_power_and_dew_inputs(self) -> None:
        benchmark = copy.deepcopy(get_benchmark_case("balanced_performance"))
        benchmark.inputs.motor_efficiency = 0.90
        benchmark.inputs.pump_orc_power_w = 12_000.0
        benchmark.inputs.pump_oil_power_w = 8_000.0
        benchmark.inputs.auto_feed_oil_pump = False
        benchmark.inputs.fan_acc_power_w = 5_000.0
        benchmark.inputs.aux_power_w = 2_000.0
        benchmark.inputs.fuel_sulfur_ppm = 50.0
        benchmark.inputs.so3_ppm = 2.5

        with tempfile.TemporaryDirectory() as temp_dir:
            target_path = Path(temp_dir) / "net-power-case.whrs.json"
            write_saved_case(target_path, benchmark.inputs)
            loaded = read_saved_case(target_path)

        self.assertEqual(loaded.case_inputs.motor_efficiency, 0.90)
        self.assertEqual(loaded.case_inputs.pump_orc_power_w, 12_000.0)
        self.assertEqual(loaded.case_inputs.pump_oil_power_w, 8_000.0)
        self.assertFalse(loaded.case_inputs.auto_feed_oil_pump)
        self.assertEqual(loaded.case_inputs.fuel_sulfur_ppm, 50.0)
        self.assertEqual(loaded.case_inputs.so3_ppm, 2.5)

    def test_unsupported_schema_version_raises(self) -> None:
        document = build_saved_case_document(get_benchmark_case("balanced_performance").inputs)
        payload = saved_case_to_dict(document)
        payload["schema_version"] = "9.9"
        with self.assertRaises(SavedCaseVersionError):
            upgrade_saved_case_payload(payload)
        from whrs_orc.persistence.saved_cases import saved_case_from_dict

        with self.assertRaises(SavedCaseVersionError):
            saved_case_from_dict(payload)

    def test_upgrade_from_schema_1_0_fills_missing_fields(self) -> None:
        document = build_saved_case_document(get_benchmark_case("balanced_performance").inputs)
        payload = saved_case_to_dict(document)
        case_inputs = dict(payload["case_inputs"])
        case_inputs.pop("motor_efficiency")
        case_inputs.pop("auto_feed_oil_pump")
        case_inputs.pop("fuel_sulfur_ppm")
        payload["schema_version"] = "1.0"
        payload["case_inputs"] = case_inputs

        upgraded, notes = upgrade_saved_case_payload(payload)

        self.assertEqual(upgraded["schema_version"], CURRENT_SCHEMA_VERSION)
        self.assertIsNone(upgraded["case_inputs"]["motor_efficiency"])
        self.assertTrue(upgraded["case_inputs"]["auto_feed_oil_pump"])
        self.assertIsNone(upgraded["case_inputs"]["fuel_sulfur_ppm"])
        self.assertGreaterEqual(len(notes), 3)


if __name__ == "__main__":
    unittest.main()
