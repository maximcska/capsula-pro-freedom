#!/usr/bin/env python3
"""Boot clean vendor FIP (BL30 + BL31 + U-Boot 2015.01) into live USB v2_burning mode."""
import os
import struct
import subprocess
import sys
import time

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)
from amlusb import AmlUSB

UP = os.path.join(REPO_ROOT, "local", "update-tool", "update")
ENV = dict(os.environ, LD_LIBRARY_PATH=os.path.join(REPO_ROOT, "local", "update-tool", "stock-root", "bin", "x86_64"))
BL2 = os.path.join(REPO_ROOT, "local", "bootrom", "bl2-code.img")
TPL = os.path.join(REPO_ROOT, "local", "extracted", "tpl_clean.bin")
FIP_ADDR = 0x02000000


def run_update(*args, timeout=30):
    r = subprocess.run([UP, *args], env=ENV, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout + r.stderr).strip()
    return r.returncode, out


def main():
    u = AmlUSB()
    print("[1] BootROM identify:", u.identify().hex(), flush=True)
    u.ensure_ddr()
    print("[2] DDR initialized OK", flush=True)
    u.close()

    print(f"[3] Uploading {TPL} -> 0x{FIP_ADDR:08x} ...", flush=True)
    rc, out = run_update("write", TPL, hex(FIP_ADDR), timeout=60)
    if rc != 0:
        sys.exit(f"update write failed: {out}")

    u = AmlUSB()
    if u.read_mem(FIP_ADDR, 64) != open(TPL, "rb").read(64):
        sys.exit("FIP readback mismatch!")
    print("    FIP readback verified OK", flush=True)

    u.write_mem(0xFFFC0000, open(BL2, "rb").read())
    params = struct.pack("<8I", 0x3412CDAB, 0x00000200, 0x0000C0E1, 0, 0, 0, 1, FIP_ADDR)
    u.write_mem(0xFFFCC000, params)
    print("[4] Running BL2 cmd 0xc0e1 (RUN_FIP_IMG: BL30 + BL31 + U-Boot)...", flush=True)
    u.run(0xFFFC0000)
    u.close()

    print("[5] Waiting for U-Boot (identify != 0301...) ...", flush=True)
    for i in range(40):
        time.sleep(0.3)
        try:
            u2 = AmlUSB()
            ident = u2.identify().hex()
            u2.close()
        except Exception:
            continue
        if not ident.startswith("0301"):
            print(f"    t={i*0.3:.1f}s U-Boot LIVE! identify={ident}", flush=True)
            time.sleep(0.3)
            for cmd in ["echo priming", "echo HELLO_CAPSULA_PRO", "version"]:
                rc, out = run_update("bulkcmd", cmd, timeout=10)
                print(f"    bulkcmd [{cmd}] rc={rc}: {out}", flush=True)
            return
    sys.exit("Timed out waiting for U-Boot.")


if __name__ == "__main__":
    main()
