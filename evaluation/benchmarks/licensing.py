"""Structured D7 dataset licensing evidence-artifact validator.

Distinguishes strictly between:
  1. Structurally valid evidence JSON (all required fields, valid formats, valid hashes).
  2. Self-declared `independently_verified` status (NEVER treated as automatic legal proof).
  3. Whether the declared terms permit the intended operation.

A structurally valid JSON document never automatically clears a dataset for benchmarking.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evaluation.contracts import ErrorCategory, ErrorRecoverability, EvaluationError

SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")

ALLOWED_VERIFICATION_STATUSES: frozenset[str] = frozenset(
    {
        "unverified",
        "partially_verified",
        "structurally_valid_pending_review",
        "independently_verified",
    }
)

ALLOWED_INTENDED_OPERATION_DECISIONS: frozenset[str] = frozenset(
    {
        "permitted",
        "restricted",
        "prohibited",
        "pending_determination",
    }
)

MANDATORY_TEXT_FIELDS: tuple[str, ...] = (
    "dataset_id",
    "original_source_and_release",
    "license_identifier",
    "authoritative_supporting_evidence",
    "attribution_and_citation_obligations",
    "modification_restrictions",
    "commercial_use_restrictions",
    "redistribution_restrictions",
    "dataset_version_and_acquisition_details",
    "access_date",
)

DISCLAIMER_NOTE = (
    "A self-declared 'independently_verified' field in a JSON artifact does NOT "
    "independently establish legal validity of the underlying dataset license."
)


@dataclass(frozen=True)
class LicensingEvidenceReport:
    """Structured result of validating a D7 licensing evidence artifact."""

    evidence_path: str
    structurally_valid: bool
    verification_status: str | None
    intended_operation_decision: str | None
    self_declared_independently_verified: bool
    permits_intended_operation: bool
    files_hash_checked: int
    provenance: dict[str, Any] = field(default_factory=dict)
    errors: tuple[EvaluationError, ...] = field(default_factory=tuple)
    disclaimer: str = DISCLAIMER_NOTE

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_path": self.evidence_path,
            "structurally_valid": self.structurally_valid,
            "verification_status": self.verification_status,
            "intended_operation_decision": self.intended_operation_decision,
            "self_declared_independently_verified": self.self_declared_independently_verified,
            "permits_intended_operation": self.permits_intended_operation,
            "files_hash_checked": self.files_hash_checked,
            "provenance": dict(sorted(self.provenance.items())),
            "errors": [e.to_dict() for e in self.errors],
            "disclaimer": self.disclaimer,
        }


def _lic_err(code: str, message: str, context: dict[str, Any] | None = None) -> EvaluationError:
    return EvaluationError(
        category=ErrorCategory.LICENSING_GATE,
        code=code,
        message=message,
        recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
        context=context or {},
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def validate_licensing_evidence_file(
    evidence_path: Path,
    *,
    file_root: Path | None = None,
) -> LicensingEvidenceReport:
    """Validate a D7 licensing evidence JSON artifact and optional referenced file hashes."""
    ep = Path(evidence_path)
    if not ep.exists() or not ep.is_file():
        return LicensingEvidenceReport(
            evidence_path=str(ep),
            structurally_valid=False,
            verification_status=None,
            intended_operation_decision=None,
            self_declared_independently_verified=False,
            permits_intended_operation=False,
            files_hash_checked=0,
            errors=(_lic_err("LICENSING_EVIDENCE_MISSING", f"Evidence file not found: {ep}"),),
        )

    try:
        payload = json.loads(ep.read_text(encoding="utf-8"))
    except Exception as exc:
        return LicensingEvidenceReport(
            evidence_path=str(ep),
            structurally_valid=False,
            verification_status=None,
            intended_operation_decision=None,
            self_declared_independently_verified=False,
            permits_intended_operation=False,
            files_hash_checked=0,
            errors=(
                _lic_err(
                    "LICENSING_EVIDENCE_MALFORMED_JSON",
                    f"Failed to parse licensing evidence JSON: {type(exc).__name__}: {exc}",
                ),
            ),
        )

    if not isinstance(payload, dict):
        return LicensingEvidenceReport(
            evidence_path=str(ep),
            structurally_valid=False,
            verification_status=None,
            intended_operation_decision=None,
            self_declared_independently_verified=False,
            permits_intended_operation=False,
            files_hash_checked=0,
            errors=(_lic_err("LICENSING_EVIDENCE_NOT_OBJECT", "Evidence JSON root must be an object/dict."),),
        )

    errors: list[EvaluationError] = []

    # 1. Mandatory non-empty fields
    for field_name in MANDATORY_TEXT_FIELDS:
        val = payload.get(field_name)
        if not isinstance(val, str) or not val.strip():
            errors.append(
                _lic_err(
                    "LICENSING_MISSING_FIELD",
                    f"Mandatory field {field_name!r} is missing or empty.",
                    {"field": field_name},
                )
            )

    # 2. Access date ISO-8601 format check (YYYY-MM-DD)
    access_date = payload.get("access_date")
    if isinstance(access_date, str) and access_date.strip():
        try:
            dt.date.fromisoformat(access_date.strip())
        except ValueError:
            errors.append(
                _lic_err(
                    "LICENSING_INVALID_ACCESS_DATE",
                    f"access_date must be ISO YYYY-MM-DD format, got {access_date!r}.",
                    {"access_date": access_date},
                )
            )

    # 3. Verification status validation
    v_status = payload.get("verification_status")
    if not isinstance(v_status, str) or v_status not in ALLOWED_VERIFICATION_STATUSES:
        errors.append(
            _lic_err(
                "LICENSING_INVALID_STATUS",
                (
                    f"verification_status {v_status!r} is invalid; expected one of "
                    f"{sorted(ALLOWED_VERIFICATION_STATUSES)}."
                ),
                {"verification_status": v_status},
            )
        )
        v_status_clean: str | None = None
    else:
        v_status_clean = v_status

    # 4. Intended operation decision validation
    op_decision = payload.get("intended_operation_decision")
    if not isinstance(op_decision, str) or op_decision not in ALLOWED_INTENDED_OPERATION_DECISIONS:
        errors.append(
            _lic_err(
                "LICENSING_INVALID_OPERATION_DECISION",
                (
                    f"intended_operation_decision {op_decision!r} is invalid; expected one of "
                    f"{sorted(ALLOWED_INTENDED_OPERATION_DECISIONS)}."
                ),
                {"intended_operation_decision": op_decision},
            )
        )
        op_decision_clean: str | None = None
    else:
        op_decision_clean = op_decision

    # 5. SHA-256 integrity manifest validation + optional local file hash check
    manifest = payload.get("sha256_integrity_manifest")
    checked_files = 0
    if not isinstance(manifest, dict) or not manifest:
        errors.append(
            _lic_err(
                "LICENSING_INVALID_MANIFEST",
                "sha256_integrity_manifest must be a non-empty object mapping relative path -> SHA-256 hex digest.",
            )
        )
    else:
        root_resolved = Path(file_root).resolve() if file_root is not None else None
        for rel_str, digest in sorted(manifest.items()):
            if not isinstance(rel_str, str) or not rel_str.strip():
                errors.append(
                    _lic_err("LICENSING_INVALID_MANIFEST_PATH", f"Manifest path key must be non-empty string: {rel_str!r}.")
                )
                continue
            if not isinstance(digest, str) or not SHA256_HEX_RE.match(digest.strip()):
                errors.append(
                    _lic_err(
                        "LICENSING_INVALID_SHA256",
                        f"Invalid SHA-256 hex digest for {rel_str!r}: {digest!r}.",
                        {"path": rel_str},
                    )
                )
                continue
            expected_hex = digest.strip().lower()
            if root_resolved is not None:
                target = (root_resolved / rel_str).resolve()
                try:
                    target.relative_to(root_resolved)
                except ValueError:
                    errors.append(
                        _lic_err(
                            "LICENSING_MANIFEST_PATH_TRAVERSAL",
                            f"Manifest path escapes file_root: {rel_str!r}.",
                            {"path": rel_str},
                        )
                    )
                    continue
                if target.exists() and target.is_file():
                    actual_hex = _sha256_file(target)
                    checked_files += 1
                    if actual_hex != expected_hex:
                        errors.append(
                            _lic_err(
                                "LICENSING_HASH_MISMATCH",
                                f"SHA-256 mismatch for {rel_str!r}: expected {expected_hex}, got {actual_hex}.",
                                {"path": rel_str, "expected": expected_hex, "actual": actual_hex},
                            )
                        )

    structurally_valid = len(errors) == 0
    self_decl_verified = structurally_valid and (v_status_clean == "independently_verified")
    permits = self_decl_verified and (op_decision_clean == "permitted")

    provenance = {
        k: payload[k]
        for k in (
            "dataset_id",
            "original_source_and_release",
            "license_identifier",
            "authoritative_supporting_evidence",
            "access_date",
        )
        if k in payload
    }

    return LicensingEvidenceReport(
        evidence_path=str(ep),
        structurally_valid=structurally_valid,
        verification_status=v_status_clean,
        intended_operation_decision=op_decision_clean,
        self_declared_independently_verified=self_decl_verified,
        permits_intended_operation=permits,
        files_hash_checked=checked_files,
        provenance=provenance,
        errors=tuple(errors),
    )
