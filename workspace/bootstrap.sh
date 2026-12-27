#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l LC_ALL=C
build=/var/lib/strata-workbench-build
install -d -m0700 "$build"
cd "$build"
test "$(id -u)" -eq 0
test "$(dpkg --print-architecture)" = amd64
grep -qx 'VERSION_CODENAME=trixie' /etc/os-release
exec 9>.build.lock
flock -n 9
printf 'deb https://deb.debian.org/debian trixie main\ndeb https://deb.debian.org/debian-security trixie-security main\n' > sources.list
mkdir -p apt-lists/partial downloads
apt_opts=(-o Dir::Etc::sourcelist="$build/sources.list" -o Dir::Etc::sourceparts=- -o Dir::State::lists="$build/apt-lists/" -o APT::Get::List-Cleanup=0 -o Acquire::Languages=none -o Acquire::Retries=2)
apt-get "${apt_opts[@]}" update >apt-update.log 2>&1 || { tail -15 apt-update.log;exit 1; }
apt-get "${apt_opts[@]}" -s --no-install-recommends --no-remove install qemu-system-x86 debootstrap bubblewrap cpio zstd >host-check.log
grep '0 upgraded, .* newly installed, 0 to remove' host-check.log || { head -34 host-check.log; exit 1; }
apt-get "${apt_opts[@]}" --no-install-recommends --no-remove -y install qemu-system-x86 debootstrap bubblewrap cpio zstd >host-install.log 2>&1 || { tail -24 host-install.log; exit 1; }
qemu-system-x86_64 --version |head -1
cd downloads
if ! test -f ../bsy/usr/bin/busybox; then
  apt-get "${apt_opts[@]}" download busybox-static
  dpkg-deb -x busybox-static_*.deb ../bsy
fi
cd "$build"
if ! test -e rootfs/etc/debian_version; then
  debootstrap --variant=minbase --include=ca-certificates,python3,python3-venv,python3-pip,locales --arch=amd64 trixie "$build/rootfs" https://deb.debian.org/debian >base.log 2>&1 || { tail -16 base.log;exit 1; }
fi
printf '#!/bin/sh\nexit 101\n' >rootfs/usr/sbin/policy-rc.d
chmod +x rootfs/usr/sbin/policy-rc.d
cp --remove-destination /etc/resolv.conf rootfs/etc/resolv.conf
trap ': > rootfs/etc/resolv.conf' EXIT
cp sources.list rootfs/etc/apt/sources.list
chroot rootfs apt-get -o Acquire::Retries=2 update >guest-update.log 2>&1 || { tail -16 guest-update.log; exit 1; }
packages=(python3-pandas python3-numpy python3-scipy python3-matplotlib python3-openpyxl python3-xlsxwriter python3-docx python3-reportlab python3-pypdf python3-pil python3-fpdf python3-lxml python3-bs4 python3-requests python3-yaml python3-tabulate python3-cairosvg python3-jinja2 python3-seaborn python3-skimage python3-sklearn python3-markdown python3-dateutil fonts-dejavu-core fonts-liberation2 fonts-crosextra-carlito poppler-utils zip unzip jq sqlite3 file ffmpeg imagemagick nodejs libreoffice-calc-nogui libreoffice-writer-nogui libreoffice-impress-nogui)
chroot rootfs apt-get --no-install-recommends --no-remove install -y "${packages[@]}" >tools.log 2>&1 || { tail -20 tools.log;exit 1; }
chroot rootfs python3 -m venv --system-site-packages /opt/py
chroot rootfs /opt/py/bin/pip --no-cache-dir install --disable-pip-version-check 'python-pptx==1.0.2' >pptx.log 2>&1 || { tail -20 pptx.log; exit 1; }
chroot rootfs apt-get clean
chroot rootfs /opt/py/bin/python -c 'import numpy,scipy,matplotlib,pandas,pptx,openpyxl,docx,pypdf,reportlab,PIL;print("Guest ready")'
du -sh rootfs
