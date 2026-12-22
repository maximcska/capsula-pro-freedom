#!/usr/bin/env python3
"""Build pro-nand.dtb and initramfs-nand.cpio.gz for VK Capsula Pro RAM-root + persistent SSH install.

Usage:
  python3 tools/build_nand_ramboot.py --password-hash '<SHA512_CRYPT_HASH>'
  # Generate hash on Linux: openssl passwd -6 'your-strong-password'
"""
import argparse
import gzip
import os
import shutil
import subprocess
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)

SHADOW_BASE = """\
root::::::::
daemon:*:::::::
bin:*:::::::
sys:*:::::::
sync:*:::::::
mail:*:::::::
www-data:*:::::::
operator:*:::::::
nobody:*:::::::
avahi:*:::::::
dbus:*:::::::
dhcpcd:*:::::::
pulse:*:::::::
"""


def parse_cpio(buf: bytes):
    entries = []
    pos = 0
    while pos < len(buf):
        assert buf[pos:pos + 6] == b"070701", f"bad cpio magic at {pos}"
        vals = [int(buf[pos + 6 + i * 8 : pos + 14 + i * 8], 16) for i in range(13)]
        ino, mode, uid, gid, nlink, mtime, fsz, dmaj, dmin, rmaj, rmin, nsz, chk = vals
        name_start = pos + 110
        name = buf[name_start : name_start + nsz - 1].decode()
        data_start = (name_start + nsz + 3) & ~3
        data = buf[data_start : data_start + fsz]
        pos = (data_start + fsz + 3) & ~3
        if name == "TRAILER!!!":
            break
        entries.append(dict(
            ino=ino, mode=mode, uid=uid, gid=gid, nlink=nlink, mtime=mtime,
            dmaj=dmaj, dmin=dmin, rmaj=rmaj, rmin=rmin, name=name, data=data,
        ))
    return entries


