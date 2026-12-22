# Пошаговый гайд: получение перманентного root на VK Capsula Pro

Данное руководство описывает проверенный, **неразрушающий** способ получения постоянного root-доступа по SSH (Dropbear) на **VK Капсула Про** (`Capsula-2`, Amlogic A113D / AXG) без модификации `boot_a` и `system_a`.

Все изменения записываются исключительно в верхний слой штатного **OverlayFS** (`/data/overlay/upper` в разделе `data`). При необходимости root полностью откатывается удалением 5 файлов.

---

## 0. Что понадобится

### Оборудование и пакеты на хосте
- Хост-машина с **Linux (x86_64)** и базовыми пакетами (Debian/Ubuntu):
  ```bash
  sudo apt install python3 libusb-1.0-0 openssl binutils-aarch64-linux-gnu gcc-aarch64-linux-gnu device-tree-compiler dropbear-bin picocom
  ```
  *(Вместо `dropbear-bin` можно использовать `qemu-user-static`, если ключ генерируется через `aarch64` `dropbearmulti`.)*
- Кабель USB для подключения к сервисному USB-порту платы колонки.
- **Штатный блок питания колонки** *(важно: от USB колонка не питается!)*.
- Доступ к локальной Wi-Fi сети, к которой подключена колонка, для входа по SSH после установки.

### Локальные бинарные файлы (размещаются в `local/`, не входят в git)

**1. Нужно заранее положить в `local/`** *(общие бинарники Amlogic A113D / AXG — подходят от комплекта для VK Capsula Mini)*:
```
local/
├── bootrom/
│   ├── bl2-code.img                 # Вендорский BL2 для AXG (инициализация DDR + RUN_FIP_IMG)
│   └── usbbl2runpara_ddrinit.bin    # 32-байтная структура параметров DDR init (cmd 0xc0df)
├── update-tool/
│   ├── update                       # Вендорский Amlogic USB CLI (x86_64)
│   └── stock-root/
│       ├── bin/x86_64/              # Shared-библиотеки libusb для update (LD_LIBRARY_PATH)
│       └── bin/aarch64/dropbearmulti # Статический aarch64 Dropbear (v2026.94+)
├── ramboot/
│   ├── Image                        # RAM-ядро Linux 6.18.x (aarch64, meson-nand + USB CDC ACM)
│   └── initramfs.cpio.gz            # Базовый initramfs с USB CDC ACM консолью (/capsula-ram-init)
└── dtc                              # Опционально (если нет системного /usr/bin/dtc)
```

**2. Создаётся автоматически по ходу гайда** *(заранее искать НЕ нужно)*:
- `dumps/nand_full.bin` / `dumps/nand_tpl.bin` — ваш собственный сырой бэкап NAND (Шаг 2);
- `local/extracted/tpl_clean.bin` — извлекается из вашего дампа скриптом `tools/extract_tpl.py` (Шаг 2);
- `local/ramboot/go_linux.bin`, `dropbear_ed25519_host_key`, `ubiattach`, `initramfs-nand.cpio.gz`, `pro-nand.dtb` — собираются скриптами (Шаги 3–4).
- Отдельный `local/toolchain` не обязателен — все скрипты автоматически используют системные `aarch64-linux-gnu-as/gcc/objcopy` из `PATH`.

---

## Шаг 1. Вход в режим BootROM USB (`1b8e:c003`)

1. Полностью обесточьте колонку (выньте штатный БП и USB-кабель) и подождите 10–15 секунд.
2. Замкните соответствующий контакт шины NAND (чтобы BootROM не смог прочитать BL2 с флеши и перешёл в USB-режим).
3. Подайте питание от **штатного БП**, подключите USB-кабель к хосту и снимите замыкание.
4. Проверьте, что колонка отвечает в BootROM:
   ```bash
   sudo python3 tools/amlusb.py
   ```
   Ожидаемый вывод:
   ```
   identify: 030100000001000f
   ```
