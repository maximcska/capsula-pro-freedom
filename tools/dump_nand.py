#!/usr/bin/env python3
"""Host-side raw NAND dumper for VK Capsula Pro (Amlogic A113D / AXG) via BootROM USB.

Assembles `tools/nanddump.S` into an `@AML` image (`tools/mkbl2.py`), runs it from EL3
in chunks into DRAM (`0x04000000`), waits for the watchdog return to BootROM, verifies
the `0xdeadbeef` completion marker, and downloads the raw 4352-byte pages over USB.

Modes:
  - Full raw NAND backup (default, 131072 pages = 512 MiB data + OOB = ~544 MiB):
      sudo python3 tools/dump_nand.py -o dumps/nand_full.bin
  - Quick `bootloader + reserved + tpl` dump (pages 0..6144 = ~25.5 MiB, enough for `extract_tpl.py`):
      sudo python3 tools/dump_nand.py --tpl-only -o dumps/nand_tpl.bin
"""
import argparse
import os
import shutil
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

RAW_PAGE = 4352          # 8 * (512B data + 16B OOB/ECC) + 128B pad
TOTAL_PAGES = 131072     # Toshiba TC58NVG2S0H: 2048 blocks * 64 pages
TPL_END_PAGE = 6144      # End of `tpl` (3 FIP copies at pages 4096, 4608, 5632)

# Safe DRAM window: above BL2/FIP low area and well below nanddump.S info buffer (0x0FF00000)
DRAM_DST = 0x04000000
MAX_CHUNK_PAGES = 16384  # 16384 * 4352 = ~68 MiB -> ends at 0x08400000 (< 0x0FF00000)
PARAM_ADDR = 0xFFFCC100  # Never use 0xFFFCFF00 (causes BootROM timeout)
COMPLETION_MARKER = 0xDEADBEEF

TOOLCHAIN_BIN = os.path.join(REPO_ROOT, "local", "toolchain", "bin")
UP_BIN = os.path.join(REPO_ROOT, "local", "update-tool", "update")
UP_LIB = os.path.join(REPO_ROOT, "local", "update-tool", "stock-root", "bin", "x86_64")


def find_tool(names):
    for name in names:
        local_p = os.path.join(TOOLCHAIN_BIN, name)
        if os.path.isfile(local_p) and os.access(local_p, os.X_OK):
            return local_p
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError(
        f"Cross-toolchain tool not found (tried {', '.join(names)} in {TOOLCHAIN_BIN} and PATH)"
    )


def build_nanddump_image() -> bytes:
    as_bin = find_tool(["aarch64-linux-musl-as", "aarch64-linux-gnu-as"])
    objcopy_bin = find_tool(["aarch64-linux-musl-objcopy", "aarch64-linux-gnu-objcopy"])
    src = os.path.join(TOOLS_DIR, "nanddump.S")
    with tempfile.TemporaryDirectory() as td:
        obj = os.path.join(td, "nanddump.o")
        raw = os.path.join(td, "nanddump.bin")
        subprocess.run([as_bin, src, "-o", obj], check=True)
        subprocess.run([objcopy_bin, "-O", "binary", obj, raw], check=True)
        code = open(raw, "rb").read()
    return mkbl2.build(code)


def wait_for_bootrom(timeout_s: float = 60.0) -> AmlUSB:
    deadline = time.time() + timeout_s
    # Give nanddump + 3s watchdog reset time to drop off USB first
    time.sleep(3.2)
    while time.time() < deadline:
        try:
            u = AmlUSB()
            ident = u.identify().hex()
            if ident.startswith("0301"):
                return u
            u.close()
        except Exception:
            pass
        time.sleep(0.35)
    raise RuntimeError(f"Timed out waiting for BootROM (1b8e:c003) after {timeout_s:.0f}s")


