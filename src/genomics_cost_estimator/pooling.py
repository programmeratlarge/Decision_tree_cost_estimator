"""Expand samples into library instances and group them into compatible pools.

Compatibility is read *only* from the explicit compatibility table. A pair that is
absent from the table is never assumed compatible: the libraries are kept in
separate pools and a staff-review warning is recorded.
"""

from __future__ import annotations

from .models import AssayLibraryRule, LibraryInstance, Pool, Sample


def expand_samples_to_libraries(
    samples: list[Sample],
    selected_library_types: list[str],
    rules: list[AssayLibraryRule],
    assay_code: str = "",
    desired_reads_per_cell_override: dict[str, int] | None = None,
) -> list[LibraryInstance]:
    """Create one LibraryInstance per (sample, selected library type)."""
    rule_lookup: dict[tuple[str, str], AssayLibraryRule] = {
        (r.assay_code.upper(), r.library_type.upper()): r for r in rules
    }
    overrides = desired_reads_per_cell_override or {}
    libraries: list[LibraryInstance] = []
    for sample in samples:
        for lib_type in selected_library_types:
            rule = rule_lookup.get((assay_code.upper(), lib_type.upper()))
            default_reads = rule.typical_reads_per_cell if rule and rule.typical_reads_per_cell else 0
            reads = overrides.get(lib_type, default_reads)
            warnings: list[str] = []
            if rule is None:
                warnings.append(
                    f"No rule for assay '{assay_code}', library type '{lib_type}'. "
                    "Staff review required."
                )
            libraries.append(
                LibraryInstance(
                    sample_name=sample.sample_name,
                    library_type=lib_type,
                    assay_code=assay_code,
                    target_cells=sample.target_cells,
                    desired_reads_per_cell=reads,
                    sample_priority_weight=sample.sample_priority_weight,
                    compatibility_group=rule.compatibility_group if rule else "",
                    required_read_structure=rule.read_structure if rule else "",
                    warnings=warnings,
                )
            )
    return libraries


def assign_pools(
    libraries: list[LibraryInstance],
    compatibility: dict[tuple[str, str], bool],
) -> list[Pool]:
    """Group library instances into pools using union-find over library types."""
    if not libraries:
        return []

    # Case-insensitive compatibility lookup keyed by uppercase library-type pairs.
    compat_upper = {(a.upper(), b.upper()): v for (a, b), v in compatibility.items()}

    # Preserve first-occurrence display casing for each library type.
    display: dict[str, str] = {}
    for lib in libraries:
        display.setdefault(lib.library_type.upper(), lib.library_type)
    types = list(display.keys())

    parent = {lt: lt for lt in types}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: str, y: str) -> None:
        parent[find(x)] = find(y)

    compatibility_warnings: list[str] = []
    for i, lt_a in enumerate(types):
        for lt_b in types[i + 1:]:
            status = compat_upper.get((lt_a, lt_b), compat_upper.get((lt_b, lt_a)))
            if status is True:
                union(lt_a, lt_b)
            elif status is None:
                compatibility_warnings.append(
                    f"Compatibility between '{display[lt_a]}' and '{display[lt_b]}' is "
                    "unknown; kept in separate pools. Staff review required."
                )
            # status is False -> expected separation, no warning.

    grouped: dict[str, list[LibraryInstance]] = {}
    for lib in libraries:
        grouped.setdefault(find(lib.library_type.upper()), []).append(lib)

    pools: list[Pool] = []
    for idx, (root, libs) in enumerate(sorted(grouped.items()), start=1):
        lib_types = sorted({lib.library_type for lib in libs})
        read_structures = sorted({lib.required_read_structure for lib in libs if lib.required_read_structure})
        pools.append(
            Pool(
                pool_id=f"Pool_{idx}_{'_'.join(lib_types)}",
                library_instances=libs,
                library_types=lib_types,
                read_structure_requirements="; ".join(read_structures),
                compatibility_warnings=list(compatibility_warnings),
            )
        )
    return pools


def calculate_pool_fractions(pool: Pool) -> Pool:
    """Set each library's pool_fraction and the pool's total_requested_reads."""
    total = sum(lib.required_reads for lib in pool.library_instances)
    if total == 0:
        return pool
    updated = [
        lib.model_copy(update={"pool_fraction": lib.required_reads / total})
        for lib in pool.library_instances
    ]
    return pool.model_copy(
        update={"library_instances": updated, "total_requested_reads": total}
    )
