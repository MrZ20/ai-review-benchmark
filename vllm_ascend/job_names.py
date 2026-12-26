# SPDX-License-Identifier: Apache-2.0
"""Job name parsing shared by the batch scheduler."""

import regex as re


class JobNameParser:
    """Job name parser with caching for better performance."""

    __slots__ = ("_pattern", "_cache")

    def __init__(self) -> None:
        self._pattern = re.compile(r"#job_name\[([^\[\]]+)\]#")
        self._cache: dict[str, str] = {}

    def parse(self, request_id: str) -> str:
        """Extract the job name from a request ID with caching."""
        job_name = self._cache.get(request_id)
        if job_name is not None:
            return job_name
        m = self._pattern.search(request_id)
        job_name = m.group(1) if m else "__default__"
        self._cache[request_id] = job_name
        return job_name

    def remove(self, request_id: str) -> None:
        """Remove a request ID from the cache."""
        self._cache.pop(request_id, None)

    def clear(self) -> None:
        """Clear all cached entries."""
        self._cache.clear()
