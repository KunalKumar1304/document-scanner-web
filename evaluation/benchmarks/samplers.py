"""D5 (150-image smoke) and D3 (500-image preliminary timing) deterministic samplers.

Strict rules:
  - Exclude all 50 MIDV-500 template pairs (`TEMPLATE_ASSET` / `template_excluded`).
  - Use strictly the two mutually exclusive frame strata: `in_bounds` and `out_of_bounds`.
  - Never treat `complete` as a third stratum.
  - If any D5 or D3 constraint cannot be satisfied, raise ContractValidationError
    reporting the exact conflict — NEVER silently relax constraints or change sample size.
"""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Sequence

from evaluation.adapters import AdapterRecord
from evaluation.contracts import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.taxonomy import (
    DatasetId,
    Midv500PopulationScope,
    Midv500Stratum,
    SampleCategory,
)


@dataclass(frozen=True)
class SelectionResult:
    """Deterministic sample selection output with explicit stratum/category summary."""

    subset_purpose: str
    target_size: int
    seed: int
    selected_records: tuple[AdapterRecord, ...]
    category_counts: dict[str, int]
    stratum_counts: dict[str, int]
    distinct_clip_count: int


def _conflict(code: str, message: str, context: dict | None = None) -> ContractValidationError:
    return ContractValidationError(
        [
            EvaluationError(
                category=ErrorCategory.DATA_INTEGRITY,
                code=code,
                message=message,
                recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
                context=context or {},
            )
        ]
    )


def _eligible_midv500_frames(records: Sequence[AdapterRecord]) -> list[AdapterRecord]:
    allowed_strata = {s.value for s in Midv500Stratum}
    eligible: list[AdapterRecord] = []
    for rec in records:
        if rec.sample.dataset_id != DatasetId.MIDV500:
            continue
        # Always exclude templates.
        if (
            rec.sample.sample_category == SampleCategory.TEMPLATE_ASSET
            or rec.population_scope == Midv500PopulationScope.TEMPLATE_EXCLUDED.value
            or rec.exclusion_reason == "template_excluded"
        ):
            continue
        if not rec.included_in_evaluation:
            continue
        if rec.sample.evaluation_stratum not in allowed_strata:
            raise _conflict(
                "INVALID_MIDV500_STRATUM_IN_SAMPLER",
                f"Expected stratum in {sorted(allowed_strata)}, got {rec.sample.evaluation_stratum!r}. "
                "'complete' is not a mutually exclusive stratum.",
                {"sample_id": rec.sample.sample_id, "stratum": rec.sample.evaluation_stratum},
            )
        eligible.append(rec)
    return eligible


def _category_of(rec: AdapterRecord) -> str:
    return str(rec.sample.dataset_metadata.get("category") or rec.sample.sample_id.split(":")[1])


def _clip_of(rec: AdapterRecord) -> str:
    return str(rec.group_or_cluster_id or rec.sample.dataset_metadata.get("clip_id") or rec.sample.sample_id)


