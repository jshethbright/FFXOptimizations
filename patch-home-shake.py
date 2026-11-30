"""Install the Home screen shake overrides from a local Steam FFX archive."""

import argparse
import hashlib
from pathlib import Path
import struct
import zlib


ARCHIVE_HEADER = struct.Struct("<4sIQ")
ARCHIVE_ENTRY = struct.Struct("<IIQQQ")
U16 = struct.Struct("<H")
U32 = struct.Struct("<I")
BLOCK_SIZE = 65536
EVENT_ROOT = Path("ffx_ps2/ffx/master/jppc/event/obj/az")
# Offsets of the idle waits in the three repeating shake pairs in each script.
EVENTS = {
    "azit0300": (
        "cd85f4a17dd810a415424c91a78db61d73542a5a7fea862924e0ea2a06d74e76",
        (0x2985, 0x29C1, 0x29FD),
    ),
    "azit0400": (
        "61dd49de044ca9c4fc0757d0a6d0d7b9ec617f1dce4e6448b8ef79f17a4ad70a",
        (0x2FC5, 0x3001, 0x303D),
    ),
}
STOCK_WAIT = 5
SHAKE_TICKS = 6 + 40
PATCHED_WAIT = (SHAKE_TICKS + STOCK_WAIT) * 4 - SHAKE_TICKS


def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated FFX_Data.vbf")
    return data


def read_events(archive):
    paths = {EVENT_ROOT / name / f"{name}.ebp": name for name in EVENTS}
    with archive.open("rb") as stream:
        magic, header_size, count = ARCHIVE_HEADER.unpack(
            read_exact(stream, ARCHIVE_HEADER.size)
        )
        if (
            magic != b"SRYK"
            or header_size > archive.stat().st_size
            or ARCHIVE_HEADER.size + count * (16 + ARCHIVE_ENTRY.size) + 4 > header_size
        ):
            raise ValueError("Unsupported FFX_Data.vbf header")
        hashes = read_exact(stream, 16 * count)
        entries = read_exact(stream, ARCHIVE_ENTRY.size * count)
        names_size, = U32.unpack(read_exact(stream, U32.size))
        if names_size < 4 or stream.tell() + names_size - 4 > header_size:
            raise ValueError("Invalid VBF path table")
        stream.seek(names_size - 4, 1)
        block_table = stream.tell()

        for path, name in paths.items():
            key = hashlib.md5(path.as_posix().encode("ascii")).digest()
            index = next((i for i in range(count) if hashes[16 * i:16 * (i + 1)] == key), None)
            if index is None:
                raise ValueError(f"{path} is missing from FFX_Data.vbf")
            first_block, _, size, offset, _ = ARCHIVE_ENTRY.unpack_from(
                entries, index * ARCHIVE_ENTRY.size
            )
            if not 0 < size <= BLOCK_SIZE or first_block * 2 + block_table + 2 > header_size:
                raise ValueError(f"Unexpected archive entry for {name}")
            stream.seek(block_table + first_block * 2)
            stored_size, = U16.unpack(read_exact(stream, U16.size))
            stream.seek(offset)
            stored = read_exact(stream, stored_size or BLOCK_SIZE)
            original = stored if len(stored) == size else zlib.decompress(stored)
            digest, offsets = EVENTS[name]
            if len(original) != size or hashlib.sha256(original).hexdigest() != digest:
                raise ValueError(f"Unsupported version of {name}.ebp")
            patched = bytearray(original)
            for wait_offset in offsets:
                U16.pack_into(patched, wait_offset, PATCHED_WAIT)
            yield path, bytes(patched)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_dir", type=Path, help="FFX Steam installation directory")
    parser.add_argument("mod_dir", type=Path, help="directory registered in External File Loader")
    args = parser.parse_args()
    try:
        files = [
            (args.mod_dir / path, content)
            for path, content in read_events(args.game_dir / "data" / "FFX_Data.vbf")
        ]
        new_files = []
        for path, content in files:
            if path.exists():
                if path.read_bytes() != content:
                    raise ValueError(f"Existing override differs: {path}")
                print(f"Already installed: {path.name}")
            else:
                new_files.append((path, content))

        for path, content in new_files:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(content)
            print(f"Installed: {path.name}")
    except (OSError, ValueError, zlib.error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
