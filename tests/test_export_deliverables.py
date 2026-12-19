from __future__ import annotations

import sys
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from whrs_orc.domain.result_schema import ResultEnvelope
from whrs_orc.properties.catalog import backend_status
from whrs_orc.reporting.export_deliverables import (
    export_detailed_orc_excel,
    export_detailed_orc_pdf,
    export_screening_excel,
    export_screening_pdf,
    openpyxl_available,
    reportlab_available,
)
from whrs_orc.solvers.screening_case import run_screening_case
from whrs_orc.ui.benchmark_cases import get_benchmark_case
from whrs_orc.ui.detailed_orc_presenter import DetailedOrcFormInputs, run_detailed_orc_from_screening_result


class TestScreeningExportDeliverables:
    def test_export_screening_pdf_success_and_blocked(self) -> None:
        if not reportlab_available():
            pytest.skip("reportlab is not installed")
        case = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(case)
        pdf_bytes = export_screening_pdf(case, result)
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 1500

        blocked_case = replace(case, oil_inlet_temp_c=290.0, oil_outlet_temp_c=320.0)
        blocked_result = run_screening_case(blocked_case)
        blocked_pdf = export_screening_pdf(blocked_case, blocked_result)
        assert blocked_pdf.startswith(b"%PDF-")

    def test_export_screening_excel_multisheet_and_formulas(self) -> None:
        if not openpyxl_available():
            pytest.skip("openpyxl is not installed")
        from openpyxl import load_workbook

        case = get_benchmark_case("balanced_performance").inputs
        result = run_screening_case(case)
        xlsx_bytes = export_screening_excel(case, result)
        wb = load_workbook(BytesIO(xlsx_bytes), data_only=False)
        assert wb.sheetnames == ["Summary", "Inputs", "QT_Profile", "Diagnostics"]
        ws_qt = wb["QT_Profile"]
        assert ws_qt.max_row >= 22
        assert str(ws_qt["B2"].value).startswith("=")
        assert str(ws_qt["D2"].value).startswith("=")
        assert str(ws_qt["F2"].value).startswith("=")

        ws_sum = wb["Summary"]
        formulas = [str(row[5].value) for row in ws_sum.iter_rows(min_row=12) if row[5].value is not None]
        assert any(cell.startswith("=") for cell in formulas)


class TestDetailedOrcExportDeliverables:
    def test_export_blocked_detailed_orc_pdf_and_excel(self) -> None:
        blocked = ResultEnvelope.blocked_result(
            result_id="b-export",
            model_name="orc_detailed_cycle",
            model_version="0.1.0",
            code="VAL-ORC-WET",
            reason="Turbine exit quality too low.",
            source="turbine",
            suggested_action="Increase superheat.",
        )
        if reportlab_available():
            pdf_bytes = export_detailed_orc_pdf(blocked, case_name="Blocked Export")
            assert pdf_bytes.startswith(b"%PDF-")
        if openpyxl_available():
            from openpyxl import load_workbook

            xlsx_bytes = export_detailed_orc_excel(blocked, case_name="Blocked Export")
            wb = load_workbook(BytesIO(xlsx_bytes), data_only=False)
            assert wb.sheetnames == ["Summary", "State_Points", "Diagnostics"]

    @pytest.mark.skipif(not backend_status()["coolprop"], reason="CoolProp is required for solved Track B exports")
    def test_export_solved_detailed_orc_pdf_and_excel(self) -> None:
        case = get_benchmark_case("balanced_performance").inputs
        screening_res = run_screening_case(case)
        _, detailed_res = run_detailed_orc_from_screening_result(
            case,
            screening_res,
            DetailedOrcFormInputs(fluid_id="cyclopentane", evaporator_pressure_bar=14.0, condenser_pressure_bar=1.5),
        )
        assert not detailed_res.blocked_state.blocked

        if reportlab_available():
            pdf_bytes = export_detailed_orc_pdf(detailed_res, case_name=case.case_name)
            assert pdf_bytes.startswith(b"%PDF-")
            assert len(pdf_bytes) > 1500

        if openpyxl_available():
            from openpyxl import load_workbook

            xlsx_bytes = export_detailed_orc_excel(detailed_res, case_name=case.case_name)
            wb = load_workbook(BytesIO(xlsx_bytes), data_only=False)
            assert wb.sheetnames == ["Summary", "State_Points", "Diagnostics"]
            ws_sp = wb["State_Points"]
            assert ws_sp.max_row >= 7
            assert str(ws_sp["C2"].value).startswith("=")
            assert str(ws_sp["E2"].value).startswith("=")
            assert str(ws_sp["G2"].value).startswith("=")
            assert str(ws_sp["I2"].value).startswith("=")
            ws_sum = wb["Summary"]
            sum_cells = [str(cell.value) for row in ws_sum.iter_rows() for cell in row if isinstance(cell.value, str)]
            assert any(val.startswith("=SUM(") for val in sum_cells)
