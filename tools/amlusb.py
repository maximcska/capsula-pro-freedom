#!/usr/bin/env python3
"""Minimal self-contained Amlogic BootROM USB client (1b8e:c003) using libusb-1.0 via ctypes."""
import ctypes
import os
import struct
import time

VID = 0x1B8E
PID = 0xC003
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_BOOTROM_DIR = os.path.join(REPO_ROOT, "local", "bootrom")

_lib = ctypes.CDLL("libusb-1.0.so.0")
_lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
_lib.libusb_init.restype = ctypes.c_int
_lib.libusb_exit.argtypes = [ctypes.c_void_p]
_lib.libusb_exit.restype = None
_lib.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
_lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
_lib.libusb_close.argtypes = [ctypes.c_void_p]
_lib.libusb_close.restype = None
_lib.libusb_control_transfer.argtypes = [
    ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint8,
    ctypes.c_uint16, ctypes.c_uint16,
    ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint,
]
_lib.libusb_control_transfer.restype = ctypes.c_int
_lib.libusb_bulk_transfer.argtypes = [
    ctypes.c_void_p, ctypes.c_uint8,
    ctypes.c_void_p, ctypes.c_int,
    ctypes.POINTER(ctypes.c_int), ctypes.c_uint,
]
_lib.libusb_bulk_transfer.restype = ctypes.c_int
_lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
_lib.libusb_claim_interface.restype = ctypes.c_int
_lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
_lib.libusb_release_interface.restype = ctypes.c_int


