# VK Capsula Pro (Amlogic A113D / AXG) — Root & Hardware Research

Инструменты и документация для получения **постоянного неразрушающего root-доступа (Dropbear SSH)** на умной колонке **VK Капсула Про** (`Capsula-2`, SoC **Amlogic A113D / AXG**, 512 МиБ DDR, 512 МиБ SLC NAND Toshiba/Kioxia `TC58NVG2S0H`, круглый сенсорный дисплей 480×480) без аппаратного UART — через USB BootROM (`1b8e:c003`).

## Ключевые особенности подхода
- **100% неразрушающий root**: системные разделы (`bootloader`, `tpl`, `boot_a`, `boot_b`, `system_a`, `system_b`) **не модифицируются**. Dropbear SSH, host-ключ и скрипт автозапуска ставятся только в верхний слой штатного **OverlayFS** (`/data/overlay/upper`, раздел `data`). Полный откат к заводской прошивке — удаление 5 файлов.
- **Подлинный стек запуска (`BL2 → BL30 + BL31 + U-Boot → Linux`)**: вместо хрупких самодельных EL3→EL2 стабов используется вендорский BL2 (`cmd 0xc0e1`, `RUN_FIP_IMG`), поднимающий настоящие BL30, BL31 и U-Boot 2015.01 в DRAM, откуда 104-байтный AArch64 трамплин запускает RAM-Linux с USB-консолью `/dev/ttyACM0` и полноценным MTD/UBI-доступом к NAND.
- **Документированный стек для разработки приложений**: описание живой ОС (Buildroot 2022.11.1, glibc 2.33, PulseAudio 16.1, `/dev/fb0`, `evdev`, LED-кольцо, датчики, `/dev/watchdog`) и безопасного сосуществования со штатным `voice-agent`.

## Архитектура цепочки загрузки

```mermaid
flowchart LR
    A["BootROM USB<br/>1b8e:c003 (EL3)"] -->|"EP0 write_mem + cmd 0xc0df"| B["Vendor BL2<br/>Init 512 MiB DDR"]
    B -->|"update write tpl_clean.bin<br/>+ cmd 0xc0e1 (RUN_FIP_IMG)"| C["Vendor BL30 + BL31 (EL3)<br/>+ U-Boot 2015.01 (v2_burning)"]
    C -->|"update mwrite Image/DTB/initrd<br/>+ echo; dcache off; icache off; go"| D["104 B Trampoline<br/>go_linux.S (EL2)"]
    D --> E["RAM-Linux 6.18<br/>/dev/ttyACM0 + MTD/UBI"]
    E -->|"Mount mtd8 (data UBIFS)<br/>Write /data/overlay/upper"| F["Stock Linux 5.4.180<br/>OverlayFS + Dropbear SSH :22"]
```

## Структура репозитория

```
.
├── README.md                      # Этот обзор
├── docs/
│   ├── GUIDE.md                   # Пошаговый гайд получения перманентного root на Capsula Pro
│   ├── TECHNICAL.md               # Технический разбор реализации: что, как и почему используется
│   ├── HARDWARE.md                # Железо A113D, карта 9 разделов NAND, протокол и запреты
│   └── APP-DEV.md                 # Базовый стек ОС и гайд по разработке приложений под колонку
├── dts/
│   └── pro-nand.dts               # Mainline Device Tree для Capsula Pro (512 MiB, 9 MTD, без nand_rb0)
└── tools/
    ├── amlusb.py                  # Самодостаточный клиент BootROM USB (ctypes + libusb-1.0)
    ├── boot_uboot.py              # Поднятие DDR + запуск вендорского FIP (0xc0e1) в v2_burning
    ├── go_direct.py               # Запуск RAM-Linux (/dev/ttyACM0, без NAND)
    ├── go_nand.py                 # Запуск RAM-Linux (/dev/ttyACM0 + доступ к NAND/UBI)
    ├── build_nand_ramboot.py      # Сборка pro-nand.dtb + initramfs-nand.cpio.gz
    ├── go_linux.S                 # 104-байтный AArch64 трамплин передачи управления Linux
    ├── mkbl2.py                   # Упаковщик @AML образов для BootROM RUN
    ├── extract_tpl.py             # Извлечение чистого tpl_clean.bin (2-из-3 voting) из дампа NAND
    ├── sanitize_dump.py           # Создание обезличенной копии сырого дампа NAND
    ├── bch8_fix.c                 # Офлайн-декодер Amlogic AXG BCH-8 ECC (GF(2^14), poly 0x402b)
    ├── ubiattach.c                # Статический aarch64 ubiattach для initramfs
    ├── nanddump.S                 # Низкоуровневый EL3 NFC дампер страниц NAND
    ├── dump_nand.py               # Host-скрипт снятия полного дампа NAND или области tpl по BootROM USB
    ├── nand_diag.S / .py          # EL3 диагностика NAND (RESET + STATUS + READ_ID)
    └── payload/
        └── S89usbgadget.sh        # Init-скрипт автозапуска Dropbear SSH в OverlayFS
```

> **Примечание о бинарниках и бэкапах:** проприетарные вендорские образы (`bl2-code.img`, `tpl_clean.bin`, ядро, `update`), дампы NAND (`dumps/nand_full.bin`) и приватные SSH-ключи намеренно исключены из git (`.gitignore`: `dumps/`, `local/`).

## Документация
1. **[Пошаговый гайд получения root](docs/GUIDE.md)** — полная инструкция от входа в BootROM до рабочего SSH и отката.
2. **[Техническое описание реализации](docs/TECHNICAL.md)** — детально о том, какие механизмы используются и почему выбран именно этот путь.
3. **[Аппаратная платформа и NAND](docs/HARDWARE.md)** — SoC, память, таблица разделов, BCH-8 ECC, диагностика шин и критические запреты.
4. **[Разработка приложений и базовый стек](docs/APP-DEV.md)** — стек ОС (Buildroot/glibc/PulseAudio/fbdev/evdev/LED/сенсоры), режимы работы рядом с `voice-agent`, кросс-компиляция и деплой.

## Предупреждение
Все манипуляции с BootROM и NAND выполняются на ваш страх и риск. **Обязательно снимите и проверьте полный дамп NAND перед любыми изменениями.** Никогда не выполняйте `store init 3` в вендорском U-Boot — эта команда стирает весь чип NAND.
