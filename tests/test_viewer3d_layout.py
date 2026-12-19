from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.models import FluidKind, FluidSpec, PropertyBackend, PropertyModelSpec
from whrs_orc.equipment.contracts import OrcScreeningHeatMode
from whrs_orc.properties.catalog import backend_status
from whrs_orc.solvers.detailed_orc_case import solve_detailed_orc_from_upstream
from whrs_orc.solvers.screening_case import OrcHeaterStageInput, run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.viewer3d import (
    AABB,
    PipeRun3D,
    SupportNode3D,
    Vec3,
    build_plant_scene_spec,
    serialize_scene_spec_json,
    validate_layout,
)


class Viewer3DLayoutTests(unittest.TestCase):
    def test_track_a_single_and_multistage_layouts_have_zero_collisions(self) -> None:
        base_inputs = get_benchmark_case("balanced_performance").inputs
        res_1 = run_screening_case(base_inputs)
        spec_1 = build_plant_scene_spec(base_inputs, res_1)

        self.assertEqual(spec_1.mode, "track_a")
        self.assertFalse(spec_1.recuperated)
        self.assertEqual(validate_layout(spec_1), [])

        # 3-stage ORC heater train
        inputs_3 = replace(
            base_inputs,
            orc_heat_mode=OrcScreeningHeatMode.SCREENING_FROM_OIL_SIDE,
            orc_heater_stage_count=3,
            orc_heater_stages=[
                OrcHeaterStageInput("Preheater", duty_fraction=0.30),
                OrcHeaterStageInput("Evaporator", duty_fraction=0.55),
                OrcHeaterStageInput("Superheater", duty_fraction=0.15),
            ],
        )
        res_3 = run_screening_case(inputs_3)
        spec_3 = build_plant_scene_spec(inputs_3, res_3)
        self.assertEqual(validate_layout(spec_3), [])
        heater_nodes = [eq for eq in spec_3.equipment if eq.kind == "orc_heater_stage"]
        self.assertEqual(len(heater_nodes), 3)
        self.assertEqual([h.label for h in heater_nodes], ["Preheater", "Evaporator", "Superheater"])

        # Strict JSON check (no NaN/Infinity)
        def _reject_nan(val: str) -> None:
            raise ValueError(f"Non-standard JSON constant {val}")

        raw_json = serialize_scene_spec_json(spec_3)
        parsed = json.loads(raw_json, parse_constant=_reject_nan)
        self.assertEqual(parsed["schema_version"], "1.0")
        self.assertEqual(len(parsed["equipment"]), len(spec_3.equipment))

    def test_blocked_case_propagates_status_and_halts_downstream_flow(self) -> None:
        bad_inputs = replace(
            get_benchmark_case("balanced_performance").inputs,
            oil_inlet_temp_c=290.0,
            oil_outlet_temp_c=320.0,
        )
        bad_res = run_screening_case(bad_inputs)
        self.assertTrue(bad_res.boiler_result.blocked_state.blocked)

        spec = build_plant_scene_spec(bad_inputs, bad_res)
        self.assertEqual(validate_layout(spec), [])

        by_id = {eq.equipment_id: eq for eq in spec.equipment}
        self.assertEqual(by_id["whrb"].status, "blocked")
        self.assertIsNotNone(by_id["whrb"].blocked_reason)
        for pipe in spec.pipes:
            self.assertEqual(pipe.flow_speed_norm, 0.0)

    def test_script_json_serialization_escapes_html_tokens(self) -> None:
        malicious = replace(
            get_benchmark_case("balanced_performance").inputs,
            case_name='Evil </script><img src=x onerror="alert(1)"><!-- & test',
        )
        res = run_screening_case(malicious)
        spec = build_plant_scene_spec(malicious, res)
        serialized = serialize_scene_spec_json(spec)
        self.assertNotIn("<", serialized)
        self.assertNotIn(">", serialized)
        self.assertNotIn("&", serialized)
        self.assertIn("\\u003c/script\\u003e", serialized)

    def test_validate_layout_detects_underground_diagonal_and_colliding_geometry(self) -> None:
        base_inputs = get_benchmark_case("balanced_performance").inputs
        res = run_screening_case(base_inputs)
        spec = build_plant_scene_spec(base_inputs, res)

        bad_support = SupportNode3D(
            support_id="bad_underground",
            kind="plinth",
            bounds=AABB(Vec3(0.0, -1.0, 0.0), Vec3(1.0, 0.5, 1.0)),
        )
        first_pipe = spec.pipes[0]
        diagonal_pipe = PipeRun3D(
            pipe_id="bad_diag",
            label="Bad Diagonal",
            fluid_family="oil",
            from_equipment_id=first_pipe.from_equipment_id,
            from_nozzle_id=first_pipe.from_nozzle_id,
            to_equipment_id=first_pipe.to_equipment_id,
            to_nozzle_id=first_pipe.to_nozzle_id,
            waypoints=(first_pipe.waypoints[0], first_pipe.waypoints[-1]),
            radius_m=0.1,
            color_hex="#ffffff",
            flow_speed_norm=0.5,
        )
        # Diagonal between two points that differ in X and Z (use exhaust_in -> whrb vs oil_pump)
        whrb_noz = next(eq for eq in spec.equipment if eq.equipment_id == "whrb").nozzles[2]
        heater_noz = next(eq for eq in spec.equipment if eq.equipment_id == "orc_heater_1").nozzles[2]
        colliding_diag = replace(
            diagonal_pipe,
            from_equipment_id="whrb",
            from_nozzle_id=whrb_noz.nozzle_id,
            to_equipment_id="orc_heater_1",
            to_nozzle_id=heater_noz.nozzle_id,
            waypoints=(whrb_noz.position, Vec3(-6.5, 2.0, -6.0), heater_noz.position),
        )
        bad_spec = replace(spec, supports=spec.supports + (bad_support,), pipes=(colliding_diag,))
        errors = validate_layout(bad_spec)
        self.assertTrue(any("below ground" in err for err in errors))
        self.assertTrue(any("not strictly orthogonal" in err for err in errors))

    @unittest.skipUnless(backend_status()["coolprop"], "CoolProp is required for Track B 3D scene tests")
    def test_track_b_simple_and_recuperated_layouts_pass_validation(self) -> None:
        base_inputs = get_benchmark_case("balanced_performance").inputs
        screening_res = run_screening_case(base_inputs)
        cyclo = FluidSpec(
            fluid_id="cyclopentane",
            display_name="Cyclopentane",
            kind=FluidKind.WORKING_FLUID,
            property_model=PropertyModelSpec(backend_id=PropertyBackend.COOLPROP),
            metadata={"coolprop_name": "Cyclopentane"},
        )

        for recup_eff, expect_recup in [(0.0, False), (0.60, True)]:
            detailed_res = solve_detailed_orc_from_upstream(
                screening_res.boiler_result,
                screening_res.loop_result,
                working_fluid=cyclo,
                evaporator_pressure_pa=1_400_000.0,
                condenser_pressure_pa=150_000.0,
                superheat_delta_t_k=15.0,
                recuperator_effectiveness=recup_eff,
                oil_return_temp_k=base_inputs.oil_inlet_temp_c + 273.15,
            )
            self.assertFalse(detailed_res.blocked_state.blocked)
            spec = build_plant_scene_spec(base_inputs, screening_res, detailed_orc_result=detailed_res)
            self.assertEqual(spec.mode, "track_b")
            self.assertEqual(spec.recuperated, expect_recup)
            self.assertEqual(spec.fluid_classification, "dry")
            self.assertEqual(validate_layout(spec), [])
            has_recup_node = any(eq.equipment_id == "recuperator" for eq in spec.equipment)
            self.assertEqual(has_recup_node, expect_recup)
            heater_labels = [eq.label for eq in spec.equipment if eq.kind == "orc_heater_stage"]
            self.assertEqual(heater_labels, ["Preheater", "Evaporator", "Superheater"])


if __name__ == "__main__":
    unittest.main()
