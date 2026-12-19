from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import webbrowser
from pathlib import Path


class Viewer3DSessionLauncher:
    """Manage an owner-only (0700) temporary directory for launching 3D viewer HTML files."""

    def __init__(self) -> None:
        self._temp_dir: Path | None = None
        atexit.register(self.cleanup)

    def _ensure_session_dir(self) -> Path:
        if self._temp_dir is None or not self._temp_dir.exists():
            temp_dir = Path(tempfile.mkdtemp(prefix="whrs_orc_3d_"))
            os.chmod(temp_dir, 0o700)
            self._temp_dir = temp_dir
        return self._temp_dir

    def write_html(self, html_content: str, *, prefix: str = "whrs_plant_3d_") -> Path:
        session_dir = self._ensure_session_dir()
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".html",
            prefix=prefix,
            dir=session_dir,
            delete=False,
        ) as handle:
            handle.write(html_content)
            file_path = Path(handle.name)
        os.chmod(file_path, 0o600)
        return file_path

    def open_html(
        self,
        html_content: str,
        *,
        prefix: str = "whrs_plant_3d_",
        launch_browser: bool = True,
    ) -> str:
        file_path = self.write_html(html_content, prefix=prefix)
        uri = file_path.as_uri()
        if launch_browser:
            webbrowser.open(uri)
        return uri

    def cleanup(self) -> None:
        if self._temp_dir is not None and self._temp_dir.exists():
            shutil.rmtree(self._temp_dir, ignore_errors=True)
        self._temp_dir = None
