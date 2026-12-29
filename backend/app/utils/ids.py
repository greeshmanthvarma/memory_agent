"""RFC 9562 UUIDv7 generator and parsing helpers."""

from __future__ import annotations

import os
import time
import uuid


def uuid7() -> uuid.UUID:
    """Generate a time-ordered RFC 9562 UUIDv7 (48-bit ms timestamp + 74 random bits)."""
    timestamp_ms = time.time_ns() // 1_000_000
    rand_bytes = os.urandom(10)

    # 48-bit big-endian Unix timestamp in milliseconds
    ts_bytes = timestamp_ms.to_bytes(6, byteorder="big")

    # Set version = 7 (0b0111) in top 4 bits of byte 6
    b6 = (0x70 | (rand_bytes[0] & 0x0F)).to_bytes(1, "big")
    b7 = rand_bytes[1:2]

    # Set RFC 4122 variant (0b10xx) in top 2 bits of byte 8
    b8 = (0x80 | (rand_bytes[2] & 0x3F)).to_bytes(1, "big")
    rest = rand_bytes[3:10]

    return uuid.UUID(bytes=ts_bytes + b6 + b7 + b8 + rest)


def parse_uuid(value: uuid.UUID | str) -> uuid.UUID:
    """Normalize a UUID or string into a uuid.UUID, raising ValueError on invalid input."""
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))