5. Убедитесь, что замыкание с NAND снято и шина чистая (нет флюса/коротыша на `I/O5`):
   ```bash
   sudo python3 tools/nand_diag.py
   ```
   Ожидаемый вывод: `marker = 0x11223344`, `status = 0x000000e0`, `READ_ID (0x90): 98dc902676160800`.
   > **Важно:** если `READ_ID` искажён (`98dc900656160800` или `ffffffffffffffff`), аккуратно очистите контакты NAND спиртом/ватной палочкой и убедитесь, что перемычка снята.

---

## Шаг 2. Снятие полного бэкапа NAND и извлечение `tpl_clean.bin`

Перед любыми операциями **обязательно** снимите и сохраните полный сырой дамп NAND (131 072 страницы × 4352 Б ≈ 544 МиБ; `tools/dump_nand.py` автоматически собирает `tools/nanddump.S` в `@AML`-образ, делает `NAND RESET (0xFF)`, ждёт `tR` на каждой странице, проверяет маркер `0xdeadbeef` и заголовок `page 0`):

```bash
# Полный сырой дамп всего чипа NAND (512 МиБ + OOB/ECC):
sudo python3 tools/dump_nand.py --chunk-pages 2048 -o dumps/nand_full.bin

# Если процесс прервался по USB (err=-1) — передёрните питание+USB обратно в BootROM и продолжите:
sudo python3 tools/dump_nand.py --resume --chunk-pages 2048 -o dumps/nand_full.bin
```

> **Совет по стабильности USB:** используйте задний **USB 2.0** порт материнской платы (без хабов) и `--chunk-pages 2048` (~8.5 МиБ на чанк) — так реже случаются обрывы `LIBUSB_ERROR_IO (err=-1)`. После первого чанка скрипт сразу напечатает `[OK] page 0 header: ca526e0f...`.
>
> **Быстрый тест / быстрый старт (`--tpl-only`):** чтобы за ~25 секунд проверить дамп и сразу получить `tpl_clean.bin` (25.5 МиБ, 1 проход):
> ```bash
> sudo python3 tools/dump_nand.py --tpl-only -o dumps/nand_tpl.bin
> ```
> Выгрузка из DRAM идёт напрямую через нативный BootROM USB Bulk IN (`0x12` + `EP 0x81` в `tools/amlusb.py`) со сверкой начала/конца каждого чанка по EP0 — внешний бинарник `update` для снятия дампа не требуется.

Извлеките 100% чистый вендорский FIP (`BL30 + BL31 + U-Boot 2015.01`) голосованием 2-из-3 по трём резервным копиям раздела `tpl` (страницы 4096, 4608, 5632):
```bash
python3 tools/extract_tpl.py dumps/nand_full.bin local/extracted/tpl_clean.bin
# (или dumps/nand_tpl.bin, если снимали с --tpl-only)
```
Скрипт снимет чередующиеся 16 Б OOB/ECC с каждых 512 Б, исправит единичные сырые битфлипы голосованием 2-из-3 и проверит сигнатуру FIP TOC (`0xAA640001`).

> Не редактируйте `tpl_clean.bin`: BL2 проверяет SHA-256 и сертификаты BL30/BL31/BL33 внутри FIP.

---

## Шаг 3. Сборка 104-байтного трамплина `go_linux.bin`

Соберите AArch64 трамплин передачи управления из U-Boot `go` в ядро Linux (подойдёт системный `aarch64-linux-gnu-as` из `binutils-aarch64-linux-gnu` или `local/toolchain/bin/aarch64-linux-musl-as`):
```bash
aarch64-linux-gnu-as tools/go_linux.S -o /tmp/go_linux.o
aarch64-linux-gnu-objcopy -O binary /tmp/go_linux.o local/ramboot/go_linux.bin
ls -l local/ramboot/go_linux.bin   # ровно 104 байта
```

---

## Шаг 4. Сборка `pro-nand.dtb` и `initramfs-nand.cpio.gz`

