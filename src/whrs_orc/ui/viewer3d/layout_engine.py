from __future__ import annotations

import math
from typing import Any

from whrs_orc.ui.viewer3d.scene_contract import (
    AABB,
    SCHEMA_VERSION,
    CameraPreset3D,
    EquipmentNode3D,
    NozzlePort3D,
    PipeRun3D,
    PlantSceneSpec,
    SupportNode3D,
    TelemetryItem3D,
    Vec3,
)


def _dist(a: Vec3, b: Vec3) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _is_finite_vec(v: Vec3) -> bool:
    return math.isfinite(v.x) and math.isfinite(v.y) and math.isfinite(v.z)


def _plinth(support_id: str, equipment_id: str, center_x: float, center_z: float, width_x: float, height_y: float, depth_z: float) -> SupportNode3D:
    hx = 0.5 * width_x
    hz = 0.5 * depth_z
    return SupportNode3D(
        support_id=support_id,
        kind="plinth",
        bounds=AABB(
            min_pt=Vec3(center_x - hx, 0.0, center_z - hz),
            max_pt=Vec3(center_x + hx, height_y, center_z + hz),
        ),
        attached_equipment_id=equipment_id,
    )


def generate_plant_layout(
    *,
    case_name: str,
    mode: str,
    app_version: str,
    headline: str,
    fluid_classification: str | None,
    heater_stage_labels: list[str],
    include_recuperator: bool,
    whrb_scale_factor: float = 1.0,
    statuses: dict[str, tuple[str, str]],
    telemetries: dict[str, tuple[TelemetryItem3D, ...]],
    warnings_map: dict[str, tuple[str, ...]],
    blocked_map: dict[str, str | None],
    pipe_colors: dict[str, str],
    pipe_speeds: dict[str, float],
    qt_profile: tuple[dict[str, float], ...] = (),
    state_points: tuple[dict[str, Any], ...] = (),
) -> PlantSceneSpec:
    """Generate a deterministic, collision-free 3D layout for the WHRS-ORC plant."""
    if not heater_stage_labels:
        heater_stage_labels = ["ORC Heater"]

    scale = max(0.85, min(1.25, whrb_scale_factor))
    n_stages = len(heater_stage_labels)

    def _status(eq_id: str) -> tuple[str, str]:
        return statuses.get(eq_id, ("idle", "#8d99a6"))

    def _tel(eq_id: str) -> tuple[TelemetryItem3D, ...]:
        return telemetries.get(eq_id, ())

    def _warn(eq_id: str) -> tuple[str, ...]:
        return warnings_map.get(eq_id, ())

    def _blk(eq_id: str) -> str | None:
        return blocked_map.get(eq_id)

    equipment: list[EquipmentNode3D] = []
    supports: list[SupportNode3D] = []
    pipes: list[PipeRun3D] = []

    # 1. Exhaust Source (-13.5, 2.5, -6.0)
    exh_pos = Vec3(-13.5, 2.5, -6.0)
    exh_dim = Vec3(3.0, 2.6, 2.8)
    exh_nozzles = (
        NozzlePort3D("exh_out", "exhaust_source", "Turbine Exhaust Outlet", Vec3(-12.0, 2.5, -6.0), Vec3(1.0, 0.0, 0.0)),
    )
    st, col = _status("exhaust_source")
    equipment.append(
        EquipmentNode3D("exhaust_source", "exhaust_source", "Gas Turbine Exhaust", exh_pos, exh_dim, st, col, exh_nozzles, _tel("exhaust_source"), _warn("exhaust_source"), _blk("exhaust_source"))
    )
    supports.append(_plinth("sup_exhaust", "exhaust_source", exh_pos.x, exh_pos.z, exh_dim.x, 1.2, exh_dim.z))

    # 2. Waste Heat Recovery Boiler (-6.5, 3.0, -6.0)
    whrb_w = round(4.8 * scale, 3)
    whrb_pos = Vec3(-6.5, 3.0, -6.0)
    whrb_dim = Vec3(whrb_w, 3.8, 3.4)
    whrb_half_x = 0.5 * whrb_w
    whrb_nozzles = (
        NozzlePort3D("exh_in", "whrb", "Exhaust Inlet", Vec3(whrb_pos.x - whrb_half_x, 2.5, -6.0), Vec3(-1.0, 0.0, 0.0)),
        NozzlePort3D("stack_out", "whrb", "Stack Exit", Vec3(whrb_pos.x, 4.9, -6.0), Vec3(0.0, 1.0, 0.0)),
        NozzlePort3D("oil_hot_out", "whrb", "Hot Oil Outlet", Vec3(whrb_pos.x + 1.2, 3.6, -7.7), Vec3(0.0, 0.0, -1.0)),
        NozzlePort3D("oil_cold_in", "whrb", "Cold Oil Return", Vec3(whrb_pos.x - 1.2, 2.2, -4.3), Vec3(0.0, 0.0, 1.0)),
    )
    st, col = _status("whrb")
    equipment.append(
        EquipmentNode3D("whrb", "whrb", "Waste Heat Boiler", whrb_pos, whrb_dim, st, col, whrb_nozzles, _tel("whrb"), _warn("whrb"), _blk("whrb"))
    )
    supports.append(_plinth("sup_whrb", "whrb", whrb_pos.x, whrb_pos.z, whrb_w, 1.1, whrb_dim.z))

    # 3. Exhaust Stack directly seated on top of WHRB (y=4.9 .. 11.5)
    stack_pos = Vec3(-6.5, 8.2, -6.0)
    stack_dim = Vec3(1.4, 6.6, 1.4)
    stack_nozzles = (
        NozzlePort3D("stack_in", "stack", "Stack Base", Vec3(-6.5, 4.9, -6.0), Vec3(0.0, -1.0, 0.0)),
    )
    st, col = _status("stack")
    equipment.append(
        EquipmentNode3D("stack", "stack", "Exhaust Stack", stack_pos, stack_dim, st, col, stack_nozzles, _tel("stack"), _warn("stack"), _blk("stack"))
    )

    # 4. Thermal-Oil Pump (-2.5, 1.3, -0.5)
    oil_pump_pos = Vec3(-2.5, 1.3, -0.5)
    oil_pump_dim = Vec3(2.0, 1.4, 1.4)
    oil_pump_nozzles = (
        NozzlePort3D("oil_suction", "oil_pump", "Oil Suction", Vec3(-1.5, 1.3, -0.5), Vec3(1.0, 0.0, 0.0)),
        NozzlePort3D("oil_discharge", "oil_pump", "Oil Discharge", Vec3(-3.5, 1.3, -0.5), Vec3(-1.0, 0.0, 0.0)),
    )
    st, col = _status("oil_pump")
    equipment.append(
        EquipmentNode3D("oil_pump", "oil_pump", "Thermal-Oil Pump", oil_pump_pos, oil_pump_dim, st, col, oil_pump_nozzles, _tel("oil_pump"), _warn("oil_pump"), _blk("oil_pump"))
    )
    supports.append(_plinth("sup_oil_pump", "oil_pump", oil_pump_pos.x, oil_pump_pos.z, oil_pump_dim.x, 0.6, oil_pump_dim.z))

    # 5. ORC Heater Stages (1..N along z=-6.0, x=2.0 + 3.8*(i-1))
    heater_centers: list[float] = []
    heater_dim = Vec3(2.4, 2.0, 2.2)
    for idx, stage_label in enumerate(heater_stage_labels, start=1):
        hx = 2.0 + (idx - 1) * 3.8
        heater_centers.append(hx)
        eq_id = f"orc_heater_{idx}"
        h_pos = Vec3(hx, 2.1, -6.0)
        nozzles_list: list[NozzlePort3D] = [
            NozzlePort3D("wf_in", eq_id, "WF Inlet", Vec3(hx - 1.2, 2.1, -6.0), Vec3(-1.0, 0.0, 0.0)),
            NozzlePort3D("wf_out", eq_id, "WF Outlet", Vec3(hx + 1.2, 2.1, -6.0), Vec3(1.0, 0.0, 0.0)),
        ]
        # Oil enters on north face (+0.5 if receiving from upstream or hottest stage, exits -0.5 or south if stage 1)
        if idx == n_stages:
            nozzles_list.append(NozzlePort3D("oil_in", eq_id, "Hot Oil In", Vec3(hx + 0.5, 2.4, -7.1), Vec3(0.0, 0.0, -1.0)))
        else:
            nozzles_list.append(NozzlePort3D("oil_in", eq_id, "Oil In", Vec3(hx + 0.5, 2.4, -7.1), Vec3(0.0, 0.0, -1.0)))

        if idx == 1:
            nozzles_list.append(NozzlePort3D("oil_out", eq_id, "Cold Oil Out", Vec3(hx, 2.1, -4.9), Vec3(0.0, 0.0, 1.0)))
        else:
            nozzles_list.append(NozzlePort3D("oil_out", eq_id, "Oil Out", Vec3(hx - 0.5, 2.4, -7.1), Vec3(0.0, 0.0, -1.0)))

        st, col = _status(eq_id)
        equipment.append(
            EquipmentNode3D(eq_id, "orc_heater_stage", stage_label, h_pos, heater_dim, st, col, tuple(nozzles_list), _tel(eq_id), _warn(eq_id), _blk(eq_id))
        )
        supports.append(_plinth(f"sup_{eq_id}", eq_id, h_pos.x, h_pos.z, heater_dim.x, 1.1, heater_dim.z))

    last_heater_x = heater_centers[-1]

    # 6. Optional Recuperator (Track B)
    if include_recuperator:
        rec_pos = Vec3(6.0, 2.1, 2.0)
        rec_dim = Vec3(2.6, 1.8, 1.8)
        rec_nozzles = (
            NozzlePort3D("cold_in", "recuperator", "Cold WF In", Vec3(4.7, 1.8, 2.0), Vec3(-1.0, 0.0, 0.0)),
            NozzlePort3D("cold_out", "recuperator", "Preheated WF Out", Vec3(6.0, 2.1, 1.1), Vec3(0.0, 0.0, -1.0)),
            NozzlePort3D("hot_in", "recuperator", "Turbine Exhaust In", Vec3(7.3, 2.4, 2.0), Vec3(1.0, 0.0, 0.0)),
            NozzlePort3D("hot_out", "recuperator", "Cooled Vapor Out", Vec3(6.0, 2.1, 2.9), Vec3(0.0, 0.0, 1.0)),
        )
        st, col = _status("recuperator")
        equipment.append(
            EquipmentNode3D("recuperator", "recuperator", "Internal Recuperator", rec_pos, rec_dim, st, col, rec_nozzles, _tel("recuperator"), _warn("recuperator"), _blk("recuperator"))
        )
        supports.append(_plinth("sup_recuperator", "recuperator", rec_pos.x, rec_pos.z, rec_dim.x, 1.2, rec_dim.z))

    # 7. ORC Turbine & Generator
    turb_x = max(16.0, last_heater_x + 4.5)
    turb_pos = Vec3(turb_x, 2.4, 6.0)
    turb_dim = Vec3(2.8, 2.4, 2.4)
    turb_nozzles = (
        NozzlePort3D("vapor_in", "turbine", "Vapor Inlet", Vec3(turb_x - 1.4, 2.4, 6.0), Vec3(-1.0, 0.0, 0.0)),
        NozzlePort3D("vapor_out", "turbine", "Exhaust Outlet", Vec3(turb_x - 0.5, 3.6, 6.0), Vec3(0.0, 1.0, 0.0)),
    )
    st, col = _status("turbine")
    equipment.append(
        EquipmentNode3D("turbine", "turbine", "ORC Turbine", turb_pos, turb_dim, st, col, turb_nozzles, _tel("turbine"), _warn("turbine"), _blk("turbine"))
    )
    supports.append(_plinth("sup_turbine", "turbine", turb_pos.x, turb_pos.z, turb_dim.x, 1.2, turb_dim.z))

    gen_x = turb_x + 3.8
    gen_pos = Vec3(gen_x, 2.2, 6.0)
    gen_dim = Vec3(2.6, 2.0, 2.0)
    st, col = _status("generator")
    equipment.append(
        EquipmentNode3D("generator", "generator", "Electric Generator", gen_pos, gen_dim, st, col, (), _tel("generator"), _warn("generator"), _blk("generator"))
    )
    supports.append(_plinth("sup_generator", "generator", gen_pos.x, gen_pos.z, gen_dim.x, 1.2, gen_dim.z))

    # 8. Air-Cooled Condenser (elevated on 4 corner columns y=0..2.8)
    cond_pos = Vec3(6.0, 4.1, 8.0)
    cond_dim = Vec3(6.0, 2.6, 3.4)
    cond_nozzles = (
        NozzlePort3D("vapor_in_east", "condenser", "Exhaust Vapor In", Vec3(9.0, 4.1, 8.0), Vec3(1.0, 0.0, 0.0)),
        NozzlePort3D("vapor_in_north", "condenser", "Recuperated Vapor In", Vec3(6.0, 4.1, 6.3), Vec3(0.0, 0.0, -1.0)),
        NozzlePort3D("condensate_out", "condenser", "Liquid Condensate Out", Vec3(3.0, 3.4, 8.0), Vec3(-1.0, 0.0, 0.0)),
    )
    st, col = _status("condenser")
    equipment.append(
        EquipmentNode3D("condenser", "condenser", "Air-Cooled Condenser", cond_pos, cond_dim, st, col, cond_nozzles, _tel("condenser"), _warn("condenser"), _blk("condenser"))
    )
    for c_idx, (cx, cz) in enumerate([(3.25, 6.55), (8.75, 6.55), (3.25, 9.45), (8.75, 9.45)], start=1):
        supports.append(
            SupportNode3D(
                support_id=f"sup_cond_col_{c_idx}",
                kind="column",
                bounds=AABB(Vec3(cx - 0.25, 0.0, cz - 0.25), Vec3(cx + 0.25, 2.8, cz + 0.25)),
                attached_equipment_id="condenser",
            )
        )

    # 9. ORC Feed Pump (-0.5, 1.2, 6.0)
    orc_pump_pos = Vec3(-0.5, 1.2, 6.0)
    orc_pump_dim = Vec3(1.8, 1.2, 1.2)
    orc_pump_nozzles = (
        NozzlePort3D("wf_suction", "orc_pump", "Pump Suction", Vec3(-0.5, 1.8, 6.0), Vec3(0.0, 1.0, 0.0)),
        NozzlePort3D("wf_discharge", "orc_pump", "Pump Discharge", Vec3(-0.5, 1.2, 5.4), Vec3(0.0, 0.0, -1.0)),
    )
    st, col = _status("orc_pump")
    equipment.append(
        EquipmentNode3D("orc_pump", "orc_pump", "ORC Feed Pump", orc_pump_pos, orc_pump_dim, st, col, orc_pump_nozzles, _tel("orc_pump"), _warn("orc_pump"), _blk("orc_pump"))
    )
    supports.append(_plinth("sup_orc_pump", "orc_pump", orc_pump_pos.x, orc_pump_pos.z, orc_pump_dim.x, 0.6, orc_pump_dim.z))

    # --- Piping (strictly orthogonal, nozzle-to-nozzle) ---
    def _col(key: str, default: str = "#64748b") -> str:
        return pipe_colors.get(key, default)

    def _spd(key: str) -> float:
        return max(0.0, min(1.0, pipe_speeds.get(key, 0.0)))

    # Exhaust duct: exhaust_source -> whrb
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_exhaust_in",
            label="Exhaust Gas Duct",
            fluid_family="exhaust",
            from_equipment_id="exhaust_source",
            from_nozzle_id="exh_out",
            to_equipment_id="whrb",
            to_nozzle_id="exh_in",
            waypoints=(Vec3(-12.0, 2.5, -6.0), Vec3(whrb_pos.x - whrb_half_x, 2.5, -6.0)),
            radius_m=0.45,
            color_hex=_col("exhaust_in", "#c92228"),
            flow_speed_norm=_spd("exhaust_in"),
        )
    )

    # Hot thermal oil: whrb -> north corridor z=-9.5 -> hottest heater (stage N)
    last_hx = heater_centers[-1]
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_oil_hot_supply",
            label="Hot Thermal Oil Supply",
            fluid_family="oil",
            from_equipment_id="whrb",
            from_nozzle_id="oil_hot_out",
            to_equipment_id=f"orc_heater_{n_stages}",
            to_nozzle_id="oil_in",
            waypoints=(
                Vec3(whrb_pos.x + 1.2, 3.6, -7.7),
                Vec3(whrb_pos.x + 1.2, 3.6, -9.5),
                Vec3(last_hx + 0.5, 3.6, -9.5),
                Vec3(last_hx + 0.5, 2.4, -9.5),
                Vec3(last_hx + 0.5, 2.4, -7.1),
            ),
            radius_m=0.16,
            color_hex=_col("oil_hot", "#6128b5"),
            flow_speed_norm=_spd("oil_hot"),
        )
    )

    # Countercurrent oil cascade across stages N -> N-1 -> ... -> 1
    for idx in range(n_stages, 1, -1):
        hx_src = heater_centers[idx - 1]
        hx_dst = heater_centers[idx - 2]
        pipes.append(
            PipeRun3D(
                pipe_id=f"pipe_oil_cascade_{idx}_{idx - 1}",
                label=f"Thermal Oil Stage {idx} to {idx - 1}",
                fluid_family="oil",
                from_equipment_id=f"orc_heater_{idx}",
                from_nozzle_id="oil_out",
                to_equipment_id=f"orc_heater_{idx - 1}",
                to_nozzle_id="oil_in",
                waypoints=(
                    Vec3(hx_src - 0.5, 2.4, -7.1),
                    Vec3(hx_src - 0.5, 2.4, -8.3),
                    Vec3(hx_dst + 0.5, 2.4, -8.3),
                    Vec3(hx_dst + 0.5, 2.4, -7.1),
                ),
                radius_m=0.14,
                color_hex=_col("oil_mid", "#8b5cf6"),
                flow_speed_norm=_spd("oil_hot"),
            )
        )

    # Cold oil return: stage 1 -> oil_pump
    first_hx = heater_centers[0]
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_oil_to_pump",
            label="Cooled Oil to Pump",
            fluid_family="oil",
            from_equipment_id="orc_heater_1",
            from_nozzle_id="oil_out",
            to_equipment_id="oil_pump",
            to_nozzle_id="oil_suction",
            waypoints=(
                Vec3(first_hx, 2.1, -4.9),
                Vec3(first_hx, 2.1, -0.5),
                Vec3(first_hx, 1.3, -0.5),
                Vec3(-1.5, 1.3, -0.5),
            ),
            radius_m=0.16,
            color_hex=_col("oil_cold", "#d8c8ff"),
            flow_speed_norm=_spd("oil_cold"),
        )
    )

    # oil_pump -> whrb return
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_oil_return_whrb",
            label="Oil Return to Boiler",
            fluid_family="oil",
            from_equipment_id="oil_pump",
            from_nozzle_id="oil_discharge",
            to_equipment_id="whrb",
            to_nozzle_id="oil_cold_in",
            waypoints=(
                Vec3(-3.5, 1.3, -0.5),
                Vec3(whrb_pos.x - 1.2, 1.3, -0.5),
                Vec3(whrb_pos.x - 1.2, 2.2, -0.5),
                Vec3(whrb_pos.x - 1.2, 2.2, -4.3),
            ),
            radius_m=0.16,
            color_hex=_col("oil_cold", "#d8c8ff"),
            flow_speed_norm=_spd("oil_cold"),
        )
    )

    # Condenser -> ORC pump
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_wf_cond_to_pump",
            label="Condensate to ORC Pump",
            fluid_family="working_fluid",
            from_equipment_id="condenser",
            from_nozzle_id="condensate_out",
            to_equipment_id="orc_pump",
            to_nozzle_id="wf_suction",
            waypoints=(
                Vec3(3.0, 3.4, 8.0),
                Vec3(-0.5, 3.4, 8.0),
                Vec3(-0.5, 3.4, 6.0),
                Vec3(-0.5, 1.8, 6.0),
            ),
            radius_m=0.14,
            color_hex=_col("wf_cold", "#9feaf0"),
            flow_speed_norm=_spd("wf_cold"),
        )
    )

    # ORC pump -> (optional recuperator) -> heater stage 1
    if include_recuperator:
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_pump_to_recup",
                label="Liquid WF to Recuperator",
                fluid_family="working_fluid",
                from_equipment_id="orc_pump",
                from_nozzle_id="wf_discharge",
                to_equipment_id="recuperator",
                to_nozzle_id="cold_in",
                waypoints=(
                    Vec3(-0.5, 1.2, 5.4),
                    Vec3(-0.5, 1.2, 4.6),
                    Vec3(-0.5, 1.8, 4.6),
                    Vec3(-0.5, 1.8, 2.0),
                    Vec3(4.7, 1.8, 2.0),
                ),
                radius_m=0.14,
                color_hex=_col("wf_cold", "#9feaf0"),
                flow_speed_norm=_spd("wf_cold"),
            )
        )
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_recup_to_heater",
                label="Preheated WF to Heater Train",
                fluid_family="working_fluid",
                from_equipment_id="recuperator",
                from_nozzle_id="cold_out",
                to_equipment_id="orc_heater_1",
                to_nozzle_id="wf_in",
                waypoints=(
                    Vec3(6.0, 2.1, 1.1),
                    Vec3(6.0, 2.1, -2.5),
                    Vec3(-0.2, 2.1, -2.5),
                    Vec3(-0.2, 2.1, -6.0),
                    Vec3(first_hx - 1.2, 2.1, -6.0),
                ),
                radius_m=0.14,
                color_hex=_col("wf_mid", "#b9cc82"),
                flow_speed_norm=_spd("wf_cold"),
            )
        )
    else:
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_pump_to_heater",
                label="Liquid WF to Heater Train",
                fluid_family="working_fluid",
                from_equipment_id="orc_pump",
                from_nozzle_id="wf_discharge",
                to_equipment_id="orc_heater_1",
                to_nozzle_id="wf_in",
                waypoints=(
                    Vec3(-0.5, 1.2, 5.4),
                    Vec3(-0.5, 1.2, -6.0),
                    Vec3(-0.5, 2.1, -6.0),
                    Vec3(first_hx - 1.2, 2.1, -6.0),
                ),
                radius_m=0.14,
                color_hex=_col("wf_cold", "#9feaf0"),
                flow_speed_norm=_spd("wf_cold"),
            )
        )

    # Heater stage 1 -> 2 -> ... -> N series flow
    for idx in range(1, n_stages):
        hx_src = heater_centers[idx - 1]
        hx_dst = heater_centers[idx]
        pipes.append(
            PipeRun3D(
                pipe_id=f"pipe_wf_stage_{idx}_{idx + 1}",
                label=f"WF Stage {idx} to {idx + 1}",
                fluid_family="working_fluid",
                from_equipment_id=f"orc_heater_{idx}",
                from_nozzle_id="wf_out",
                to_equipment_id=f"orc_heater_{idx + 1}",
                to_nozzle_id="wf_in",
                waypoints=(Vec3(hx_src + 1.2, 2.1, -6.0), Vec3(hx_dst - 1.2, 2.1, -6.0)),
                radius_m=0.16,
                color_hex=_col("wf_mid", "#c7b84e"),
                flow_speed_norm=_spd("wf_hot"),
            )
        )

    # Heater N -> Turbine
    pipes.append(
        PipeRun3D(
            pipe_id="pipe_wf_heater_to_turbine",
            label="HP Vapor to Turbine",
            fluid_family="working_fluid",
            from_equipment_id=f"orc_heater_{n_stages}",
            from_nozzle_id="wf_out",
            to_equipment_id="turbine",
            to_nozzle_id="vapor_in",
            waypoints=(
                Vec3(last_hx + 1.2, 2.1, -6.0),
                Vec3(turb_x - 2.2, 2.1, -6.0),
                Vec3(turb_x - 2.2, 2.4, -6.0),
                Vec3(turb_x - 2.2, 2.4, 6.0),
                Vec3(turb_x - 1.4, 2.4, 6.0),
            ),
            radius_m=0.18,
            color_hex=_col("wf_hot", "#d8a315"),
            flow_speed_norm=_spd("wf_hot"),
        )
    )

    # Turbine -> (optional recuperator) -> Condenser
    if include_recuperator:
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_turb_to_recup",
                label="LP Exhaust Vapor to Recuperator",
                fluid_family="working_fluid",
                from_equipment_id="turbine",
                from_nozzle_id="vapor_out",
                to_equipment_id="recuperator",
                to_nozzle_id="hot_in",
                waypoints=(
                    Vec3(turb_x - 0.5, 3.6, 6.0),
                    Vec3(turb_x - 0.5, 4.0, 6.0),
                    Vec3(turb_x - 0.5, 4.0, 2.0),
                    Vec3(8.5, 4.0, 2.0),
                    Vec3(8.5, 2.4, 2.0),
                    Vec3(7.3, 2.4, 2.0),
                ),
                radius_m=0.20,
                color_hex=_col("wf_exhaust", "#c7b84e"),
                flow_speed_norm=_spd("wf_hot"),
            )
        )
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_recup_to_cond",
                label="Recuperated Vapor to Condenser",
                fluid_family="working_fluid",
                from_equipment_id="recuperator",
                from_nozzle_id="hot_out",
                to_equipment_id="condenser",
                to_nozzle_id="vapor_in_north",
                waypoints=(
                    Vec3(6.0, 2.1, 2.9),
                    Vec3(6.0, 2.1, 4.8),
                    Vec3(6.0, 4.1, 4.8),
                    Vec3(6.0, 4.1, 6.3),
                ),
                radius_m=0.20,
                color_hex=_col("wf_mid", "#9feaf0"),
                flow_speed_norm=_spd("wf_hot"),
            )
        )
    else:
        pipes.append(
            PipeRun3D(
                pipe_id="pipe_wf_turb_to_cond",
                label="Turbine Exhaust to Condenser",
                fluid_family="working_fluid",
                from_equipment_id="turbine",
                from_nozzle_id="vapor_out",
                to_equipment_id="condenser",
                to_nozzle_id="vapor_in_east",
                waypoints=(
                    Vec3(turb_x - 0.5, 3.6, 6.0),
                    Vec3(turb_x - 0.5, 4.1, 6.0),
                    Vec3(turb_x - 0.5, 4.1, 8.0),
                    Vec3(9.0, 4.1, 8.0),
                ),
                radius_m=0.22,
                color_hex=_col("wf_exhaust", "#c7b84e"),
                flow_speed_norm=_spd("wf_hot"),
            )
        )

    # Dynamic Camera Presets from scene bounding box
    all_aabbs = [eq.aabb for eq in equipment]
    min_x = min(b.min_pt.x for b in all_aabbs)
    max_x = max(b.max_pt.x for b in all_aabbs)
    min_z = min(b.min_pt.z for b in all_aabbs)
    max_z = max(b.max_pt.z for b in all_aabbs)
    cx = 0.5 * (min_x + max_x)
    cz = 0.5 * (min_z + max_z)
    span = max(max_x - min_x, max_z - min_z, 20.0)

    camera_presets = (
        CameraPreset3D("iso", "Genel Izometrik", Vec3(cx + 0.65 * span, 0.58 * span, cz + 0.95 * span), Vec3(cx, 2.2, cz)),
        CameraPreset3D("top", "Ustten Plan", Vec3(cx, 1.15 * span, cz + 0.5), Vec3(cx, 1.5, cz)),
        CameraPreset3D("boiler", "Kazan & Yag", Vec3(-6.0, 9.5, 8.0), Vec3(-5.5, 2.8, -5.5)),
        CameraPreset3D("orc", "ORC Guc Blogu", Vec3(last_heater_x + 4.0, 9.0, 19.0), Vec3(7.0, 2.5, 3.0)),
    )

    return PlantSceneSpec(
        schema_version=SCHEMA_VERSION,
        case_name=case_name,
        mode=mode,
        app_version=app_version,
        headline=headline,
        fluid_classification=fluid_classification,
        recuperated=include_recuperator,
        equipment=tuple(equipment),
        supports=tuple(supports),
        pipes=tuple(pipes),
        camera_presets=camera_presets,
        qt_profile=qt_profile,
        state_points=state_points,
    )


