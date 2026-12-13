# Разработка приложений для VK Капсула Про (`Capsula-2`)

Данный документ описывает базовый программный стек **VK Капсула Про** (Amlogic A113D / AXG, стоковая прошивка на базе Buildroot 2022.11.1 + Linux 5.4.180), аппаратные интерфейсы, правила сосуществования со штатным `voice-agent` (Маруся) и практические рекомендации по разработке и деплою собственных приложений.

---

## 1. Базовый программный и аппаратный стек

| Слой | Фактические параметры (живая система) |
|---|---|
| **Архитектура / CPU** | `aarch64` (4× ARM Cortex-A53 до **1.416 ГГц**) |
| **Ядро Linux** | `5.4.180 #2 SMP PREEMPT aarch64` |
| **Дистрибутив / libc** | **Buildroot 2022.11.1**, **glibc 2.33** (`/lib/libc-2.33.so`), `libstdc++.so.6.0.28` |
| **ОЗУ** | 499 МиБ всего, **~315 МиБ свободно** (`MemAvailable`) в штатном простое |
| **Хранилище** | `/rom` (UBIFS RO, 95.6 МиБ) + `/data` (UBIFS RW, 182.9 МиБ, **~150–167 МиБ свободно**), объединены через **OverlayFS** (`/data/overlay/upper`) |
| **Графика** | **Нет 3D GPU** (нет Mali, OpenGL, Vulkan, X11, Wayland). Есть `/dev/fb0` (`480×480` ARGB8888) и аппаратный 2D-движок **`/dev/ge2d`** (`amlogic, ge2d-axg`) |
| **Аудио** | **PulseAudio 16.1** (системный демон, сокет `/tmp/pulse-*/native`, `auth-anonymous=1`) поверх ALSA `AML-AUGESOUND` (2× DSP-усилителя **ACM8625**: твитер + вуфер) |
| **Сеть и Discovery** | Wi-Fi (`wpa_supplicant` + `dhcpcd`), Bluetooth (`bluetoothd --plugin=a2dp,avrcp`), **Avahi mDNS** (`/var/run/avahi-daemon/socket`), `dbus-daemon --system`, `iptables` (`INPUT policy ACCEPT`), CA-сертификаты `/etc/ssl/certs/ca-certificates.crt` |
| **Предустановленные утилиты** | `ffmpeg`, `flac`, `pacat`, `paplay`, `pactl`, `aplay`, `amixer`, `avahi-publish-service`, `snapclient`, `snapserver`, `evtest`, `fbv`, `htop`, `iperf`, `dbus-send` |
| **Ключевые системные библиотеки** | `libpulse`, `libpulse-simple`, `libasound`, `libavcodec`/`libavformat`/`libswresample`, `libavahi-client`, `libdbus-1`, `libssl.so.1.1`, `libmbedtls`, `libpng16`, `libturbojpeg`, `libopus`, `libFLAC`, `libfftw3f`, `librlottie-image-loader` |

> **Важно про BusyBox:** в стоковом BusyBox отсутствуют `sed`, `id`, `strings`, `scp` и `sftp-server`. Для передачи файлов с хоста используйте `tar -cf - ... | ssh root@<IP> 'tar -xf - -C /data/...'`.

---

## 2. Графика и круглый экран (`480×480`)

### Параметры `/dev/fb0`
- **Панель:** круглый MIPI-DSI **ST7701**, разрешение **`480×480`** (виртуальное `480×960` — аппаратная двойная буферизация через `FBIOPAN_DISPLAY`).
- **Формат пикселя:** `ARGB8888` (`0xAARRGGBB`, `R=16, G=8, B=0, A=24`). Amlogic OSD **требует** выставлять альфа-канал `0xFF000000`, иначе пиксели будут прозрачными/чёрными.
- **Ориентация:** дисплей `/dev/fb0` физически перевёрнут на **180°** — при прямом выводе переворачивайте буфер (`dst[total - 1 - i] = src[i]`). Тачскрин `SITRONIX` уже отдаёт прямые координаты (**0°**), поворачивать их не нужно.
- **Подсветка:** `/sys/class/backlight/aml-bl/bl_power` (`0` = включена) и `/sys/class/backlight/aml-bl/brightness` (`0..255`).

### Геометрия круглого экрана
- Центр круга: `(240, 240)`, видимый радиус `R = 240 px`.
- **Безопасный вписанный квадрат:** `338×338` (`x, y ∈ [71..409]`). Всё за его углами срезается круглой маской корпуса.
- **Безопасная ширина строки на высоте `y`:**
  $$w_{\max}(y) = 2 \cdot \sqrt{R^2 - (y - 240)^2} - 2 \cdot \text{padding}$$
  При проектировании списков, карточек и кнопок следует динамически сужать ширину элементов сверху и снизу и использовать **радиальные элементы** (дуговой прогресс-бар по внешнему краю, круговые кнопки, свайпы между экранами).

