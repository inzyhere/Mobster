"""Conservative resource floor for the full-signature ClamAV scanner."""
from pathlib import Path
import shutil
import tempfile

MIN_RAM_BYTES = 3 * 1024**3
MIN_DISK_BYTES = 5 * 1024**3


def _read_limit(path):
    try:
        raw = Path(path).read_text().strip()
        value = int(raw)
        return value if 0 < value < 2**60 else None
    except (OSError, ValueError):
        return None


def memory_ceiling():
    limits = []
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                limits.append(int(line.split()[1])*1024)
                break
    except (OSError, ValueError, IndexError):
        pass
    # Both common cgroup layouts, including rootless/container deployments.
    for path in ("/sys/fs/cgroup/memory.max",
                 "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        value = _read_limit(path)
        if value is not None:
            limits.append(value)
    return min(limits) if limits else None


def scanner_resources_ready(*, memory_reader=memory_ceiling, disk_reader=shutil.disk_usage):
    """Fail closed when the memory floor or scratch capacity cannot be established."""
    try:
        ram = memory_reader()
        return (type(ram) is int and ram >= MIN_RAM_BYTES
                and disk_reader(tempfile.gettempdir()).free >= MIN_DISK_BYTES)
    except (OSError, ValueError, TypeError, AttributeError):
        return False
