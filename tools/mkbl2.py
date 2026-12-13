#!/usr/bin/env python3
"""mkbl2.py — собрать валидный AXG @AML-образ для USB-boot (0xC000 байт)."""
import hashlib
import struct
import sys

PAYLOAD = 0xb000
TOTAL = 0x1000 + PAYLOAD


def build(code: bytes) -> bytes:
    img = bytearray(TOTAL)
    h = bytearray(0x40)
    struct.pack_into("<I", h, 0x00, 0x4C4D4140)   # "@AML"
    struct.pack_into("<I", h, 0x04, TOTAL)        # total_size
    h[0x08] = 0x40                                # header_size
    h[0x09] = 0                                   # root_key_index
    h[0x0A] = 1                                   # version_major
    h[0x0B] = 1                                   # version_minor (axg)
    struct.pack_into("<I", h, 0x10, 0)            # digest_type = sha256
    struct.pack_into("<I", h, 0x14, 0x40)         # digest_offset
    struct.pack_into("<I", h, 0x18, 512)          # digest_size
    struct.pack_into("<I", h, 0x1C, 0x60)         # data_offset
    struct.pack_into("<I", h, 0x20, 0)            # key_type
    struct.pack_into("<I", h, 0x24, 0x240)        # key_offset
    struct.pack_into("<I", h, 0x28, 0x1000 - 0x10 - 0x240)  # key_size
    struct.pack_into("<I", h, 0x2C, TOTAL - 0x60) # data_size
    struct.pack_into("<I", h, 0x30, 0)            # payload_type
    struct.pack_into("<I", h, 0x34, 0x1000)       # payload_offset
    struct.pack_into("<I", h, 0x38, PAYLOAD)      # payload_size
    img[0x10:0x50] = h
    img[0x1000:0x1000 + len(code)] = code
    digest = hashlib.sha256(bytes(img[0x10:0x50]) + bytes(img[0x70:])).digest()
    img[0x50:0x70] = digest
    return bytes(img)


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    open(dst, "wb").write(build(open(src, "rb").read()))
    print(dst, "ok")
