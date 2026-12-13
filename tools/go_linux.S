// 104-byte AArch64 handoff trampoline from vendor U-Boot (`go 0x02500000`) to Linux Image.
// Runs at EL2 on top of real vendor BL31 (PSCI / secmon / power domains already active).
//
// Assemble:
//   aarch64-linux-musl-as go_linux.S -o go_linux.o
//   aarch64-linux-musl-objcopy -O binary go_linux.o go_linux.bin

.text
.global _start
_start:
    // Mask all interrupts (DAIF)
    msr     daifset, #0xf

    // Soft-disconnect USB DWC2 gadget (DCTL.SftDiscon @ 0xff400804 bit 1)
    // so host cleanly drops U-Boot v2_burning before Linux re-enumerates USB ACM
    movz    x5, #0x0804
    movk    x5, #0xff40, lsl #16
    ldr     w6, [x5]
    orr     w6, w6, #0x2
    str     w6, [x5]

    // Disable Amlogic AXG hardware watchdog (0xffd0f0d0 = 0)
    movz    x5, #0xf0d0
    movk    x5, #0xffd0, lsl #16
    str     wzr, [x5]

    // If running in EL2, initialize architected timer offset and EL1 access
    mrs     x5, currentel
    cmp     x5, #0x8
    b.ne    1f
    msr     cntvoff_el2, xzr
    mov     x5, #0x3
    msr     cnthctl_el2, x5
1:
    // Flush I-cache and synchronize before branching to Linux Image
    ic      iallu
    dsb     sy
    isb

    // Linux AArch64 boot protocol: x0 = DTB physical address, x1..x3 = 0
    movz    x0, #0x0000
    movk    x0, #0x0100, lsl #16    // DTB at 0x01000000
    mov     x1, xzr
    mov     x2, xzr
    mov     x3, xzr
    movz    x4, #0x0000
    movk    x4, #0x0108, lsl #16    // Linux Image at 0x01080000
    br      x4
