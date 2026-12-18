#!/usr/bin/env python3
"""Extract bit-clean vendor FIP (tpl_clean.bin) from a raw NAND dump using 2-of-3 majority vote.

Raw dump format (Toshiba TC58NVG2S0H on Meson AXG):
  Each 4352-byte page contains 8 sectors of (512 B data + 2 B user OOB + 14 B BCH-8 ECC) = 4224 B,
  followed by 128 B trailing OOB padding.

The `tpl` partition holds 3 redundant copies of the 1 MiB FIP (BL30 + BL31 + BL33 U-Boot)
starting at 4K pages 4096, 4608, and 5632.
"""
import argparse
import os
import sys

RAW_PAGE = 4352
SECTOR_STRIDE = 528
SECTOR_DATA = 512
SECTORS_PER_PAGE = 8
TPL_PAGES = 256  # 256 * 4096 = 1 MiB
COPY_START_PAGES = (4096, 4608, 5632)


def read_deinterleaved_copy(f, start_page: int, num_pages: int) -> bytes:
    f.seek(start_page * RAW_PAGE)
    out = bytearray(num_pages * 4096)
    pos = 0
    for _ in range(num_pages):
        raw = f.read(RAW_PAGE)
        if len(raw) != RAW_PAGE:
            raise EOFError(f"Unexpected EOF reading page {start_page}")
        for s in range(SECTORS_PER_PAGE):
            off = s * SECTOR_STRIDE
            out[pos:pos + SECTOR_DATA] = raw[off:off + SECTOR_DATA]
            pos += SECTOR_DATA
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description="Extract bit-clean vendor FIP from raw NAND dump")
    ap.add_argument("dump", help="Path to raw nand_full.bin (4352 B/page)")
    ap.add_argument("out", help="Output path for tpl_clean.bin (1 MiB)")
    args = ap.parse_args()

    with open(args.dump, "rb") as f:
        copies = [read_deinterleaved_copy(f, p, TPL_PAGES) for p in COPY_START_PAGES]

    c0, c1, c2 = copies
    clean = bytearray(len(c0))
    fixed_bits = 0
    for i in range(len(c0)):
        a, b, c = c0[i], c1[i], c2[i]
        # Bitwise 2-of-3 majority vote
        v = (a & b) | (b & c) | (a & c)
        clean[i] = v
        if a != b or b != c:
            fixed_bits += bin((a ^ v) | (b ^ v) | (c ^ v)).count("1")

    # Sanity check: FIP TOC magic 0xAA640001 at offset 0x10; if shifted, auto-scan for FIP TOC copies
    if clean[0x10:0x14] != b"\x01\x00\x64\xaa":
        fip_sig = b"\x01\x00\x64\xaa\x78\x56\x34\x12"
        with open(args.dump, "rb") as f:
            head = f.read(40 * 1024 * 1024)
        found_pages = []
        pos = 0
        while True:
            idx = head.find(fip_sig, pos)
            if idx < 0:
                break
            if idx % RAW_PAGE == 0x10:
                found_pages.append(idx // RAW_PAGE)
            pos = idx + 1
        if len(found_pages) >= 3:
            print(f"Note: FIP copies shifted from {COPY_START_PAGES} to {tuple(found_pages[:3])}; using detected pages.")
            with open(args.dump, "rb") as f:
                c0, c1, c2 = [read_deinterleaved_copy(f, p, TPL_PAGES) for p in found_pages[:3]]
            clean = bytearray(len(c0))
            fixed_bits = 0
            for i in range(len(c0)):
                a, b, c = c0[i], c1[i], c2[i]
                v = (a & b) | (b & c) | (a & c)
                clean[i] = v
                if a != b or b != c:
                    fixed_bits += bin((a ^ v) | (b ^ v) | (c ^ v)).count("1")
        else:
            p0 = head[:16].hex()
            sys.exit(
                f"Error: unexpected FIP TOC magic at 0x10: {clean[0x10:0x14].hex()} "
                f"(page 0 starts with {p0}; found {len(found_pages)} FIP headers in first 40 MiB: {found_pages}).\n"
                "Check that the NAND pin short was removed before dumping, or run `sudo python3 tools/nand_diag.py`."
            )

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as out:
        out.write(clean)

    print(f"Wrote {args.out} ({len(clean)} bytes); corrected {fixed_bits} differing bits across 3 copies.")


if __name__ == "__main__":
    main()
