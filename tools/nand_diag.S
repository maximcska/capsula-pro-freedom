.text
.global _start
_start:
    // NFC base x1 = 0xffe07800, result buf x6 = 0x02020000
    movz x1, #0x7800
    movk x1, #0xffe0, lsl #16
    movz x6, #0x0000
    movk x6, #0x0202, lsl #16

    // Pinmux (exact verified from nanddump.S)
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
    movz w2, #0x00e5
    str w2, [x1, #0x04]
    movz w2, #0x0000
    movk w2, #0x8000, lsl #16
    str w2, [x1, #0x00]

    // 1) CLE 0xFF (NAND RESET)
    movz w2, #0x78ff
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    movz w2, #0x3800
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]
    // Wait ~5ms for tRST
    movz x8, #0x0000
    movk x8, #0x0040, lsl #16
1:  subs x8, x8, #1
    b.ne 1b

    // 2) Read Status (CLE 0x70 + DRD)
    movz w2, #0x7870
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    movz w2, #0x3800
    movk w2, #0x0002, lsl #16        // DRD 1 byte (CE0)
    str w2, [x1, #0x00]
    movz w2, #0x3800
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]
    movz x8, #0x4000
2:  ldr w5, [x1, #0x00]
    lsr w5, w5, #22
    and w5, w5, #0x1f
    cbz w5, 3f
    subs x8, x8, #1
    b.ne 2b
3:  ldr w5, [x1, #0x10]              // NFC_REG_BUF
    str w5, [x6, #0x00]              // [0x02020000] = status

    // 3) Read ID (CLE 0x90, ALE 0x00, DRD x8)
    movz w2, #0x7890
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    movz w2, #0xb800
    movk w2, #0x0001, lsl #16
    str w2, [x1, #0x00]
    mov x9, #0
id_loop:
    movz w2, #0x3800
    movk w2, #0x0002, lsl #16        // DRD 1 byte
    str w2, [x1, #0x00]
    movz w2, #0x3800
    movk w2, #0x0003, lsl #16
    str w2, [x1, #0x00]
    str w2, [x1, #0x00]
    movz x8, #0x4000
4:  ldr w5, [x1, #0x00]
    lsr w5, w5, #22
    and w5, w5, #0x1f
    cbz w5, 5f
    subs x8, x8, #1
    b.ne 4b
5:  ldr w5, [x1, #0x10]
    add x10, x6, #0x10
    strb w5, [x10, x9]
    add x9, x9, #1
    cmp x9, #8
    b.lo id_loop

    // Magic marker at [0x02020020] = 0x11223344
    movz w5, #0x3344
    movk w5, #0x1122, lsl #16
    str w5, [x6, #0x20]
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
fin: b fin
