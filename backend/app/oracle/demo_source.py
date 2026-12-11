"""Synthetic but realistic EF and HD systems, so the whole UI works with no database.

The two profiles differ where real all-flash and hard-disk Exadata systems differ: cell single block
physical read latency (about 0.2 ms on EF, 3 to 8 ms on HD), flash cache hit ratio and cell model.
Milestone 2 adds the per-iteration statistics model on top of these profiles.
"""
from __future__ import annotations

from dataclasses import dataclass

from .oracle_source import warnings_for
from .source import ACCESS_CHECKS, Target, TargetInfo


@dataclass(frozen=True)
class DemoProfile:
    db_name: str
    hosts: tuple[str, ...]
    cells: int
    cell_model: str
    cell_version: str
    single_block_ms: tuple[float, float]     # cell single block physical read: (typical, worst)
    multiblock_ms: tuple[float, float]       # cell multiblock physical read
    flash_hit: float                         # share of single block reads served from flash


PROFILES: dict[Target, DemoProfile] = {
    "ef": DemoProfile(db_name="EFDB", hosts=("exaef01db01", "exaef01db02"), cells=3,
                      cell_model="Oracle Corporation ORACLE SERVER X10-2L_EXTREME_FLASH",
                      cell_version="24.1.6.0.0.241010", single_block_ms=(0.18, 0.35),
                      multiblock_ms=(0.6, 1.4), flash_hit=0.995),
    "hd": DemoProfile(db_name="HDDB", hosts=("exahd01db01", "exahd01db02"), cells=3,
                      cell_model="Oracle Corporation ORACLE SERVER X10-2L_HIGH_CAPACITY",
                      cell_version="24.1.6.0.0.241010", single_block_ms=(3.0, 8.0),
                      multiblock_ms=(9.0, 22.0), flash_hit=0.62),
}


class DemoSource:
    mode = "demo"

    def __init__(self, target: Target):
        self.target = target
        self.profile = PROFILES[target]

    def probe(self) -> TargetInfo:
        p = self.profile
        info = TargetInfo(
            target=self.target, mode="demo", user="EXACMP", dsn=f"{p.hosts[0]}-scan:1521/{p.db_name.lower()}_svc",
            sysdba=False, version="19.25.0.0.0", db_name=p.db_name, instance=f"{p.db_name.lower()}1",
            host=p.hosts[0], rac_instances=len(p.hosts), cells=p.cells,
            cell_version=p.cell_version, cell_model=p.cell_model,
            statistics_level="ALL", access={k: True for k in ACCESS_CHECKS},
        )
        info.warnings = warnings_for(info)
        return info

    def close(self) -> None:
        pass
