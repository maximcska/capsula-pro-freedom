#!/usr/bin/env python3
"""Boot RAM Linux with NAND/MTD/UBI enabled (pro-nand.dtb + initramfs-nand.cpio.gz) via vendor U-Boot `go`."""
import os
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)
from amlusb import AmlUSB

UP = os.path.join(REPO_ROOT, "local", "update-tool", "update")
ENV = dict(os.environ, LD_LIBRARY_PATH=os.path.join(REPO_ROOT, "local", "update-tool", "stock-root", "bin", "x86_64"))
BL2 = os.path.join(REPO_ROOT, "local", "bootrom", "bl2-code.img")
TPL = os.path.join(REPO_ROOT, "local", "extracted", "tpl_clean.bin")
RAMBOOT = os.path.join(REPO_ROOT, "local", "ramboot")

FIP_ADDR = 0x02000000
KERNEL_ADDR = 0x01080000
DTB_ADDR = 0x01000000
INITRD_ADDR = 0x03000000
GO_ADDR = 0x02500000


def call_up(*args, timeout=60):
    r = subprocess.run([UP, *args], env=ENV, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def mwrite_file(path, base_addr):
    CHUNK = 0x800000
    data = open(path, "rb").read()
    pad_len = (len(data) + 2047) & ~2047
    data_padded = data + b"\x00" * (pad_len - len(data))
    print(f"    mwrite {os.path.basename(path)} ({len(data)} B) -> 0x{base_addr:08x}", flush=True)
    with tempfile.TemporaryDirectory() as td:
        tmpf = os.path.join(td, "chunk.bin")
        for off in range(0, pad_len, CHUNK):
            part = data_padded[off:off + CHUNK]
            open(tmpf, "wb").write(part)
            addr = base_addr + off
            rc, out = call_up("mwrite", tmpf, "mem", hex(addr), "normal", timeout=120)
            if rc != 0:
                sys.exit(f"mwrite failed at 0x{addr:08x}: {out}")


def boot_uboot():
    u = AmlUSB()
    ident = u.identify().hex()
    print("[1] Initial identify:", ident, flush=True)
    if not ident.startswith("0301"):
        u.close()
        return

    u.ensure_ddr()
    print("[2] DDR initialized OK", flush=True)
    u.close()

    print(f"[3] Uploading clean vendor FIP -> 0x{FIP_ADDR:08x} ...", flush=True)
    rc, out = call_up("write", TPL, hex(FIP_ADDR), timeout=60)
    if rc != 0:
        sys.exit(f"TPL write failed: {out}")

    u = AmlUSB()
    if u.read_mem(FIP_ADDR, 64) != open(TPL, "rb").read(64):
        sys.exit("FIP readback mismatch")
    u.write_mem(0xFFFC0000, open(BL2, "rb").read())
    params = struct.pack("<8I", 0x3412CDAB, 0x00000200, 0x0000C0E1, 0, 0, 0, 1, FIP_ADDR)
    u.write_mem(0xFFFCC000, params)
    print("[4] Launching vendor BL30 + BL31 + U-Boot (cmd 0xc0e1)...", flush=True)
    u.run(0xFFFC0000)
    u.close()

    for i in range(40):
        time.sleep(0.25)
        try:
            u2 = AmlUSB()
            id2 = u2.identify().hex()
            u2.close()
            if not id2.startswith("0301"):
                print(f"[5] U-Boot LIVE at t={i*0.25:.2f}s (identify={id2})", flush=True)
                time.sleep(0.25)
                call_up("bulkcmd", "echo priming", timeout=5)
                return
        except Exception:
            pass
    sys.exit("Timed out waiting for U-Boot")


def acm_cmd(acm, cmd, wait=1.5):
    fd = os.open(acm, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[4] = a[5] = termios.B115200
    a[2] |= termios.CLOCAL | termios.CREAD
    termios.tcsetattr(fd, termios.TCSANOW, a)
    time.sleep(0.2)
    while select.select([fd], [], [], 0.05)[0]:
        os.read(fd, 4096)
    os.write(fd, (cmd + "\r\n").encode())
    out = bytearray()
    end = time.time() + wait
    while time.time() < end:
        if select.select([fd], [], [], 0.1)[0]:
            out += os.read(fd, 4096)
    os.close(fd)
    return out.decode(errors="replace")


def main():
    boot_uboot()
    rc, out = call_up("bulkcmd", "echo UBOOT_READY", timeout=10)
    if rc != 0:
        sys.exit(f"U-Boot not responding: {out}")

    print("[6] Uploading Image, pro-nand.dtb, initramfs-nand.cpio.gz, go_linux.bin...", flush=True)
    mwrite_file(os.path.join(RAMBOOT, "Image"), KERNEL_ADDR)
    mwrite_file(os.path.join(RAMBOOT, "pro-nand.dtb"), DTB_ADDR)
    mwrite_file(os.path.join(RAMBOOT, "initramfs-nand.cpio.gz"), INITRD_ADDR)
    mwrite_file(os.path.join(RAMBOOT, "go_linux.bin"), GO_ADDR)

    print("[7] Executing: echo; dcache off; icache off; go 0x02500000 ...", flush=True)
    try:
        call_up("bulkcmd", f"echo; dcache off; icache off; go {hex(GO_ADDR)}", timeout=8)
    except subprocess.TimeoutExpired:
        print("    go handed off to Linux!", flush=True)

    print("[8] Waiting for /dev/ttyACM* ...", flush=True)
    for i in range(60):
        time.sleep(0.5)
        acms = [f for f in os.listdir("/dev") if f.startswith("ttyACM")]
        if acms:
            acm = "/dev/" + sorted(acms)[0]
            print(f"\n=== SUCCESS! {acm} ready at t={i*0.5:.1f}s ===", flush=True)
            time.sleep(1.5)
            print(acm_cmd(acm, "cat /proc/mtd; ls -la /payload /sbin/ubiattach", 2.0))
            return
    sys.exit("No ttyACM appeared within 30s.")


if __name__ == "__main__":
    main()
