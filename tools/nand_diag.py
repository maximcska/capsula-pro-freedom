#!/usr/bin/env python3
"""Send NAND RESET (0xFF), READ STATUS (0x70), and READ ID (0x90) via NFC from EL3."""
import os
import struct
import subprocess
import sys
import tempfile
import time

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)
from amlusb import AmlUSB
import mkbl2

TOOLCHAIN_BIN = os.path.join(REPO_ROOT, "local", "toolchain", "bin")


def main():
    with tempfile.TemporaryDirectory() as td:
        subprocess.run([os.path.join(TOOLCHAIN_BIN, "aarch64-linux-musl-as"),
                        os.path.join(TOOLS_DIR, "nand_diag.S"), "-o", os.path.join(td, "d.o")], check=True)
        subprocess.run([os.path.join(TOOLCHAIN_BIN, "aarch64-linux-musl-objcopy"),
                        "-O", "binary", os.path.join(td, "d.o"), os.path.join(td, "d.bin")], check=True)
        img = mkbl2.build(open(os.path.join(td, "d.bin"), "rb").read())

    u = AmlUSB()
    print("[1] BootROM identify:", u.identify().hex(), flush=True)
    u.ensure_ddr()
    u.write_mem(0x02020000, b"\x00" * 64)
    u.write_mem(0xFFFC0000, img)
    print("[2] Running nand_diag (RESET + STATUS + READ_ID)...", flush=True)
    u.run(0xFFFC0000)
    u.close()

    time.sleep(5.5)
    u2 = AmlUSB()
    print("[3] BootROM back:", u2.identify().hex(), flush=True)
    u2.ensure_ddr()
    res = u2.read_mem(0x02020000, 64)
    u2.close()

    status = struct.unpack("<I", res[0:4])[0]
    nid = res[0x10:0x18]
    marker = struct.unpack("<I", res[0x20:0x24])[0]
    print(f"    marker = 0x{marker:08x} (expect 0x11223344)")
    print(f"    status = 0x{status:08x} (byte=0x{status & 0xff:02x})")
    print(f"    READ_ID (0x90): {nid.hex()} (expected TC58NVG2S0H: 98dc902676160800)")


if __name__ == "__main__":
    main()