def validate_layout(spec: PlantSceneSpec) -> list[str]:
    """Validate 3D layout geometry, ground clearance, nozzle continuity, and AABB collisions."""
    errors: list[str] = []
    eq_by_id = {eq.equipment_id: eq for eq in spec.equipment}

    # 1. Ground & finiteness checks on equipment and supports
    for eq in spec.equipment:
        if not (_is_finite_vec(eq.position) and _is_finite_vec(eq.dimensions)):
            errors.append(f"Equipment `{eq.equipment_id}` has non-finite coordinates or dimensions.")
            continue
        if eq.dimensions.x <= 0.0 or eq.dimensions.y <= 0.0 or eq.dimensions.z <= 0.0:
            errors.append(f"Equipment `{eq.equipment_id}` has non-positive dimensions.")
        if eq.aabb.min_pt.y < -1e-6:
            errors.append(f"Equipment `{eq.equipment_id}` extends below ground (min_y={eq.aabb.min_pt.y:.3f}).")

    for sup in spec.supports:
        if not (_is_finite_vec(sup.bounds.min_pt) and _is_finite_vec(sup.bounds.max_pt)):
            errors.append(f"Support `{sup.support_id}` has non-finite bounds.")
            continue
        if sup.bounds.min_pt.y < -1e-6:
            errors.append(f"Support `{sup.support_id}` extends below ground (min_y={sup.bounds.min_pt.y:.3f}).")

    # 2. Equipment-vs-Equipment interior intersection check
    eq_list = spec.equipment
    for i in range(len(eq_list)):
        for j in range(i + 1, len(eq_list)):
            a, b = eq_list[i], eq_list[j]
            if a.aabb.intersects(b.aabb, margin=-1e-4):
                errors.append(f"Equipment `{a.equipment_id}` intersects `{b.equipment_id}`.")

    # 3. Equipment-vs-Support interior check (allows touching at attached faces)
    for eq in spec.equipment:
        for sup in spec.supports:
            if eq.aabb.intersects(sup.bounds, margin=-1e-4):
                errors.append(f"Equipment `{eq.equipment_id}` intersects support `{sup.support_id}`.")

    # 4. Pipe continuity, orthogonality, ground clearance, and collision checks
    for pipe in spec.pipes:
        if len(pipe.waypoints) < 2:
            errors.append(f"Pipe `{pipe.pipe_id}` has fewer than 2 waypoints.")
            continue
        if any(not _is_finite_vec(pt) for pt in pipe.waypoints):
            errors.append(f"Pipe `{pipe.pipe_id}` contains non-finite waypoints.")
            continue

        src_eq = eq_by_id.get(pipe.from_equipment_id)
        dst_eq = eq_by_id.get(pipe.to_equipment_id)
        if src_eq is None or dst_eq is None:
            errors.append(f"Pipe `{pipe.pipe_id}` references missing endpoint equipment.")
            continue

        src_noz = {n.nozzle_id: n for n in src_eq.nozzles}.get(pipe.from_nozzle_id)
        dst_noz = {n.nozzle_id: n for n in dst_eq.nozzles}.get(pipe.to_nozzle_id)
        if src_noz is None or dst_noz is None:
            errors.append(f"Pipe `{pipe.pipe_id}` references missing nozzle port.")
            continue

        if _dist(pipe.waypoints[0], src_noz.position) > 1e-5:
            errors.append(f"Pipe `{pipe.pipe_id}` start does not match nozzle `{pipe.from_equipment_id}.{pipe.from_nozzle_id}`.")
        if _dist(pipe.waypoints[-1], dst_noz.position) > 1e-5:
            errors.append(f"Pipe `{pipe.pipe_id}` end does not match nozzle `{pipe.to_equipment_id}.{pipe.to_nozzle_id}`.")

        for seg_idx in range(len(pipe.waypoints) - 1):
            p1 = pipe.waypoints[seg_idx]
            p2 = pipe.waypoints[seg_idx + 1]
            dx = abs(p2.x - p1.x)
            dy = abs(p2.y - p1.y)
            dz = abs(p2.z - p1.z)
            axes_changed = sum(1 for d in (dx, dy, dz) if d > 1e-6)
            if axes_changed != 1:
                errors.append(f"Pipe `{pipe.pipe_id}` segment {seg_idx} is not strictly orthogonal.")
                continue
            seg_len = dx + dy + dz
            if seg_len < 0.05:
                errors.append(f"Pipe `{pipe.pipe_id}` segment {seg_idx} is too short ({seg_len:.4f} m).")

            if min(p1.y, p2.y) - pipe.radius_m < -1e-6:
                errors.append(f"Pipe `{pipe.pipe_id}` segment {seg_idx} dips below ground.")

            r = pipe.radius_m
            seg_box = AABB(
                min_pt=Vec3(min(p1.x, p2.x) - r, min(p1.y, p2.y) - r, min(p1.z, p2.z) - r),
                max_pt=Vec3(max(p1.x, p2.x) + r, max(p1.y, p2.y) + r, max(p1.z, p2.z) + r),
            )
            for eq in spec.equipment:
                is_endpoint_stub = (
                    (seg_idx == 0 and eq.equipment_id == pipe.from_equipment_id)
                    or (seg_idx == len(pipe.waypoints) - 2 and eq.equipment_id == pipe.to_equipment_id)
                )
                if is_endpoint_stub:
                    continue
                if seg_box.intersects(eq.aabb, margin=-1e-3):
                    errors.append(f"Pipe `{pipe.pipe_id}` segment {seg_idx} collides with equipment `{eq.equipment_id}`.")

            for sup in spec.supports:
                if seg_box.intersects(sup.bounds, margin=-1e-3):
                    errors.append(f"Pipe `{pipe.pipe_id}` segment {seg_idx} collides with support `{sup.support_id}`.")

    return errors