### Рекомендуемые UI-стеки (без GPU)
1. **Rust + `tiny-skia` + `skrifa` (или `fontdue`) → `/dev/fb0`** *(рекомендуется для современных приложений)*:
   - Статический бинарник `aarch64-unknown-linux-musl` без внешних зависимостей.
   - Антиалиасинг, сглаженные дуги/кольца, градиенты, декодирование JPEG/PNG/WebP, полноценная кириллица (встроенный TTF/OTF).
   - 30–60 FPS на 4× Cortex-A53 при перерисовке по событиям (0% CPU в простое).
2. **Rust + Slint (`software-renderer`)** — декларативный UI поверх `/dev/fb0`.
3. **C/C++ + LVGL** — именно на LVGL написан штатный интерфейс `voice-agent`.
4. **C/C++ + SDL2 (`fbdev`)** или прямой вывод в `/dev/fb0`.

> **Чего избегать:** `eframe`/`egui` с `glow`/`wgpu`, Electron, Chromium, GTK4/GL, Qt Quick с OpenGL — на A113D нет 3D GPU, и без тяжёлого llvmpipe они не запустятся.

---

## 3. Ввод: мультитач и физические кнопки

Все устройства ввода доступны через стандартный Linux `evdev`:

| Устройство | Имя драйвера | Назначение |
|---|---|---|
| `/dev/input/event0` | `gpio-keys-polled` | Кнопка `mute` (`KEY_MICMUTE = 0xf8`) |
| `/dev/input/event1` | `SITRONIX` (CF1133, I2C1 `0x55`) | 5-точечный мультитач `0..479` (MT Protocol B, матрица 12×12, ориентация **0°**, без поворота) |
| `/dev/input/event2` | `ir_keypad` | ИК-приёмник |
| `/dev/input/event3` | `input_btrcu` | Bluetooth-пульт / медиа-кнопки |
| `/dev/input/event4` | `adc_keypad` | Аппаратные кнопки корпуса: `power` (`0x74`), `vol-` (`0x72`), `vol+` (`0x73`), `wifi` (`0x8b`), `<<` (`0x69`), `>>` (`0x6a`) |

Для монопольного захвата тача или кнопок используйте `ioctl(fd, EVIOCGRAB, 1)` (и обязательно отпускайте `EVIOCGRAB, 0` при выходе).

---

## 4. Аудиостек (PulseAudio + ALSA + ACM8625 DSP)

### Критически важно: играйте через PulseAudio, а НЕ напрямую в ALSA `hw:0,0`!
Конвейер звука колонки (см. `/etc/pulse/device.pa` и `/etc/asound.conf`):
```
[Ваше приложение] ──► PulseAudio sink "master" (48 kHz float32)
                           │
                           ▼
                   LADSPA "algo" (stereo_exp)
                           │
                           ▼
             ALSA "playback_48k_4ch" (48 kHz s16le 4ch)
                           │
                           ▼
          2× ACM8625 DSP (tweeter @ 0x2c + woofer @ 0x2e)
```

1. **PulseAudio работает как независимый системный демон** (`S50pulseaudio`) — он остаётся запущенным и при работающем `voice-agent`, и при его остановке.
2. **Поиск сокета PulseAudio:** демон запускается с `HOME=/`, поэтому его сокет лежит в `/tmp/pulse-*/native` (а не в `/root/.config/pulse`). При запуске из SSH или `S89usbgadget.sh` всегда передавайте:
   ```sh
   PULSE_SOCK=$(ls /tmp/pulse-*/native 2>/dev/null | head -n 1)
   export PULSE_SERVER="unix:$PULSE_SOCK"
   ```
   Авторизация анонимная (`auth-anonymous=1 auth-cookie-enabled=0`).
3. **Удобнейший способ вывода из статического musl-бинарника:**
   - Стримить raw PCM в `/usr/bin/pacat --playback --raw --format=s16le --rate=44100 --channels=2 --device=master --latency-msec=80` (или 48000 Гц).
   - Управлять громкостью и синхронизировать её с колонкой через `pactl set-sink-volume master <N>%` и `pactl get-sink-volume master`.
   - Альтернатива для динамических glibc-бинарников (`aarch64-unknown-linux-gnu` с glibc ≤ 2.33): линковаться с системной `/usr/lib/libpulse-simple.so.0`.

---

## 5. Периферия: LED-кольцо и датчики

- **RGB LED-кольцо (`/dev/aw20072`):** два контроллера AW20072 на I2C4 (`0x3a` и `0x3b`, 24 RGB-светодиода). Штатные анимации лежат в `/usr/share/voice-agent/led/*.json` (массив кадров `{duration, colors[24]}`).
- **Датчик освещённости (ROHM BH1730FVC, I2C1 `0x29`):**
  `/sys/bus/iio/devices/iio:device0/in_illuminance_both_input` — можно использовать для плавной автояркости экрана (ночной/дневной режим).