def select_midv500_smoke_subset(
    records: Sequence[AdapterRecord],
    *,
    expected_categories: int = 50,
    per_category: int = 3,
    seed: int = 42,
) -> SelectionResult:
    """Select the approved D5 deterministic, clip-aware smoke subset.

    Defaults: 50 categories × 3 images = 150 images total, both `in_bounds` and
    `out_of_bounds` strata represented, distinct clips preferred/required per category,
    and all templates excluded. Stops with exact error if constraints cannot be met.
    """
    target_total = expected_categories * per_category
    eligible = _eligible_midv500_frames(records)

    by_cat: dict[str, list[AdapterRecord]] = defaultdict(list)
    for rec in eligible:
        by_cat[_category_of(rec)].append(rec)

    categories = sorted(by_cat.keys())
    if len(categories) != expected_categories:
        raise _conflict(
            "SMOKE_CONSTRAINT_CONFLICT",
            f"Expected exactly {expected_categories} MIDV-500 categories, found {len(categories)}.",
            {"expected_categories": expected_categories, "found_categories": len(categories)},
        )

    rng = random.Random(seed)
    selected: list[AdapterRecord] = []

    for cat in categories:
        pool = sorted(by_cat[cat], key=lambda r: r.sample.sample_id)
        if len(pool) < per_category:
            raise _conflict(
                "SMOKE_CONSTRAINT_CONFLICT",
                f"Category {cat!r} has only {len(pool)} eligible frames; requires {per_category}.",
                {"category": cat, "available": len(pool), "required": per_category},
            )

        inb_by_clip: dict[str, list[AdapterRecord]] = defaultdict(list)
        oob_by_clip: dict[str, list[AdapterRecord]] = defaultdict(list)
        for r in pool:
            cl = _clip_of(r)
            if r.sample.evaluation_stratum == Midv500Stratum.IN_BOUNDS.value:
                inb_by_clip[cl].append(r)
            else:
                oob_by_clip[cl].append(r)

        if not inb_by_clip or not oob_by_clip:
            raise _conflict(
                "SMOKE_CONSTRAINT_CONFLICT",
                f"Category {cat!r} cannot represent both frame strata "
                f"(in_bounds clips={len(inb_by_clip)}, out_of_bounds clips={len(oob_by_clip)}).",
                {"category": cat, "in_bounds_clips": len(inb_by_clip), "out_of_bounds_clips": len(oob_by_clip)},
            )

        all_clips = sorted(set(inb_by_clip.keys()) | set(oob_by_clip.keys()))
        if len(all_clips) < per_category:
            raise _conflict(
                "SMOKE_CONSTRAINT_CONFLICT",
                f"Category {cat!r} has only {len(all_clips)} distinct clips; clip-aware selection requires {per_category}.",
                {"category": cat, "distinct_clips": len(all_clips), "required": per_category},
            )

        # Deterministic clip-aware pick guaranteeing at least 1 in_bounds + 1 out_of_bounds from distinct clips.
        inb_clips = sorted(inb_by_clip.keys())
        oob_clips = sorted(oob_by_clip.keys())
        rng.shuffle(inb_clips)
        rng.shuffle(oob_clips)

        pick_inb_clip = inb_clips[0]
        pick_oob_clip = next((c for c in oob_clips if c != pick_inb_clip), None)
        if pick_oob_clip is None:
            raise _conflict(
                "SMOKE_CONSTRAINT_CONFLICT",
                f"Category {cat!r} cannot draw in_bounds and out_of_bounds from distinct clips.",
                {"category": cat},
            )

        chosen: list[AdapterRecord] = [
            rng.choice(inb_by_clip[pick_inb_clip]),
            rng.choice(oob_by_clip[pick_oob_clip]),
        ]
        used_clips = {pick_inb_clip, pick_oob_clip}

        remaining_clips = [c for c in all_clips if c not in used_clips]
        rng.shuffle(remaining_clips)
        for cl in remaining_clips:
            if len(chosen) >= per_category:
                break
            candidates = sorted(
                inb_by_clip.get(cl, []) + oob_by_clip.get(cl, []),
                key=lambda r: r.sample.sample_id,
            )
            chosen.append(rng.choice(candidates))
            used_clips.add(cl)

        if len(chosen) != per_category:
            raise _conflict(
                "SMOKE_CONSTRAINT_CONFLICT",
                f"Category {cat!r} selected {len(chosen)} frames instead of {per_category}.",
                {"category": cat, "selected": len(chosen), "required": per_category},
            )
        selected.extend(chosen)

    selected_sorted = tuple(sorted(selected, key=lambda r: r.sample.sample_id))
    cat_counts: dict[str, int] = defaultdict(int)
    stratum_counts: dict[str, int] = defaultdict(int)
    clips: set[str] = set()
    for r in selected_sorted:
        cat_counts[_category_of(r)] += 1
        stratum_counts[r.sample.evaluation_stratum] += 1
        clips.add(_clip_of(r))

    if len(selected_sorted) != target_total or set(stratum_counts.keys()) != {
        Midv500Stratum.IN_BOUNDS.value,
        Midv500Stratum.OUT_OF_BOUNDS.value,
    }:
        raise _conflict(
            "SMOKE_CONSTRAINT_CONFLICT",
            "Final smoke subset failed total-count or dual-stratum representation invariants.",
            {
                "selected_total": len(selected_sorted),
                "target_total": target_total,
                "strata_present": sorted(stratum_counts.keys()),
            },
        )

    return SelectionResult(
        subset_purpose="d5_development_smoke",
        target_size=target_total,
        seed=seed,
        selected_records=selected_sorted,
        category_counts=dict(sorted(cat_counts.items())),
        stratum_counts=dict(sorted(stratum_counts.items())),
        distinct_clip_count=len(clips),
    )