Сгенерируйте SHA-512 хэш желаемого пароля для `root` (используйте надёжный пароль; после входа по SSH рекомендуется переключиться на вход по SSH-ключу):
```bash
HASH=$(openssl passwd -6 'ВАШ_НАДЁЖНЫЙ_ПАРОЛЬ')
python3 tools/build_nand_ramboot.py --password-hash "$HASH"
```
Скрипт автоматически:
1. Сгенерирует уникальный ED25519 host-ключ Dropbear в `local/ramboot/dropbear_ed25519_host_key` (если его ещё нет).
2. Скомпилирует статический aarch64 `ubiattach` из `tools/ubiattach.c`.
3. Соберёт `local/ramboot/initramfs-nand.cpio.gz` (добавит симлинк `/init -> capsula-ram-init`, снимет блокировку `check_storage`, положит `/sbin/ubiattach` и `/payload/*`).
4. Обновит `linux,initrd-end` в `dts/pro-nand.dts` и скомпилирует `local/ramboot/pro-nand.dtb` (с включённым NFC, удалённым `nand_rb0` и точными 9 разделами Capsula Pro, где все системные разделы `bootloader..system_b` помечены `read-only` — запись разрешена только в `mtd8 data`).

---

## Шаг 5. Загрузка RAM-Linux с доступом к NAND (`/dev/ttyACM0`)

Убедитесь, что колонка находится в BootROM USB (`1b8e:c003`), и запустите:
```bash
sudo python3 tools/go_nand.py
```
Что произойдёт автоматически (~15 секунд):
1. `amlusb.py` инициализирует 512 МиБ DDR командой BL2 `0xc0df`.
2. `update write` загрузит `tpl_clean.bin` в `0x02000000`, а BL2 командой `0xc0e1` запустит подлинные BL30 + BL31 + U-Boot 2015.01 (`v2_burning`, `identify = 0007001000000000`).
3. `update mwrite` зальёт в DRAM: `Image` (`0x01080000`), `pro-nand.dtb` (`0x01000000`), `initramfs-nand.cpio.gz` (`0x03000000`) и `go_linux.bin` (`0x02500000`).
4. U-Boot выполнит `echo; dcache off; icache off; go 0x02500000`.
5. На хосте появится USB-консоль **`/dev/ttyACM0`** с root-шеллом (`uid=0`), и скрипт выведет `/proc/mtd`.

Убедитесь, что в `/proc/mtd` **на колонке** (в выводе `go_nand.py` или внутри `sudo picocom -b 115200 /dev/ttyACM0`, **не на вашем ПК!**) видны все 9 разделов (`mtd0 bootloader` .. `mtd8 data`) с `erasesize = 00040000` (256 КиБ).
*(Если в `/proc/mtd` всего 2 раздела `"BIOS"` / `"BIOS1"` — вы смотрите `/proc/mtd` на своём ПК, а не в `picocom` на колонке!)*

> **ОБЯЗАТЕЛЬНАЯ ПРОВЕРКА БЕЗОПАСНОСТИ ПЕРЕД ЗАПИСЬЮ:**
> Подключитесь к колонке (`sudo picocom -b 115200 /dev/ttyACM0`, нажмите Enter → появится приглашение `~ #`) и выполните **внутри колонки**:
> ```sh
> /bin/busybox dmesg | /bin/busybox grep -iE "nand|mtd|ecc|bad"
> /bin/busybox cat /proc/mtd
> ```
> **НЕ монтируйте и НЕ пишите в `mtd8`, если:**
> - модель/ID NAND отличается от `Toshiba/Kioxia TC58NVG2S0H` (`98dc902676160800`, 512 МиБ, `erasesize = 00040000`);
> - в `dmesg` сыпятся ошибки `ECC failed` или десятки ложных `bad blocks` (единичные `Bad eraseblock` в `0..40` — это нормальные маркеры Amlogic в `bootloader`/`reserved`, а 1–10 заводских bad-блоков по чипу — норма для SLC NAND).
>
> При несовпадении просто обесточьте колонку — до `ubiattach` на флешку не записано ни одного байта.

---

## Шаг 6. Установка Dropbear SSH в `/data/overlay/upper`

Все команды этого шага выполняются **внутри консоли колонки** (`~ #` в `sudo picocom -b 115200 /dev/ttyACM0`):

