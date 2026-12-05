"""One fingerprint for "has this file been replaced since?", shared by everything that marks work stale.

An insole remembers the stamp of each file it was made from (the foot's model, a shoe's scan, a saved shoe);
when a stamp no longer matches, the insole is stale and has to be made again.
"""

from __future__ import annotations

import stat
from pathlib import Path


def file_stamp(path: Path | None) -> str | None:
    """Cheap fingerprint of a file (name, size and modification time): changes when it's replaced or rebuilt.
    None when there's no such file, also when it goes between being looked for and being read (one stat call)."""
    if path is None:
        return None
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return f"{path.name}:{st.st_size}:{st.st_mtime_ns}"
