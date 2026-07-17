"""Regression fixture: three samples with GEX + ATAC libraries at 30k reads/cell.

Required by CLAUDE.md T-5 and spec §11/§24. Expected values:
  - 2 pools: one GEX, one ATAC                         (AT #1, #9)
  - Pool fractions ~21.7% / 34.8% / 43.5%              (AT #2)
  - Each pool total reads = 690,000,000                (AT #3)
  - Shared-lane 690M rounds up to 700M                 (AT #6)
"""

from genomics_cost_estimator.models import Sample

SAMPLES = [
    Sample(sample_name="Sample1", target_cells=5_000),
    Sample(sample_name="Sample2", target_cells=8_000),
    Sample(sample_name="Sample3", target_cells=10_000),
]

# The Multiome assay expands to exactly GEX + ATAC libraries (DTCE-4), so it drives the
# same two-pool GEX/ATAC regression under the new sample-type/assay taxonomy.
LIBRARY_TYPES = ["GEX", "ATAC"]
ASSAY_CODE = "multiome"
SAMPLE_TYPE = "nuclei_suspension"  # a sample type whose allowed assays include multiome
READS_PER_CELL: dict[str, int] = {"GEX": 30_000, "ATAC": 30_000}

TOTAL_CELLS = 23_000                     # 5k + 8k + 10k
EXPECTED_READS_PER_POOL = 690_000_000    # 23k x 30k

EXPECTED_FRACTIONS = {
    "Sample1": 5_000 / 23_000,   # ~= 0.2174
    "Sample2": 8_000 / 23_000,   # ~= 0.3478
    "Sample3": 10_000 / 23_000,  # ~= 0.4348
}

EXPECTED_SHARED_LANE_PURCHASED = 700_000_000  # 690M -> next 50M increment