def select_midv500_timing_subset(
    records: Sequence[AdapterRecord],
    *,
    target_total: int = 500,
    expected_categories: int | None = 50,
    exclude_sample_ids: Sequence[str] | set[str] | frozenset[str] | None = None,
    min_distinct_clips_per_category: int = 1,
    seed: int = 42,
) -> SelectionResult:
    """Select the separate D3 deterministic, category- and clip-aware preliminary timing subset.

    - Excludes all 50 MIDV-500 template pairs.
    - Enforces `expected_categories` (default 50) when specified.
    - When `exclude_sample_ids` (e.g., D5 smoke-subset IDs) is supplied, guarantees strict
      disjointness and fails explicitly if insufficient frames remain.
    - Enforces balanced per-category availability when `target_total` divides evenly by
      `expected_categories`, and checks `min_distinct_clips_per_category`.
    """
    if target_total < 1:
        raise _conflict("TIMING_CONSTRAINT_CONFLICT", f"target_total must be >= 1, got {target_total}.")

    excluded_ids = set(exclude_sample_ids) if exclude_sample_ids is not None else set()
    eligible_all = _eligible_midv500_frames(records)
    eligible = [r for r in eligible_all if r.sample.sample_id not in excluded_ids]

    by_cat_clip: dict[str, dict[str, list[AdapterRecord]]] = defaultdict(lambda: defaultdict(list))
    for r in sorted(eligible, key=lambda x: x.sample.sample_id):
        by_cat_clip[_category_of(r)][_clip_of(r)].append(r)

    categories = sorted(by_cat_clip.keys())
    if expected_categories is not None and len(categories) != expected_categories:
        raise _conflict(
            "TIMING_CONSTRAINT_CONFLICT",
            f"Expected exactly {expected_categories} MIDV-500 categories for timing subset, found {len(categories)}.",
            {"expected_categories": expected_categories, "found_categories": len(categories)},
        )

    if not categories or len(eligible) < target_total:
        raise _conflict(
            "TIMING_CONSTRAINT_CONFLICT",
            f"Only {len(eligible)} eligible non-excluded MIDV-500 frames available; timing subset requires {target_total}.",
            {"available": len(eligible), "required": target_total, "excluded_overlap_ids": len(excluded_ids)},
        )

    # Check distinct-clip coverage and balanced per-category availability.
    per_cat_min = (target_total // len(categories)) if (target_total % len(categories) == 0) else 1
    for cat in categories:
        clip_map = by_cat_clip[cat]
        if len(clip_map) < min_distinct_clips_per_category:
            raise _conflict(
                "TIMING_CONSTRAINT_CONFLICT",
                f"Category {cat!r} has only {len(clip_map)} distinct clips; requires {min_distinct_clips_per_category}.",
                {"category": cat, "distinct_clips": len(clip_map), "required": min_distinct_clips_per_category},
            )
        cat_total = sum(len(v) for v in clip_map.values())
        if cat_total < per_cat_min:
            raise _conflict(
                "TIMING_CONSTRAINT_CONFLICT",
                f"Category {cat!r} has only {cat_total} eligible frames; balanced timing subset requires {per_cat_min}.",
                {"category": cat, "available": cat_total, "required": per_cat_min},
            )

    rng = random.Random(seed)
    # Round-robin across categories and distinct clips within each category.
    cat_queues: dict[str, list[AdapterRecord]] = {}
    for cat in categories:
        clip_map = by_cat_clip[cat]
        clip_keys = sorted(clip_map.keys())
        rng.shuffle(clip_keys)
        for ck in clip_keys:
            rng.shuffle(clip_map[ck])
        interleaved: list[AdapterRecord] = []
        idx = 0
        while True:
            added = False
            for ck in clip_keys:
                if idx < len(clip_map[ck]):
                    interleaved.append(clip_map[ck][idx])
                    added = True
            if not added:
                break
            idx += 1
        cat_queues[cat] = interleaved

    selected: list[AdapterRecord] = []
    round_idx = 0
    while len(selected) < target_total:
        added_any = False
        for cat in categories:
            if len(selected) >= target_total:
                break
            if round_idx < len(cat_queues[cat]):
                selected.append(cat_queues[cat][round_idx])
                added_any = True
        if not added_any:
            break
        round_idx += 1

    if len(selected) != target_total:
        raise _conflict(
            "TIMING_CONSTRAINT_CONFLICT",
            f"Could only assemble {len(selected)} timing samples; required {target_total}.",
            {"selected": len(selected), "required": target_total},
        )

    selected_ids = {r.sample.sample_id for r in selected}
    overlap = selected_ids & excluded_ids
    if overlap:
        raise _conflict(
            "TIMING_CONSTRAINT_CONFLICT",
            f"Timing subset unexpectedly overlapped with {len(overlap)} excluded smoke-subset sample IDs.",
            {"overlap_count": len(overlap)},
        )

    selected_sorted = tuple(sorted(selected, key=lambda r: r.sample.sample_id))
    cat_counts: dict[str, int] = defaultdict(int)
    stratum_counts: dict[str, int] = defaultdict(int)
    clips: set[str] = set()
    for r in selected_sorted:
        cat_counts[_category_of(r)] += 1
        stratum_counts[r.sample.evaluation_stratum] += 1
        clips.add(_clip_of(r))

    return SelectionResult(
        subset_purpose="d3_preliminary_timing",
        target_size=target_total,
        seed=seed,
        selected_records=selected_sorted,
        category_counts=dict(sorted(cat_counts.items())),
        stratum_counts=dict(sorted(stratum_counts.items())),
        distinct_clip_count=len(clips),
    )