class AmlUSB:
    def __init__(self):
        self.ctx = ctypes.c_void_p()
        rc = _lib.libusb_init(ctypes.byref(self.ctx))
        if rc != 0:
            raise RuntimeError(f"libusb_init failed: {rc}")
        self.dev = None
        self.open()

    def open(self):
        self.close_dev()
        dev = _lib.libusb_open_device_with_vid_pid(self.ctx, VID, PID)
        if not dev:
            raise RuntimeError("Amlogic 1b8e:c003 not found")
        self.dev = ctypes.c_void_p(dev)
        self._claimed = (_lib.libusb_claim_interface(self.dev, 0) == 0)

    def close_dev(self):
        if self.dev:
            if getattr(self, "_claimed", False):
                _lib.libusb_release_interface(self.dev, 0)
                self._claimed = False
            _lib.libusb_close(self.dev)
            self.dev = None

    def close(self):
        self.close_dev()
        if self.ctx:
            _lib.libusb_exit(self.ctx)
            self.ctx = None

    def ctrl_in(self, req, val, idx, length, timeout=2000):
        buf = (ctypes.c_ubyte * length)()
        rc = _lib.libusb_control_transfer(self.dev, 0xC0, req, val, idx, buf, length, timeout)
        if rc < 0:
            raise RuntimeError(f"ctrl_in req=0x{req:02x} err={rc}")
        return bytes(buf[:rc])

    def ctrl_out(self, req, val, idx, data, timeout=5000):
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        rc = _lib.libusb_control_transfer(self.dev, 0x40, req, val, idx, buf, len(data), timeout)
        if rc < 0:
            raise RuntimeError(f"ctrl_out req=0x{req:02x} err={rc}")
        return rc

    def identify(self):
        return self.ctrl_in(0x20, 0, 0, 8, timeout=1500)

    def write_mem(self, addr, data):
        for i in range(0, len(data), 64):
            chunk = data[i:i + 64]
            if len(chunk) < 64:
                chunk = chunk + b"\x00" * (64 - len(chunk))
            for attempt in range(3):
                try:
                    self.ctrl_out(0x01, (addr >> 16) & 0xFFFF, addr & 0xFFFF, chunk, timeout=1500)
                    break
                except Exception as e:
                    if attempt == 2:
                        raise RuntimeError(f"write_mem failed at 0x{addr:08x} (off={i}): {e}")
                    time.sleep(0.2)
                    self.open()
            addr += 64

    def read_mem(self, addr, length):
        # WARNING: Never read BootROM range 0xffffxxxx via bRequest 0x02 (hangs USB endpoint).
        out = bytearray()
        while len(out) < length:
            n = min(64, length - len(out))
            chunk = self.ctrl_in(0x02, (addr >> 16) & 0xFFFF, addr & 0xFFFF, 64, timeout=2000)
            out += chunk[:n]
            addr += 64
        return bytes(out)

    def bulk_in(self, ep, length, timeout=5000):
        buf = (ctypes.c_ubyte * length)()
        transferred = ctypes.c_int(0)
        rc = _lib.libusb_bulk_transfer(self.dev, ep, buf, length, ctypes.byref(transferred), timeout)
        if rc != 0:
            raise RuntimeError(f"bulk_in ep=0x{ep:02x} len={length} err={rc}")
        return bytes(buf[:transferred.value])

    def read_bulk_mem(self, addr, length, progress=None):
        """High-speed BootROM bulk DRAM read via REQ_RD_LARGE_MEM (0x12) + bulk IN EP 0x81.

        Uses 64 KiB chunks of 4 KiB blocks (same wire format as Amlogic `update dump`),
        falling back to EP0 `read_mem` only for any sub-512-byte tail.
        """
        EP_IN = 0x81
        REQ_RD_LARGE_MEM = 0x12
        CHUNK = 0x10000     # 64 KiB per 0x12 command
        BLOCK_MAX = 0x1000  # 4 KiB
        BLOCK_MIN = 0x200   # 512 B HS bulk MPS

        out = bytearray()
        cur = addr
        end = addr + length
        seq = 0
        while cur < end:
            left = end - cur
            if left >= CHUNK:
                n, block = CHUNK, BLOCK_MAX
            elif left >= BLOCK_MAX:
                n, block = left - (left % BLOCK_MAX), BLOCK_MAX
            elif left >= BLOCK_MIN:
                n, block = left - (left % BLOCK_MIN), BLOCK_MIN
            else:
                out += self.read_mem(cur, left)
                cur += left
                if progress:
                    progress(len(out), length)
                break

            seq += 1
            setup = struct.pack("<IIII", cur, n, 0, seq)
            self.ctrl_out(REQ_RD_LARGE_MEM, block, n // block, setup, timeout=5000)

            got_total = 0
            empty = 0
            while got_total < n:
                part = self.bulk_in(EP_IN, n - got_total, timeout=5000)
                if not part:
                    empty += 1
                    if empty > 5:
                        raise RuntimeError(f"bulk IN stalled at 0x{cur + got_total:08x}")
                    continue
                empty = 0
                out += part
                got_total += len(part)

            cur += n
            if progress:
                progress(len(out), length)
        return bytes(out)

    def run(self, addr, flags=0x10):
        payload = struct.pack("<I", addr | flags)
        self.ctrl_out(0x05, (addr >> 16) & 0xFFFF, addr & 0xFFFF, payload, timeout=5000)

    def ensure_ddr(self, bootrom_dir=DEFAULT_BOOTROM_DIR):
        pat = bytes(range(64))
        bl2 = open(os.path.join(bootrom_dir, "bl2-code.img"), "rb").read()
        param = open(os.path.join(bootrom_dir, "usbbl2runpara_ddrinit.bin"), "rb").read()
        for attempt in range(5):
            try:
                self.write_mem(0xFFFC0000, bl2)
                rb = self.read_mem(0xFFFC0000, 64)
                if rb != bl2[:64]:
                    print(f"    BL2 readback mismatch (attempt {attempt+1})")
                    time.sleep(0.5)
                    continue
                self.write_mem(0xFFFCC000, param)
                self.run(0xFFFC0000)
                time.sleep(1.0)
                self.write_mem(0x0200C000, pat)
                if self.read_mem(0x0200C000, 64) == pat:
                    return True
                print(f"    DDR check failed (attempt {attempt+1})")
            except Exception as e:
                print(f"    retry {attempt+1}: {e}")
                time.sleep(0.5)
                self.open()
        raise RuntimeError("ensure_ddr failed after 5 attempts")


if __name__ == "__main__":
    u = AmlUSB()
    print("identify:", u.identify().hex())
    u.close()
