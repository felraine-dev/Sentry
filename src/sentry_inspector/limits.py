"""Shared inventory and snapshot budgets, independent of the analysis engines."""
from dataclasses import asdict, dataclass

MAX_INDEX = 160 * 1024 * 1024
MAX_ENTRIES = 1_050_000


@dataclass(frozen=True)
class Limits:
    max_files: int = 20000
    max_entries: int = 30000
    max_file_bytes: int = 1048576
    max_total_bytes: int = 67108864
    max_download_bytes: int = 32 * 1024 * 1024
    max_extracted_bytes: int = 64 * 1024 * 1024
    max_zip_ratio: int = 200
    max_depth: int = 32
    max_seconds: int = 60
    max_dependencies: int = 10000
    max_findings: int = 2000
    max_index_bytes: int = 8 * 1024 * 1024

    def __post_init__(self):
        for value in asdict(self).values():
            if type(value) is not int or not 1 <= value <= 2**31 - 1:
                raise ValueError("Limits must be positive 32-bit integers.")


MIB = 1024 * 1024
PROFILES = {
    "standard": Limits(),
    "deep": Limits(max_files=100_000, max_entries=150_000, max_seconds=600,
                   max_download_bytes=256 * MIB, max_total_bytes=512 * MIB,
                   max_extracted_bytes=512 * MIB, max_index_bytes=32 * MIB,
                   max_file_bytes=4 * MIB),
    "large": Limits(max_files=500_000, max_entries=MAX_ENTRIES, max_seconds=1800,
                    max_download_bytes=1024 * MIB, max_total_bytes=1536 * MIB,
                    max_extracted_bytes=1536 * MIB, max_index_bytes=MAX_INDEX,
                    max_file_bytes=8 * MIB),
}
DOWNLOAD_SECONDS = {"standard": 60, "deep": 300, "large": 900}
