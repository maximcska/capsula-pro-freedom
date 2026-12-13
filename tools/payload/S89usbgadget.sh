#!/bin/sh
# Placed in /data/overlay/upper/etc/init.d/S89usbgadget.sh
# Runs from /etc/init.d/rcS after S02datamount.sh and S04overlaymount.sh.
if [ "$1" = "start" ] || [ -z "$1" ]; then
    (
        iptables -I INPUT -p tcp --dport 22 -j ACCEPT 2>/dev/null || true
        if ! pgrep -f 'dropbearmulti dropbear' >/dev/null 2>&1; then
            if [ -x /usr/sbin/dropbearmulti ] && [ -f /etc/dropbear/dropbear_ed25519_host_key ]; then
                /usr/sbin/dropbearmulti dropbear -r /etc/dropbear/dropbear_ed25519_host_key -p 22 2>>/data/dropbear.log
            fi
        fi
        sleep 2
        {
            echo "=== dropbear boot ==="
            ps | grep dropbear
            ip addr 2>/dev/null || ifconfig 2>/dev/null
        } > /data/dropbear-boot.log 2>&1
    ) </dev/null >/dev/null 2>&1 &
fi
echo "adb is now controlled by voice-agent"
