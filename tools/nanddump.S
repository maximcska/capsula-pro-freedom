// EL3 Meson AXG NFC raw NAND page dumper (4352 B/page: 8x(512B data + 16B OOB/ECC) + 128B pad).
// Parameters at 0xfffcc100: [0]=start_page (u32), [4]=count (u32), [8]=dram_dst_addr (u32).
// Ends with 3s hardware watchdog reset back to BootROM.

.text
.global _start
_start:
    mrs x5, sctlr_el1
    bic x0, x5, #1
    msr sctlr_el1, x0
    isb

    movz x1, #0x7800
    movk x1, #0xffe0, lsl #16       // NFC base 0xffe07800

    // Pinmux
    movz x2, #0x4480
    movk x2, #0xff63, lsl #16
    movz w3, #0x1111
    movk w3, #0x1111, lsl #16
    str w3, [x2]
    movz w3, #0x2222
    movk w3, #0x0022, lsl #16
    str w3, [x2, #4]

    // Clocks
    movz x2, #0xc140
    movk x2, #0xff63, lsl #16
    ldr w3, [x2]
    movz w4, #0x0400
    movk w4, #0x0400, lsl #16
    orr w3, w3, w4
    str w3, [x2]
    movz x2, #0xc25c
    movk x2, #0xff63, lsl #16
    movz w3, #0x80
    str w3, [x2]
    movz x2, #0x7000
    movk x2, #0xffe0, lsl #16
    movz w3, #0x0245
    movk w3, #0x9000, lsl #16
    str w3, [x2]

    // CFG = 0xE5 + soft reset
    movz w2, #0x00e5
    str w2, [x1, #0x04]
    movz w2, #0x0000
    movk w2, #0x8000, lsl #16
    str w2, [x1, #0x00]

    // Send NAND RESET (CLE 0xFF) + ~5ms wait so chip exits any wedged state after BootROM pin short
    movz w2, #0x78ff
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    movz w2, #0x38ff
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]
    movz x8, #0x0000
    movk x8, #0x0040, lsl #16
1:  subs x8, x8, #1
    b.ne 1b

    // Read parameters from 0xfffcc100
    movz x11, #0xc100
    movk x11, #0xfffc, lsl #16
    ldr w9, [x11]                   // start_page
    ldr w10, [x11, #4]              // count
    ldr w6, [x11, #8]               // dram_dst_addr
    uxtw x6, w6

next:
    // CLE 0x00 (READ0)
    movz w2, #0x7800
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    // CA0, CA1 = 0
    movz w2, #0xb800
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]
    // PA0..PA2 (row = page number)
    and w12, w9, #0xff
    movz w18, #0xb800
    movk w18, #0x0001, lsl #16
    orr w12, w12, w18
    str w12, [x1, #0x00]
    lsr w13, w9, #8
    and w13, w13, #0xff
    orr w13, w13, w18
    str w13, [x1, #0x00]
    lsr w14, w9, #16
    and w14, w14, #0xff
    orr w14, w14, w18
    str w14, [x1, #0x00]
    // CLE 0x30 (READSTART)
    movz w2, #0x7830
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    // IDLE + wait for command FIFO to drain, then wait >= 60us for NAND tR (nand_rb0 is unconnected)
    movz w2, #0x38ff
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    movz x8, #0x4000
2:  ldr w5, [x1, #0x00]
    lsr w5, w5, #22
    and w5, w5, #0x1f
    cbz w5, 3f
    subs x8, x8, #1
    b.ne 2b
3:  movz x8, #0x8000
4:  subs x8, x8, #1
    b.ne 4b

    // ADL/ADH (base 0x00300000 / 0x00310000)
    and w15, w6, #0xffff
    movz w18, #0x0000
    movk w18, #0x0030, lsl #16
    orr w15, w15, w18
    str w15, [x1, #0x00]
    lsr w16, w6, #16
    movz w18, #0x0000
    movk w18, #0x0031, lsl #16
    orr w16, w16, w18
    str w16, [x1, #0x00]

    // AIL/AIH -> 0x0FF00000 (info buffer)
    movz w17, #0x0000
    movk w17, #0x0032, lsl #16
    str w17, [x1, #0x00]
    movz w17, #0x0ff0
    movk w17, #0x0033, lsl #16
    str w17, [x1, #0x00]

    // N2M raw 4352 bytes (0x1100)
    movz w2, #0x1100
    movk w2, #0x0022, lsl #16
    str w2, [x1, #0x00]
    movz w2, #0x3800
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]

    // Poll command FIFO empty
    movz x8, #0x4000
    movk x8, #0x00ff, lsl #16
9:  ldr w5, [x1, #0x00]
    lsr w5, w5, #22
    and w5, w5, #0x1f
    cbz w5, 10f
    subs x8, x8, #1
    b.ne 9b
10: movz w18, #0x1100
    add x6, x6, x18
    add w9, w9, #1
    subs w10, w10, #1
    b.ne next

    // Completion marker
    movz w5, #0xbeef
    movk w5, #0xdead, lsl #16
    str w5, [x6]
    dmb sy

    // Watchdog 3s reset back to BootROM
    movz x1, #0xf0d0
    movk x1, #0xffd0, lsl #16
    str wzr, [x1, #0xc]
    movz w2, #3000
    str w2, [x1, #0x8]
    movz w3, #0x5dc0
    movk w3, #0x0324, lsl #16
    str w3, [x1]
11: b 11b
