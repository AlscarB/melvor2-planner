"""
read_save.py - Phase 0 spike: read a Melvor Idle 2 save file (.sav) and print
your skill levels and GP.

Tested on game version v0.11.9-alpha.1. Read-only: it never writes to the save.

HOW THE SAVE FILE IS BUILT (worked out by poking at the bytes):
  1. The whole file is compressed with Brotli (a compression format by Google).
     The stream has no "end" marker, so we decode it piece by piece instead of
     in one call.
  2. The decoded data is a tree of "chunks". Each chunk is:
        - a name, stored the .NET way (a length byte, then the text)
        - a 4-byte number saying how many bytes of data follow
        - the data itself
     A chunk that holds other chunks starts with a 4-byte count of children.
  3. Each skill (e.g. "MelvorBase:Woodcutting") holds an "Experience" chunk:
     8 bytes = one double (decimal number) = your total XP.
  4. The last 69 bytes are a trailer (looks like a checksum/hash). We skip it.

Usage (PowerShell):
    pip install brotli
    python read_save.py "C:\\path\\to\\save_xxxx.sav"
"""
import sys
import math
import struct
import brotli


def decompress(raw: bytes) -> bytes:
    """Brotli-decode without needing the end-of-stream marker.
    Newer brotli versions hand back output in limited batches, so we feed the
    input in pieces and keep draining until the decoder has nothing left."""
    dec = brotli.Decompressor()
    out = []
    for i in range(0, len(raw), 4096):
        out.append(dec.process(raw[i:i + 4096]))
        # Drain any output still waiting inside the decoder
        while True:
            chunk = dec.process(b"")
            if not chunk:
                break
            out.append(chunk)
    return b"".join(out)


def read_7bit_int(b: bytes, i: int):
    """.NET writes string lengths as a '7-bit encoded int': 7 bits per byte,
    top bit set means 'another byte follows'."""
    value = shift = 0
    while True:
        byte = b[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, i
        shift += 7


def read_string(b: bytes, i: int):
    length, i = read_7bit_int(b, i)
    return b[i:i + length].decode("utf-8"), i + length


def read_container(b: bytes, start: int, end: int):
    """Read a list of child chunks. Returns [(name, data_start, data_end), ...]
    or None if this block of bytes isn't a container."""
    count = struct.unpack_from("<i", b, start)[0]
    if count < 0 or count > 100_000:
        return None
    i = start + 4
    children = []
    for _ in range(count):
        name, i = read_string(b, i)
        length = struct.unpack_from("<i", b, i)[0]
        i += 4
        if length < 0 or i + length > end:
            return None
        children.append((name, i, i + length))
        i += length
    return children if i == end else None


def xp_to_level(xp: float) -> int:
    """Classic RuneScape XP curve, which Melvor uses. Cap at 120."""
    total = 0
    for level in range(1, 120):
        total += math.floor(level + 300 * 2 ** (level / 7))
        if xp < total // 4:
            return level
    return 120


def main(path: str):
    data = decompress(open(path, "rb").read())

    # The module list starts right before the first module name.
    # (4 bytes before it is the module count.)
    start = data.index(b"\x1aMelvorBase:OfflineProgress") - 4
    modules = read_container(data, start, len(data) - 69)
    if modules is None:
        sys.exit("Save layout didn't match. The game may have changed its format.")

    print(f"{'Skill':16}{'XP':>14}{'Level':>7}")
    for name, s, e in modules:
        children = read_container(data, s, e) if e - s >= 4 else None
        # Not every module is fully parseable yet (big skills have extra data
        # layouts), so just peek at the first child instead.
        first_name, j = read_string(data, s + 4)
        if first_name == "Experience":
            xp = struct.unpack_from("<d", data, j + 4)[0]
            print(f"{name.split(':')[1]:16}{xp:>14,.0f}{xp_to_level(xp):>7}")

        if name == "MelvorBase:Bank":
            # Wallet is a list of currency entries: int64 amount, then the ID.
            for cname, cs, ce in (children or []):
                if cname == "Wallet":
                    k = cs + 4
                    for _ in range(struct.unpack_from("<i", data, cs)[0]):
                        amount = struct.unpack_from("<q", data, k)[0]
                        cur, k = read_string(data, k + 8)
                        print(f"  {cur.split(':')[1]}: {amount:,}")


if __name__ == "__main__":
    main(sys.argv[1])
