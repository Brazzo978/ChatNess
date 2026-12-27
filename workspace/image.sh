#!/bin/bash
# Build the immutable guest filesystem. No user jobs run during assembly.
set -euo pipefail
export LC_ALL=C
src=$(cd "$(dirname "$0")";pwd -P)
wd=/var/lib/strata-workbench-build
root="$wd/rootfs"
guest="$wd/image"
test "$(id -u)" -eq 0
test -x "$root"/opt/py/bin/python
exec 8>"$wd/.build.lock"; flock -n 8
for suffix in proc dev/pts sys; do
 if mountpoint -q "$root/$suffix"; then echo "Unmount guest $suffix before building." >&2; exit 1;fi
done
install -d -m0700 "$guest"
exec 9>"$wd/image.lock"; flock -n 9
init=$(mktemp -d "$wd/init.XXXXXX")
trap 'case "$init" in "$wd"/init.??????) rm -rf -- "$init";; esac' EXIT
mkdir -p "$init"/{proc,dev,sys,bin,boot,newroot}
install -m0755 "$wd/bsy/usr/bin/busybox" "$init/bin/busybox"
install -m0755 "$src/firstboot" "$init/init"
k=$(uname -r)
i=0
for mod in $(for m in virtio_blk virtio_rng ext4; do modprobe --show-depends "$m"; done |awk '$1=="insmod"&&!seen[$2]++ {print $2}'); do
 i=$((i+1))
 out=$(printf '%s/boot/%02d.ko' "$init" "$i")
 case "$mod" in *.xz) xzcat "$mod" >"$out";; *.zst) zstdcat "$mod" >"$out";; *) cp "$mod" "$out";; esac
done
install -m0644 "/boot/vmlinuz-$k" "$guest/linux"
(cd "$init"; find . -print0 | cpio --quiet --null -o -H newc | gzip -1 >"$guest/init.gz")
install -d -m0755 "$root/opt/strata"
install -m0755 "$src/boot" "$root/opt/strata/boot"
install -m0644 "$src/worker.py" "$src/render.py" "$src/video.py" "$root/opt/strata/"
site=$(chroot "$root" /opt/py/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
[[ "$site" == /opt/py/* ]]
install -m0644 "$src/strata.py" "$root$site/strata.py"
chroot "$root" getent passwd worker >/dev/null || chroot "$root" useradd --uid 1000 --home-dir /tmp/home --no-create-home --shell /bin/bash worker
printf 'strata-workspace\n' >"$root/etc/hostname"
printf '127.0.0.1 localhost strata-workspace\n' >"$root/etc/hosts"
for f in resolv.conf machine-id;do test ! -L "$root/etc/$f" || unlink "$root/etc/$f";: >"$root/etc/$f";done
chroot "$root" /opt/py/bin/python -IB -c 'import playwright,numpy,scipy,matplotlib,pandas,pptx,openpyxl,docx,pypdf,reportlab,PIL;print("Runtime modules ready")'
size=$(( $(du -sm "$root"|cut -f1) + 1200 ))
test ! -f "$guest/new.ext4" || unlink "$guest/new.ext4"
truncate -s "$size"M "$guest/new.ext4"
mkfs.ext4 -q -F -L strata -m 0 -O ^has_journal -d "$root" "$guest/new.ext4"
e2fsck -fn "$guest/new.ext4" | tail -1
mv "$guest/new.ext4" "$guest/root.ext4"
(cd "$guest";sha256sum linux init.gz root.ext4 >SHA256SUMS; cat SHA256SUMS;du -h *)
