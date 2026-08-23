from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkingFluidPreset:
    name: str
    cp_const_j_kg_k: float
    max_outlet_temp_c: float


DEFAULT_EXHAUST_COMPOSITION: list[tuple[str, float]] = [
    ("N2", 0.74),
    ("O2", 0.10),
    ("CO2", 0.06),
    ("H2O", 0.10),
]


# Faz A HEOS presets (CoolProp Helmholtz EOS) - priority fluids
WORKING_FLUID_PRESETS: dict[str, WorkingFluidPreset] = {
    # HEOS catalog fluids (exact enthalpy via CoolProp)
    "R245fa": WorkingFluidPreset("R245fa", 2000.0, 150.0),
    "R1233zd(E)": WorkingFluidPreset("R1233zd(E)", 2000.0, 160.0),
    "Cyclopentane": WorkingFluidPreset("Cyclopentane", 2000.0, 230.0),
    "R123": WorkingFluidPreset("R123", 2000.0, 180.0),
    "Isopentane": WorkingFluidPreset("Isopentane", 2000.0, 180.0),
    "n-Pentane": WorkingFluidPreset("n-Pentane", 2000.0, 190.0),
    "Isobutane (R600a)": WorkingFluidPreset("Isobutane (R600a)", 2000.0, 130.0),
    "n-Butane (R600)": WorkingFluidPreset("n-Butane (R600)", 2000.0, 140.0),
    # Legacy manual screening presets (backward compatibility)
    "Cyclopentane Screening": WorkingFluidPreset("Cyclopentane Screening", 2000.0, 170.0),
    "Isopentane Screening": WorkingFluidPreset("Isopentane Screening", 2150.0, 165.0),
    "n-Pentane Screening": WorkingFluidPreset("n-Pentane Screening", 2250.0, 155.0),
    "Manual Working Fluid": WorkingFluidPreset("Manual Working Fluid", 2000.0, 170.0),
}

