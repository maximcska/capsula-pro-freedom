#!/usr/bin/env python3
"""Create a sanitized (anonymized) copy of a raw VK Capsula Pro NAND dump.

Preserves all stock firmware partitions (bootloader, uboot_env, vendor.dtb, tpl, misc,
boot_a, boot_b, system_a, system_b) while wiping all per-device & personal data to 0xFF:
  - pages  2048..2175   (reserved / AMLSECURITY unifykey: deviceid, MACs, USID)
  - pages 14272..14335  (unused tail block 223 of boot_b, if test markers exist)
  - pages 75776..end    (entire `data` UBIFS partition: Wi-Fi PSK, VK session, settings)

The input dump is opened read-only and never modified.
"""
import argparse
import hashlib
import os

RAW_PAGE = 4352
WIPE_RANGES = (
    (2048, 2175, "AMLSECURITY unifykey (deviceid, MACs, USID)"),
    (14272, 14335, "boot_b tail block 223"),
)
DATA_START_PAGE = 75776


def main():
    ap = argparse.ArgumentParser(description="Sanitize a raw VK Capsula Pro NAND dump (4352 B/page)")
    ap.add_argument("src", help="Path to original raw nand_full.bin")
    ap.add_argument("dst", help="Path to write sanitized copy")
    args = ap.parse_args()

    if os.path.abspath(args.src) == os.path.abspath(args.dst):
        raise SystemExit("Refusing to overwrite input dump in place; choose a different output path.")

    src_size = os.path.getsize(args.src)
    if src_size % RAW_PAGE != 0:
        raise SystemExit(f"Input size {src_size} is not a multiple of {RAW_PAGE}")
    total_pages = src_size // RAW_PAGE

    ff_page = b"\xff" * RAW_PAGE
    sha = hashlib.sha256()
    wiped_pages = 0

    with open(args.src, "rb") as fin, open(args.dst, "wb") as fout:
        for p in range(total_pages):
            raw = fin.read(RAW_PAGE)
            wipe = p >= DATA_START_PAGE or any(a <= p <= b for a, b, _ in WIPE_RANGES)
            out = ff_page if wipe else raw
            if wipe:
                wiped_pages += 1
            fout.write(out)
            sha.update(out)

    digest = sha.hexdigest()
    print(f"Sanitized dump written: {args.dst}")
    print(f"  total pages : {total_pages} ({src_size} bytes)")
    print(f"  wiped pages : {wiped_pages} (AMLSECURITY 2048..2175, block 223, data {DATA_START_PAGE}..{total_pages - 1})")
    print(f"  sha256      : {digest}")


if __name__ == "__main__":
    main()