def read_dram_bulk_update(addr: int, total_len: int) -> bytes:
    """Fast bulk read from DRAM in BootROM mode via Amlogic `update read <len> <addr> <file>`."""
    env = dict(os.environ, LD_LIBRARY_PATH=UP_LIB)
    sub_chunk = 4 * 1024 * 1024  # 4 MiB per USB read call
    out = bytearray()
    with tempfile.TemporaryDirectory() as td:
        tmpf = os.path.join(td, "part.bin")
        off = 0
        while off < total_len:
            n = min(sub_chunk, total_len - off)
            cur_addr = addr + off
            r = subprocess.run(
                [UP_BIN, "read", hex(n), hex(cur_addr), tmpf],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if r.returncode != 0:
                raise RuntimeError(
                    f"update read failed at 0x{cur_addr:08x} len=0x{n:x}: {(r.stdout + r.stderr).strip()}"
                )
            part = open(tmpf, "rb").read()
            if len(part) != n:
                raise RuntimeError(f"short read at 0x{cur_addr:08x}: got {len(part)} B, expected {n} B")
            out += part
            off += n
    return bytes(out)


def dump_chunk(
    aml_img: bytes,
    start_page: int,
    count: int,
    use_ep0: bool,
) -> bytes:
    byte_len = count * RAW_PAGE
    marker_addr = DRAM_DST + byte_len

    # 1. Init DDR, clear completion marker, write params, execute nanddump.S from EL3
    u = AmlUSB()
    ident = u.identify().hex()
    if not ident.startswith("0301"):
        u.close()
        raise RuntimeError(f"Expected BootROM identify 0301..., got {ident}")
    u.ensure_ddr()
    u.write_mem(marker_addr, b"\x00" * 64)
    u.write_mem(PARAM_ADDR, struct.pack("<3I", start_page, count, DRAM_DST))
    u.write_mem(0xFFFC0000, aml_img)
    u.run(0xFFFC0000)
    u.close()

    # 2. Wait for watchdog reset back into BootROM & verify 0xdeadbeef marker in DRAM
    u2 = wait_for_bootrom(timeout_s=max(30.0, count * 0.005 + 15.0))
    u2.ensure_ddr()
    marker = struct.unpack("<I", u2.read_mem(marker_addr, 4))[0]
    if marker != COMPLETION_MARKER:
        u2.close()
        raise RuntimeError(
            f"Completion marker mismatch at 0x{marker_addr:08x}: got 0x{marker:08x}, expected 0x{COMPLETION_MARKER:08x}"
        )

    # 3. Read raw pages back to host
    if use_ep0:
        data = u2.read_mem(DRAM_DST, byte_len)
        u2.close()
        return data

    u2.close()
    return read_dram_bulk_update(DRAM_DST, byte_len)


def main():
    ap = argparse.ArgumentParser(
        description="Dump raw 4352 B/page NAND from VK Capsula Pro over BootROM USB (1b8e:c003)"
    )
    ap.add_argument(
        "-o", "--output",
        default=os.path.join(REPO_ROOT, "dumps", "nand_full.bin"),
        help="Output file path (default: dumps/nand_full.bin)",
    )
    ap.add_argument(
        "--tpl-only",
        action="store_true",
        help="Dump only pages 0..6144 (~25.5 MiB: bootloader + reserved + tpl) for extract_tpl.py",
    )
    ap.add_argument("--start-page", type=int, default=0, help="First 4K page to dump (default: 0)")
    ap.add_argument("--pages", type=int, default=None, help="Total pages to dump (default: 131072)")
    ap.add_argument(
        "--chunk-pages",
        type=int,
        default=8192,
        help="Pages per BootROM pass (default: 8192 = ~34 MiB, max: 16384)",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Resume an interrupted dump from existing output file size",
    )
    ap.add_argument(
        "--ep0",
        action="store_true",
        help="Use pure amlusb EP0 read_mem instead of `local/update-tool/update read` (slower, no update binary needed)",
    )
    ap.add_argument(
        "--build-only",
        action="store_true",
        help="Only test assembling tools/nanddump.S into an @AML image without touching USB",
    )
    args = ap.parse_args()

    if args.chunk_pages < 1 or args.chunk_pages > MAX_CHUNK_PAGES:
        sys.exit(f"--chunk-pages must be between 1 and {MAX_CHUNK_PAGES}")

    print("[*] Assembling tools/nanddump.S -> @AML image...", flush=True)
    aml_img = build_nanddump_image()
    print(f"    OK ({len(aml_img)} bytes)", flush=True)
    if args.build_only:
        return

    use_ep0 = args.ep0
    if not use_ep0 and not (os.path.isfile(UP_BIN) and os.access(UP_BIN, os.X_OK)):
        print(f"[!] {UP_BIN} not found; falling back to slower EP0 read_mem (--ep0)", flush=True)
        use_ep0 = True

    total_pages = TPL_END_PAGE if args.tpl_only else (args.pages if args.pages is not None else TOTAL_PAGES)
    end_page = args.start_page + total_pages
    cur_page = args.start_page

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    mode = "wb"
    if args.resume and os.path.exists(args.output):
        existing_sz = os.path.getsize(args.output)
        if existing_sz % RAW_PAGE != 0:
            sys.exit(
                f"Existing file size ({existing_sz}) is not a multiple of {RAW_PAGE}; cannot --resume safely."
            )
        done_pages = existing_sz // RAW_PAGE
        cur_page = args.start_page + done_pages
        if cur_page >= end_page:
            print(f"[*] Dump already complete ({done_pages} pages in {args.output}).")
            return
        print(f"[*] Resuming {args.output} from page {cur_page} / {end_page}...", flush=True)
        mode = "ab"

    t0 = time.time()
    with open(args.output, mode) as out_f:
        while cur_page < end_page:
            cnt = min(args.chunk_pages, end_page - cur_page)
            pct = ((cur_page - args.start_page) / total_pages) * 100.0
            print(
                f"[{pct:5.1f}%] Dumping pages {cur_page}..{cur_page + cnt - 1} ({cnt} pages = {cnt * RAW_PAGE / 1048576:.1f} MiB)...",
                flush=True,
            )
            data = None
            for attempt in range(3):
                try:
                    data = dump_chunk(aml_img, cur_page, cnt, use_ep0=use_ep0)
                    break
                except Exception as e:
                    print(f"    [!] attempt {attempt + 1}/3 failed: {e}", flush=True)
                    if attempt == 2:
                        raise
                    time.sleep(2.0)

            out_f.write(data)
            out_f.flush()
            os.fsync(out_f.fileno())
            cur_page += cnt

    elapsed = time.time() - t0
    final_sz = os.path.getsize(args.output)
    print(
        f"\n=== DONE! Saved {args.output} ({final_sz} bytes, {final_sz // RAW_PAGE} pages) in {elapsed:.1f}s ===",
        flush=True,
    )
    if args.start_page == 0 and final_sz // RAW_PAGE >= TPL_END_PAGE:
        print(
            f"Next step:\n  python3 tools/extract_tpl.py {args.output} local/extracted/tpl_clean.bin",
            flush=True,
        )


if __name__ == "__main__":
    main()