- **Датчик температуры и влажности (Sensirion SHT4x, I2C4 `0x44`):**
  - `/sys/class/hwmon/hwmon0/temp1_input` (в миллиградусах Цельсия, например `25669` = 25.67 °C)
  - `/sys/class/hwmon/hwmon0/humidity1_input` (в тысячных процента, например `36509` = 36.51%)
- **Avahi mDNS:** `/usr/bin/avahi-publish-service` и сокет `/var/run/avahi-daemon/socket` доступны из коробки — удобно для анонса `_spotify-connect._tcp`, AirPlay, HTTP-панелей.

---

## 6. Watchdog и два режима работы рядом с `voice-agent`

### Аппаратный `/dev/watchdog`
В штатном режиме `/dev/watchdog` (`meson-gxbb-wdt`) держит `voice-agent -mode=app -watchdog`, а его файловый дескриптор наследуют дочерние процессы `btctl` и `/tmp/tgclient`.

**Правило передачи управления (обязательно при остановке `voice-agent`):**
1. Завершить всех держателей fd: `killall -9 voice-agent btctl tgclient`.
2. Немедленно (в пределах 1–2 с) открыть `/dev/watchdog`, выставить `WDIOC_SETTIMEOUT = 60` и регулярно (раз в 2–5 с) слать `WDIOC_KEEPALIVE`.
3. При выходе из приложения сделать финальный `WDIOC_KEEPALIVE`, записать `'V'` (magic close), закрыть fd и запустить `/etc/init.d/S97voice-agent.sh start`.

### Два поддерживаемых архитектурных режима

1. **Режим A — Полноэкранное приложение по ярлыку:**
   - В простое приложение не запущено (0% RAM/CPU).
   - Пользователь нажимает кастомную иконку в меню навыков `LVGL_SkillsScreen` → фоновый `logread -f` ловит событие → останавливает `voice-agent` → запускает приложение с захватом `/dev/fb0`, `/dev/input/event1` и `/dev/watchdog` → по выходу возвращает `voice-agent`.
2. **Режим B — Фоновый демон + пробуждение UI по требованию:**
   - Фоновый демон (например, медиаплеер или сетевой сервис) работает постоянно рядом с `voice-agent`, выводит звук через общий PulseAudio sink `master` и держит mDNS/сеть/веб-интерфейс.
   - Когда пользователь нажимает ярлык в меню навыков **или** приходит внешнее событие (например, начало воспроизведения по сети), демон автоматически активирует полноэкранный UI (перехватывает `voice-agent` + `/dev/watchdog` + `/dev/fb0`).
   - При нажатии «Выход» / завершении сеанса UI корректно освобождает экран, делает magic close watchdog и возвращает штатный интерфейс `voice-agent`, при этом фоновый демон продолжает работать.

---

## 7. Интеграция в штатное меню навыков (`LVGL_SkillsScreen`)

Иконки навыков лежат в `/usr/share/voice-agent/lcd/image/skills/` (`icons/*_124_124.png`, `icons/*_80_80.png`, `small/*.png`). При записи через OverlayFS оригиналы в `/rom` остаются нетронутыми.

Известные слоты и их события в `logread`:

| Слот | Иконки | Событие в syslog (`logread`) |
|---|---|---|
| **Музыка** | `music_124_124.png`, `music_80_80.png`, `03_music.png`, `03_music_gray.png` | `request_reco_music` |
| **Радио (FM)** | `radio_124_124.png`, `radio_80_80.png`, `05_radio.png`, `05_radio_gray.png` | `request_radio` |
| **Новости** | `07_news.png` | `request_news` |

---

## 8. Кросс-компиляция, автозапуск и прокси

### Кросс-компиляция (рекомендуемый вариант: статический `musl`)
- **C / C++:** `local/toolchain/bin/aarch64-linux-musl-gcc -O2 -static ...`
- **Rust:**
  ```bash
  rustup target add aarch64-unknown-linux-musl
  CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=/path/to/aarch64-linux-musl-gcc \
    cargo build --release --target aarch64-unknown-linux-musl
  ```
  Используйте `rustls` + `ring` вместо OpenSSL, чтобы избежать проблем с системным `libssl.so.1.1`.
- **Go:** `CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build ...`

### Деплой и автозапуск
- Все пользовательские бинарники, конфиги и кэши храните в `/data/<app>/` (не засоряйте OverlayFS лишними мегабайтами, кроме необходимых иконок и хуков в `/etc/init.d/S89usbgadget.sh`).
- Перенос файлов с хоста:
  ```bash
  tar -cf - my_app | ssh root@<SPEAKER_IP> 'tar -xf - -C /data/my_app'
  ```
- Автозапуск при загрузке добавляйте в `/etc/init.d/S89usbgadget.sh` с `nohup ... >/dev/null 2>&1 </dev/null &`.
