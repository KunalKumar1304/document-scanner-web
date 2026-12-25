"""Reporting, comparability guards, and cluster-aware bootstrap confidence intervals."""

from .bootstrap import BootstrapCIResult, clustered_bootstrap_ci
from .writer import ComparabilityReport, check_comparability, write_experiment_report

__all__ = [
    "BootstrapCIResult",
    "clustered_bootstrap_ci",
    "ComparabilityReport",
    "check_comparability",
    "write_experiment_report",
]
