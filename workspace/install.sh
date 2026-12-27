#!/bin/bash
# Finish a first install or a controlled upgrade, after draining active jobs.
set -euo pipefail
export LC_ALL=C
test "$(id -u)" -eq 0
src=$(cd "$(dirname "$0")";pwd -P)
wd=/var/lib/strata-workbench-build
root=/opt/strata-workspace
exec 7>"$wd/image.lock";flock -n 7
getent group kvm >/dev/null
test -c /dev/kvm
for bin in /usr/bin/{bwrap,qemu-system-x86_64,python3};do test -x "$bin";done
getent group strata-chat-history >/dev/null || groupadd --system strata-chat-history
getent passwd strata-workspace >/dev/null || useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin strata-workspace
test "$(id -u strata-workspace)" -ne 0
install -d -m0755 "$root/runtime"
for f in SHA256SUMS linux init.gz root.ext4; do
 cp --sparse=always "$wd/image/$f" "$root/runtime/$f.new"
 chmod 0644 "$root/runtime/$f.new"
done
(cd "$root/runtime"; sed 's/$/.new/' SHA256SUMS.new |sha256sum -c -)
# Atomically replace each image file while no new supervisor can start.
install -m0644 "$src"/strata-workspace.socket "$src"/strata-workspace.service /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/strata-workspace.{service,socket}
systemctl daemon-reload
systemctl stop strata-workspace.socket strata-workspace.service
for f in linux init.gz root.ext4 SHA256SUMS; do
 mv "$root/runtime/$f.new" "$root/runtime/$f"
done
install -m0644 "$src/runner.py" "$root"/runner.py
systemctl enable --now strata-workspace.socket
cd "$root"
/usr/bin/python3 -B - <<'PY'
import asyncio, runner, time
async def smoke():
    job = {"code": "import os,strata;assert os.geteuid()==1000;print('ok')","files":[],"sources":[]}
    r,w=await asyncio.open_unix_connection('/run/strata-workspace.sock')
    try:
        await runner.send(w,job)
        out=await runner.receive(r)
        assert out['kind']=='result' and out['ok'] and out['log'].strip()=='ok'
        print('Workspace ready, guest boot in',out.get('boot_ms'),'ms')
    finally:
        w.close()
        await w.wait_closed()
asyncio.run(smoke())
PY
