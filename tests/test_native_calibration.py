"""Native calibration measures container memory the way admission does."""

import pytest

from subgen_core.native_calibration import cgroup_growth_bytes
from subgen_core.resource_probes import PressureSample


GIB = 1024**3


def sample(current, cache=None):
    return PressureSample(
        cgroup_current_bytes=None if current is None else current * GIB,
        cgroup_reclaimable_bytes=None if cache is None else cache * GIB,
    )


@pytest.mark.parametrize(
    ("before", "now", "growth"),
    [
        (sample(1, 0), sample(6, 0), 5),
        # The load replaces cache in a full container, so the total stands still.
        (sample(12, 11), sample(12, 6), 5),
        # Reading the model file only fills the cache.
        (sample(1, 0), sample(4, 3), 0),
        (sample(1), sample(6), 5),
        (sample(None), sample(6, 0), 0),
        (sample(1, 0), sample(None), 0),
    ],
)
def test_growth_leaves_disk_cache_out(before, now, growth):
    assert cgroup_growth_bytes(before, now) == growth * GIB