> Внутри `initramfs-nand` апплеты BusyBox без симлинков вызываются через `/bin/busybox <команда>`.

### 6.1. Подключение `data` (`mtd8`) и учёт сдвига от заводских bad-блоков

Попробуйте подключить `mtd8`:
```sh
/sbin/ubiattach 8 0
```
- Если вывело **`Attached mtd8 -> ubi0`** — переходите сразу к п. 6.2.
- Если вывело **`UBI_IOCATT: Invalid argument`** — **ничего не сломалось!** Это сработала защита UBI. Проверьте причину:
  ```sh
  /bin/busybox dmesg | /bin/busybox tail -n 20
  ```
  Если видите строку вида:
  ```
  ubi0 error: ubi_attach: bad image sequence number XXXXX in PEB N, expected YYYYY
  ```
  — это значит, что на вашем чипе до `data` (в `boot_a..system_b`) есть **`N` заводских bad-блоков**. Штатный драйвер Amlogic (`amlnf`) при разметке пропускает их, сдвигая начало `data` вперёд на `N × 256 КиБ` (`N × 0x40000`), из-за чего `PEB 0..(N-1)` в `mtd8` — это хвост `system_b`, а настоящий `data` начинается с **`PEB N`**.

  1. Проверьте границу (в `PEB 0..(N-1)` один `image_seq` по смещению `0x18`, а начиная с `PEB N` — другой):
     ```sh
     for i in 0 1 2 3 4 5 6 7 8 9; do
       echo "=== PEB $i ==="
       /bin/busybox dd if=/dev/mtd8 bs=262144 skip=$i count=1 2>/dev/null | /bin/busybox hexdump -C -n 32
     done
     ```
  2. Выйдите из `picocom` (`Ctrl+A`, затем `Ctrl+X`), на ПК пересоберите `pro-nand.dtb` со сдвигом `--data-shift-blocks N` (подставьте ваш `N`, например `5`):
     ```bash
     python3 tools/build_nand_ramboot.py --password-hash "$HASH" --data-shift-blocks N
     ```
  3. Перезагрузите колонку в BootROM (передёрните БП + USB), повторите Шаг 5 (`sudo python3 tools/go_nand.py`) и снова откройте `picocom` — теперь `/sbin/ubiattach 8 0` сразу выдаст `Attached mtd8 -> ubi0`.

### 6.2. Копирование 5 файлов в `/data/overlay/upper` и чистое размонтирование

```sh
# 1. Монтируем UBIFS и проверяем структуру OverlayFS
/bin/busybox mkdir -p /mnt
/bin/busybox mount -t ubifs /dev/ubi0_0 /mnt
/bin/busybox ls -la /mnt /mnt/overlay

# 3. Устанавливаем 5 файлов ТОЛЬКО в верхний слой OverlayFS
U=/mnt/overlay/upper
/bin/busybox mkdir -p "$U/usr/sbin" "$U/etc/dropbear" "$U/etc/init.d" /mnt/overlay/work

/bin/busybox cp /payload/dropbearmulti "$U/usr/sbin/dropbearmulti"
/bin/busybox chmod 0755 "$U/usr/sbin/dropbearmulti"

/bin/busybox cp /payload/dropbear_ed25519_host_key "$U/etc/dropbear/dropbear_ed25519_host_key"
/bin/busybox chmod 0600 "$U/etc/dropbear/dropbear_ed25519_host_key"

/bin/busybox cp /payload/S89usbgadget.sh "$U/etc/init.d/S89usbgadget.sh"
/bin/busybox chmod 0755 "$U/etc/init.d/S89usbgadget.sh"

printf '/bin/sh\n/bin/ash\n' > "$U/etc/shells"
/bin/busybox chmod 0644 "$U/etc/shells"

HASH=$(/bin/busybox cat /payload/root_hash.txt)
[ -f "$U/etc/shadow" ] || /bin/busybox cp /payload/shadow.base "$U/etc/shadow"
/bin/busybox awk -F: -v OFS=: -v h="$HASH" '$1=="root"{$2=h} {print}' "$U/etc/shadow" > "$U/etc/shadow.new"
/bin/busybox mv "$U/etc/shadow.new" "$U/etc/shadow"
/bin/busybox chmod 0600 "$U/etc/shadow"

# 4. ОБЯЗАТЕЛЬНО: чистый сброс кэшей, размонтирование UBIFS и отключение UBI
/bin/busybox sync
/bin/busybox umount /mnt
/sbin/ubiattach -d 0
echo "CLEAN_UNMOUNT_OK"
```

