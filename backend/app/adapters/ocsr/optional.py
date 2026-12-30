"""Optional OCSR engine wrappers (DECIMER / MolScribe).

These adapters are intentionally import-safe: the heavy ML frameworks are only
imported when ``recognize`` is called, and the packages live in optional extras
(``ocsr-decimer`` / ``ocsr-molscribe``) so the core backend image stays light.
Model weights are not bundled; verify their licenses before enabling an engine
(see ADR-0004).
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import os
import tempfile
from pathlib import Path
from typing import Any

from app.adapters.ocsr.base import OCSRResult, OCSRUnavailableError


def _package_version(*names: str) -> str | None:
    for name in names:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return None


def _normalize_smiles(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, (list, tuple)):
        for item in value:
            normalized = _normalize_smiles(item)
            if normalized:
                return normalized
    if isinstance(value, dict):
        for key in ("smiles", "SMILES", "prediction", "raw_smiles"):
            if key in value:
                normalized = _normalize_smiles(value[key])
                if normalized:
                    return normalized
    return None


class _OptionalOCSRProvider:
    name = "optional"
    module_names: tuple[str, ...] = ()
    distribution_names: tuple[str, ...] = ()

    def is_available(self) -> bool:
        try:
            return any(
                importlib.util.find_spec(module) is not None for module in self.module_names
            )
        except (ImportError, ValueError):
            return False

    def _require_module(self) -> Any:
        if not self.is_available():
            raise OCSRUnavailableError(self.name)
        try:
            return importlib.import_module(self.module_names[0])
        except Exception as exc:  # noqa: BLE001 - optional engine import may fail for many reasons
            raise OCSRUnavailableError(
                self.name,
                f"OCSR engine '{self.name}' failed to import. Check its optional dependencies.",
            ) from exc

    def _version(self) -> str | None:
        return _package_version(*self.distribution_names)


class DecimerOCSRProvider(_OptionalOCSRProvider):
    name = "decimer"
    module_names = ("DECIMER",)
    distribution_names = ("DECIMER", "decimer")

    def recognize(self, image_bytes: bytes) -> OCSRResult:
        module = self._require_module()
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(image_bytes)
            image_path = handle.name
        try:
            raw: Any = None
            for function_name in (
                "predict_SMILES_high_res",
                "predict_SMILES",
                "image_to_smiles",
                "predict_smiles",
            ):
                function = getattr(module, function_name, None)
                if callable(function):
                    raw = function(image_path)
                    break
            if raw is None:
                raise OCSRUnavailableError(
                    self.name,
                    "OCSR engine 'decimer' does not expose a supported prediction function.",
                )
            smiles = _normalize_smiles(raw)
            warnings = [] if smiles else ["DECIMER did not return a SMILES string."]
            return OCSRResult(
                raw_smiles=smiles,
                engine=self.name,
                engine_version=self._version(),
                warnings=warnings,
            )
        finally:
            try:
                os.unlink(image_path)
            except OSError:
                pass


class MolScribeOCSRProvider(_OptionalOCSRProvider):
    name = "molscribe"
    module_names = ("molscribe",)
    distribution_names = ("molscribe",)

    def __init__(self, *, model_path: str = "", device: str = "cpu") -> None:
        self.model_path = model_path.strip()
        self.device = device.strip() or "cpu"
        self._model: Any = None

    def is_available(self) -> bool:
        if not super().is_available():
            return False
        return bool(self.model_path) and Path(self.model_path).exists()

    def recognize(self, image_bytes: bytes) -> OCSRResult:
        module = self._require_module()
        if not self.model_path or not Path(self.model_path).exists():
            raise OCSRUnavailableError(
                self.name,
                "OCSR engine 'molscribe' requires OCR_MODEL_PATH pointing to local weights.",
            )
        if self._model is None:
            model_class = getattr(module, "MolScribe", None)
            if model_class is None:
                raise OCSRUnavailableError(
                    self.name, "OCSR engine 'molscribe' does not expose MolScribe."
                )
            self._model = model_class(self.model_path, device=self.device)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
            handle.write(image_bytes)
            image_path = handle.name
        try:
            raw = self._model.predict_image_file(image_path)
            smiles = _normalize_smiles(raw)
            warnings = [] if smiles else ["MolScribe did not return a SMILES string."]
            return OCSRResult(
                raw_smiles=smiles,
                engine=self.name,
                engine_version=self._version(),
                warnings=warnings,
            )
        finally:
            try:
                os.unlink(image_path)
            except OSError:
                pass
