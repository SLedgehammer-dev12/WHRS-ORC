from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any


SCHEMA_VERSION = "1.0"


@dataclass(frozen=True, slots=True)
class Vec3:
    x: float
    y: float
    z: float

    def to_list(self) -> list[float]:
        return [self.x, self.y, self.z]


@dataclass(frozen=True, slots=True)
class AABB:
    min_pt: Vec3
    max_pt: Vec3

    def intersects(self, other: AABB, *, margin: float = 0.0) -> bool:
        """Return True if boxes overlap strictly beyond ``margin``."""
        return (
            self.min_pt.x < other.max_pt.x + margin
            and self.max_pt.x > other.min_pt.x - margin
            and self.min_pt.y < other.max_pt.y + margin
            and self.max_pt.y > other.min_pt.y - margin
            and self.min_pt.z < other.max_pt.z + margin
            and self.max_pt.z > other.min_pt.z - margin
        )

    def to_dict(self) -> dict[str, list[float]]:
        return {
            "min": self.min_pt.to_list(),
            "max": self.max_pt.to_list(),
        }


@dataclass(frozen=True, slots=True)
class NozzlePort3D:
    nozzle_id: str
    equipment_id: str
    label: str
    position: Vec3
    direction: Vec3

    def to_dict(self) -> dict[str, Any]:
        return {
            "nozzle_id": self.nozzle_id,
            "equipment_id": self.equipment_id,
            "label": self.label,
            "position": self.position.to_list(),
            "direction": self.direction.to_list(),
        }


@dataclass(frozen=True, slots=True)
class TelemetryItem3D:
    label: str
    value: str
    unit: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
        }


@dataclass(frozen=True, slots=True)
class EquipmentNode3D:
    equipment_id: str
    kind: str
    label: str
    position: Vec3
    dimensions: Vec3
    status: str
    status_color: str
    nozzles: tuple[NozzlePort3D, ...]
    telemetry: tuple[TelemetryItem3D, ...]
    warnings: tuple[str, ...] = ()
    blocked_reason: str | None = None

    @property
    def aabb(self) -> AABB:
        hx = 0.5 * self.dimensions.x
        hy = 0.5 * self.dimensions.y
        hz = 0.5 * self.dimensions.z
        return AABB(
            min_pt=Vec3(self.position.x - hx, self.position.y - hy, self.position.z - hz),
            max_pt=Vec3(self.position.x + hx, self.position.y + hy, self.position.z + hz),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "equipment_id": self.equipment_id,
            "kind": self.kind,
            "label": self.label,
            "position": self.position.to_list(),
            "dimensions": self.dimensions.to_list(),
            "aabb": self.aabb.to_dict(),
            "status": self.status,
            "status_color": self.status_color,
            "nozzles": [nozzle.to_dict() for nozzle in self.nozzles],
            "telemetry": [item.to_dict() for item in self.telemetry],
            "warnings": list(self.warnings),
            "blocked_reason": self.blocked_reason,
        }


@dataclass(frozen=True, slots=True)
class SupportNode3D:
    support_id: str
    kind: str
    bounds: AABB
    attached_equipment_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "support_id": self.support_id,
            "kind": self.kind,
            "bounds": self.bounds.to_dict(),
            "attached_equipment_id": self.attached_equipment_id,
        }


@dataclass(frozen=True, slots=True)
class PipeRun3D:
    pipe_id: str
    label: str
    fluid_family: str
    from_equipment_id: str
    from_nozzle_id: str
    to_equipment_id: str
    to_nozzle_id: str
    waypoints: tuple[Vec3, ...]
    radius_m: float
    color_hex: str
    flow_speed_norm: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "pipe_id": self.pipe_id,
            "label": self.label,
            "fluid_family": self.fluid_family,
            "from_equipment_id": self.from_equipment_id,
            "from_nozzle_id": self.from_nozzle_id,
            "to_equipment_id": self.to_equipment_id,
            "to_nozzle_id": self.to_nozzle_id,
            "waypoints": [pt.to_list() for pt in self.waypoints],
            "radius_m": self.radius_m,
            "color_hex": self.color_hex,
            "flow_speed_norm": self.flow_speed_norm,
        }


@dataclass(frozen=True, slots=True)
class CameraPreset3D:
    preset_id: str
    label: str
    position: Vec3
    target: Vec3

    def to_dict(self) -> dict[str, Any]:
        return {
            "preset_id": self.preset_id,
            "label": self.label,
            "position": self.position.to_list(),
            "target": self.target.to_list(),
        }


@dataclass(frozen=True, slots=True)
class PlantSceneSpec:
    schema_version: str
    case_name: str
    mode: str
    app_version: str
    headline: str
    fluid_classification: str | None
    recuperated: bool
    equipment: tuple[EquipmentNode3D, ...]
    supports: tuple[SupportNode3D, ...]
    pipes: tuple[PipeRun3D, ...]
    camera_presets: tuple[CameraPreset3D, ...]
    qt_profile: tuple[dict[str, float], ...] = ()
    state_points: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "case_name": self.case_name,
            "mode": self.mode,
            "app_version": self.app_version,
            "headline": self.headline,
            "fluid_classification": self.fluid_classification,
            "recuperated": self.recuperated,
            "equipment": [eq.to_dict() for eq in self.equipment],
            "supports": [sup.to_dict() for sup in self.supports],
            "pipes": [pipe.to_dict() for pipe in self.pipes],
            "camera_presets": [cam.to_dict() for cam in self.camera_presets],
            "qt_profile": [dict(pt) for pt in self.qt_profile],
            "state_points": [dict(sp) for sp in self.state_points],
        }


def serialize_scene_spec_json(spec: PlantSceneSpec) -> str:
    """Serialize PlantSceneSpec to strict RFC 8259 JSON safe for <script> embedding."""
    raw = json.dumps(spec.to_dict(), ensure_ascii=True, allow_nan=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