---

## Шаг 7. Выход в штатную прошивку и проверка SSH

1. **Выполните полную физическую передёржку питания** (выдерните штатный БП и USB-кабель на 5–10 секунд, затем подключите только штатный БП без замыкания NAND).
   > **Почему нельзя `reboot -f`?** После запуска BL2 `0xc0e1` в энергонезависимом на время мягкого сброса AO-регистре `0xff80025c` остаётся установлен бит 31 (флаг USB-burn). Мягкий `reboot` вернёт плату в BootROM; только полное снятие питания сбрасывает этот флаг.
2. Дождитесь штатной загрузки колонки (~30–40 секунд) и подключения к вашей Wi-Fi сети.
3. Найдите IP-адрес колонки в DHCP-лизах роутера/AP и подключитесь по SSH:
   ```bash
   ssh root@<SPEAKER_IP>
   ```
4. Проверьте работу системы и лог запуска Dropbear:
   ```sh
   uname -a
   cat /proc/mtd
   cat /data/dropbear-boot.log
   ```
   *(В стоковом BusyBox отсутствует апплет `id` — это штатная особенность прошивки; используйте `cat /proc/self/status | grep Uid`.)*

---

## Шаг 8. Усиление безопасности и передача файлов

Если ваша сборка `dropbearmulti` поддерживает вход по публичным ключам (`DROPBEAR_SVR_PUBKEY_AUTH=1`), рекомендуется перевести доступ на SSH-ключи:
```bash
# На хосте — копируем свой публичный SSH-ключ
ssh root@<SPEAKER_IP> 'mkdir -p /root/.ssh && chmod 700 /root/.ssh && cat >> /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys' < ~/.ssh/id_ed25519.pub
```
> **Важно:** обязательно проверьте вход по ключу в **новой отдельной SSH-сессии** (`ssh -o PubkeyAuthentication=yes -o PasswordAuthentication=no root@<SPEAKER_IP>`), и **только после успешного входа** добавляйте флаг **`-s`** (запрет паролей) в `/etc/init.d/S89usbgadget.sh`. Некоторые сборки `dropbearmulti` скомпилированы без `DROPBEAR_SVR_PUBKEY_AUTH` — добавление `-s` без проверки заблокирует SSH-доступ.

> **Передача файлов:** в стоковом BusyBox колонки отсутствуют `scp` и `sftp-server`. Для копирования файлов с хоста используйте `tar` поверх `ssh`:
> ```bash
> tar -cf - my_file | ssh root@<SPEAKER_IP> 'tar -xf - -C /data/'
> ```

---

## Откат и аварийное восстановление

- **Полное удаление root** (возврат к 100% заводскому состоянию):
  Удалите 5 установленных файлов из `/data/overlay/upper` (`usr/sbin/dropbearmulti`, `etc/dropbear/dropbear_ed25519_host_key`, `etc/init.d/S89usbgadget.sh`, `etc/shells`, `etc/shadow`), выполните `sync` и перезагрузите колонку.
- **Аварийное восстановление**, если неудачная правка в `/data/overlay/upper` сломала загрузку или SSH:
  Войдите в BootROM (Шаг 1) → запустите `sudo python3 tools/go_nand.py` (Шаг 5) → подключите `mtd8` (`/sbin/ubiattach 8 0 && /bin/busybox mount -t ubifs /dev/ubi0_0 /mnt`) → исправьте или удалите проблемные файлы в `/mnt/overlay/upper` → `sync && umount /mnt && ubiattach -d 0` → передёрните БП.
