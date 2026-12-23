#!/bin/bash
# Only run inside the disposable image chroot.
set -euo pipefail
umask 022
[[ -f /run/adsb-image-build && $(dpkg --print-architecture) == arm64 ]]
cd /opt/adsb-platform/source
export DEBIAN_FRONTEND=noninteractive SYSTEMD_OFFLINE=1
apt-mark showmanual | sort > /run/manual-before
printf 'Acquire::Retries "4";\nAcquire::Languages "none";\n' >/etc/apt/apt.conf.d/99-adsb-build
apt-get -o APT::Update::Error-Mode=any update
apt-get install --no-install-recommends -y ca-certificates curl python3 tzdata lighttpd iproute2
bash image/receiver/install.sh /tmp/adsb-input
rm -rf /tmp/adsb-input
# Only mark newly installed build dependencies for removal. Preserve base OS choices.
for pkg in git gcc make libc6-dev libusb-1.0-0-dev librtlsdr-dev libncurses-dev zlib1g-dev libzstd-dev pkg-config; do
    grep -Fxq "$pkg" /run/manual-before || apt-mark auto "$pkg"
done
apt-get autoremove --purge -y
apt-get clean
rm -f /etc/apt/apt.conf.d/99-adsb-build
rm -rf /var/lib/apt/lists/*
test -z "$(dpkg --audit)"
/usr/local/bin/readsb --version
getent group systemd-journal video >/dev/null
for user in adsb-platform adsb-platform-events adsb-platform-replay adsb-spotter adsb-reception adsb-setup; do
    useradd --system --user-group --no-create-home --home-dir "/var/lib/$user" --shell /usr/sbin/nologin "$user"
done
install -d -m 0755 /etc/adsb-platform /var/www/html /usr/local/sbin
install -m 0644 image/units/* source/system/services/*.service /etc/systemd/system/
install -m 0755 image/adsb-check /usr/local/sbin/adsb-check
cat > /usr/local/bin/adsb-feeders <<'SH'
#!/bin/sh
exec /usr/bin/python3 -I -B /opt/adsb-platform/source/linux/feeders.py "$@"
SH
chmod 0755 /usr/local/bin/adsb-feeders
install -m 0755 image/adsb-sharing /usr/local/sbin/adsb-sharing
install -m 0644 image/welcome.html /var/www/html/index.html
cat image/site.conf source/system/lighttpd.conf > /etc/lighttpd/conf-enabled/91-adsb-dashboard.conf
/usr/sbin/lighttpd -tt -f /etc/lighttpd/lighttpd.conf
systemctl enable adsb-contribute.service lighttpd.service readsb.service adsb-reception.service adsb-setup.service adsb-apply.path \
    adsb-platform.service adsb-platform-events.service adsb-platform-replay.service adsb-spotter.service
for unit in adsb-contribute.service lighttpd.service readsb.service adsb-reception.service adsb-setup.service adsb-apply.path adsb-spotter.service adsb-platform{,-events,-replay}.service; do
    systemctl is-enabled "$unit"
done
printf '%s\n' 'ADS-B Platform Pi 3 B+ Beta 4.3 test image. See First-boot.txt before starting.' >/boot/firmware/ADSB-PI3.TXT
python3 -B -m unittest discover -s image/setup
python3 -B -m unittest discover -s image/tests