def write_cpio(entries) -> bytes:
    out = bytearray()
    for e in entries:
        nb = e["name"].encode() + b"\x00"
        data = e["data"]
        hdr = (
            f"070701{e['ino']:08x}{e['mode']:08x}{e['uid']:08x}{e['gid']:08x}"
            f"{e['nlink']:08x}{e['mtime']:08x}{len(data):08x}"
            f"{e['dmaj']:08x}{e['dmin']:08x}{e['rmaj']:08x}{e['rmin']:08x}"
            f"{len(nb):08x}{0:08x}"
        ).encode()
        rec = hdr + nb
        rec += b"\x00" * ((4 - len(rec) % 4) % 4)
        rec += data
        rec += b"\x00" * ((4 - len(rec) % 4) % 4)
        out += rec
    tr_name = b"TRAILER!!!\x00"
    tr = (f"070701" + "0" * 88 + f"{len(tr_name):08x}" + "0" * 8).encode() + tr_name
    tr += b"\x00" * ((4 - len(tr) % 4) % 4)
    out += tr
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description="Build pro-nand.dtb and initramfs-nand.cpio.gz")
    ap.add_argument("--password-hash", default="", help="SHA-512 shadow hash for root (openssl passwd -6)")
    ap.add_argument("--base-initramfs", default=os.path.join(REPO_ROOT, "local", "ramboot", "initramfs.cpio.gz"))
    ap.add_argument("--dropbear", default=os.path.join(REPO_ROOT, "local", "update-tool", "stock-root", "bin", "aarch64", "dropbearmulti"))
    ap.add_argument("--ubiattach", default=os.path.join(REPO_ROOT, "local", "ramboot", "ubiattach"))
    ap.add_argument("--hostkey", default=os.path.join(REPO_ROOT, "local", "ramboot", "dropbear_ed25519_host_key"))
    ap.add_argument("--dts", default=os.path.join(REPO_ROOT, "dts", "pro-nand.dts"))
    ap.add_argument("--dtc", default=os.path.join(REPO_ROOT, "local", "dtc"))
    ap.add_argument("--out-dir", default=os.path.join(REPO_ROOT, "local", "ramboot"))
    ap.add_argument(
        "--data-shift-blocks",
        type=int,
        default=0,
        help="Shift mtd8 (data) start forward by N*256 KiB (0x40000) to match Amlogic amlnf skip of N factory bad blocks in boot_a..system_b",
    )
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)

    # 1. Generate a fresh ED25519 Dropbear host key locally if missing
    if not os.path.exists(args.hostkey):
        print(f"Generating new ED25519 Dropbear host key: {args.hostkey}")
        x86_dropbear = os.path.join(REPO_ROOT, "local", "update-tool", "stock-root", "bin", "x86_64", "dropbearmulti")
        native_key = shutil.which("dropbearkey")
        qemu = shutil.which("qemu-aarch64-static") or shutil.which("qemu-aarch64")
        if native_key:
            subprocess.run([native_key, "-t", "ed25519", "-f", args.hostkey], check=True)
        elif os.path.isfile(x86_dropbear) and os.access(x86_dropbear, os.X_OK):
            subprocess.run([x86_dropbear, "dropbearkey", "-t", "ed25519", "-f", args.hostkey], check=True)
        elif qemu:
            subprocess.run([qemu, args.dropbear, "dropbearkey", "-t", "ed25519", "-f", args.hostkey], check=True)
        else:
            sys.exit(
                "Cannot generate Dropbear host key: neither `dropbearkey`, x86_64 `dropbearmulti`, nor `qemu-aarch64(-static)` found.\n"
                "Install e.g.: sudo apt install dropbear-bin   (or qemu-user-static)"
            )

    # 2. Ensure static aarch64 ubiattach binary exists
    if not os.path.exists(args.ubiattach):
        cc = None
        for cand in [
            os.path.join(REPO_ROOT, "local", "toolchain", "bin", "aarch64-linux-musl-gcc"),
            shutil.which("aarch64-linux-musl-gcc"),
            shutil.which("aarch64-linux-gnu-gcc"),
        ]:
            if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
                cc = cand
                break
        if not cc:
            sys.exit("No aarch64 cross-compiler found (install gcc-aarch64-linux-gnu or place musl toolchain in local/toolchain).")
        src = os.path.join(TOOLS_DIR, "ubiattach.c")
        print(f"Cross-compiling {src} -> {args.ubiattach} (using {cc})")
        subprocess.run([cc, "-O2", "-static", "-o", args.ubiattach, src], check=True)

    # 3. Build initramfs-nand.cpio.gz
    raw = gzip.decompress(open(args.base_initramfs, "rb").read())
    entries = parse_cpio(raw)

    # Allow NAND /dev/mtd* access inside capsula-ram-init
    for e in entries:
        if e["name"] == "capsula-ram-init":
            script = e["data"].decode()
            script = script.replace("\ncheck_storage\n", "\n# check_storage disabled\n")
            script = script.replace("\n    check_storage\n", "\n    # check_storage disabled\n")
            e["data"] = script.encode()

    next_ino = max(e["ino"] for e in entries) + 1

    def add_entry(name, mode, data=b"", nlink=1):
        nonlocal next_ino
        entries.append(dict(
            ino=next_ino, mode=mode, uid=0, gid=0, nlink=nlink, mtime=0,
            dmaj=0, dmin=0, rmaj=0, rmin=0, name=name, data=data,
        ))
        next_ino += 1

    s89_bytes = open(os.path.join(TOOLS_DIR, "payload", "S89usbgadget.sh"), "rb").read()
    add_entry("init", 0o120777, b"capsula-ram-init")
    add_entry("sbin/ubiattach", 0o100755, open(args.ubiattach, "rb").read())
    add_entry("payload", 0o040755, b"", nlink=2)
    add_entry("payload/dropbearmulti", 0o100755, open(args.dropbear, "rb").read())
    add_entry("payload/dropbear_ed25519_host_key", 0o100600, open(args.hostkey, "rb").read())
    add_entry("payload/S89usbgadget.sh", 0o100755, s89_bytes)
    add_entry("payload/shadow.base", 0o100600, SHADOW_BASE.encode())
    if args.password_hash:
        add_entry("payload/root_hash.txt", 0o100600, (args.password_hash.strip() + "\n").encode())
    else:
        print("Note: --password-hash not supplied; configure /mnt/overlay/upper/etc/shadow or authorized_keys manually.")

    gz_bytes = gzip.compress(write_cpio(entries), compresslevel=9)
    initrd_path = os.path.join(args.out_dir, "initramfs-nand.cpio.gz")
    open(initrd_path, "wb").write(gz_bytes)
    print(f"Built {initrd_path}: {len(gz_bytes)} bytes ({len(entries)} entries)")

    # 4. Update linux,initrd-end (and optional bad-block data shift) in DTS and compile pro-nand.dtb
    initrd_start = 0x03000000
    initrd_end = initrd_start + len(gz_bytes)
    dts_text = open(args.dts, "r").read()
    import re
    dts_text = re.sub(r"linux,initrd-start = <0x[0-9a-fA-F]+>;", f"linux,initrd-start = <0x{initrd_start:08x}>;", dts_text)
    dts_text = re.sub(r"linux,initrd-end = <0x[0-9a-fA-F]+>;", f"linux,initrd-end = <0x{initrd_end:08x}>;", dts_text)

    if args.data_shift_blocks < 0 or args.data_shift_blocks > 64:
        sys.exit("--data-shift-blocks must be between 0 and 64")
    if args.data_shift_blocks > 0:
        shift = args.data_shift_blocks * 0x40000
        sysb_sz = 0x7800000 + shift
        data_off = 0x12800000 + shift
        data_sz = 0xD800000 - shift
        assert data_off + data_sz == 0x20000000
        dts_text, n1 = re.subn(
            r"(label = \"system_b\";\s*reg = <0xb000000 )0x7800000(>;)",
            rf"\g<1>0x{sysb_sz:x}\g<2>",
            dts_text,
            count=1,
        )
        dts_text, n2 = re.subn(
            r"partition@12800000(\s*\{\s*label = \"data\";\s*reg = <)0x12800000 0xd800000(>;)",
            rf"partition@{data_off:x}\g<1>0x{data_off:x} 0x{data_sz:x}\g<2>",
            dts_text,
            count=1,
        )
        if n1 != 1 or n2 != 1:
            sys.exit(f"Failed to apply --data-shift-blocks={args.data_shift_blocks} to {args.dts} (n1={n1}, n2={n2})")
        print(
            f"Applied --data-shift-blocks={args.data_shift_blocks} (+0x{shift:x}): "
            f"system_b size=0x{sysb_sz:x}, data=0x{data_off:x}..0x20000000 (size=0x{data_sz:x})"
        )

    tmp_dts = os.path.join(args.out_dir, "pro-nand.generated.dts")
    dtb_path = os.path.join(args.out_dir, "pro-nand.dtb")
    open(tmp_dts, "w").write(dts_text)
    dtc = args.dtc if (os.path.isfile(args.dtc) and os.access(args.dtc, os.X_OK)) else shutil.which("dtc")
    if not dtc:
        sys.exit("dtc not found (place in local/dtc or install device-tree-compiler).")
    subprocess.run([dtc, "-I", "dts", "-O", "dtb", "-o", dtb_path, tmp_dts], check=True)
    print(f"Built {dtb_path}: {os.path.getsize(dtb_path)} bytes (initrd 0x{initrd_start:08x}..0x{initrd_end:08x})")


if __name__ == "__main__":
    main()
