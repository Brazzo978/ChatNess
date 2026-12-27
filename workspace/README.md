# Disposable workspaces

Each job boots a fresh Debian 13 guest. The supervisor starts at most two guests, each with two vCPUs and 1,536 MiB of RAM. Every boot uses the same read-only ext4 base and fresh tmpfs mounts. The service does not resume a previous user's VM. Inputs and outputs are copied over a length-prefixed virtio channel.

## Build and install

Use a dedicated Debian 13 x86-64 machine with KVM, systemd, matching kernel modules and a readable `/boot/vmlinuz-$(uname -r)`. Allow at least 40 GiB free across `/var/lib` and `/opt` while building. Review the scripts before running them as root. The build downloads signed Debian packages and Python packages, and installs the host dependencies listed in `bootstrap.sh`. Its APT simulation aborts on unexpected host upgrades or removals. The build root is `/var/lib/strata-workbench-build`. Do not mount user data there.

```sh
sudo bash workspace/bootstrap.sh
sudo bash workspace/extras.sh
sudo bash workspace/image.sh
# Drain work on an existing installation before switching its runtime.
sudo bash workspace/install.sh
```

`guest-debian.lock` records the packages observed on the reference build. The Debian repositories move over time. `guest-python.lock` pins the extra Python packages. Neither lock contains the base operating system image. Inspect changes between builds and keep a copy of the previous image and supervisor as a rollback set. The installer verifies the image manifest, installs the socket and service, and submits a short boot test. It replaces the dedicated service on upgrade. Rebuild the guest after security updates to the host kernel, libraries or browser.

Grant the gateway service supplemental group `strata-chat-history`. Also authorize its actual service username in a drop-in for `strata-workspace.service`. Replace the sample names with your own.

```ini
[Service]
Environment="WORKSPACE_PEERS=chat-lan chat-public"
```

Reload systemd and restart the drained supervisor after editing peers. The socket is `/run/strata-workspace.sock`. Confirm its permissions with `stat`, then test one file job as a regular chat user. Root is allowed for the install smoke test. An empty `STUDIO_WORKSPACE_SOCKET` on the gateway disables the feature. Run a smoke test with both approved and unapproved accounts after changes. Never attach a Docker socket, host working directory, credential store or LAN interface to the guest.

## Execution

* `runner.py` checks Unix peer credentials, owns the two slots, starts QEMU under bubblewrap and tears down the guest on termination. A phone closing a tab does not cancel the gateway job. Explicit Stop does.
* `firstboot` and `boot` initialize the read-only root and disposable filesystems. `worker.py` runs the model's program as UID 1000 in `/mnt/data`, enforces resource limits, then validates regular files. The execution timeout is 85 seconds per attempt. Attempts can be retried after failure.
* Python is the entry point. Jobs can invoke Bash, Node, compilers and other installed programs with subprocesses. Tools include LibreOffice, Pandoc, TeX, Poppler, Tesseract, OpenCV, FFmpeg, Chromium, Playwright, matplotlib, pandas, Polars, Arrow, DuckDB and scientific Python. Inspect both lock files for the exact build.
* `import strata` exposes `inputs`, `sources`, `data`, `fetch(1)` and `download(1, "input.csv")`. The VM has no network interface. A broker permits bounded reads from the approved public sources for that turn. It enforces URL, DNS, size and redirect policies. Up to six URLs, four downloads, 6 MiB per object and 12 MiB total. Browser rendering uses a separate restricted path in `render.py`.
* Write final files directly in `/mnt/data`. Keep temporary files in `/tmp`. Return at most six new files, 12 MiB each, 20 MiB combined. Validation of the container format cannot establish that the generated content is correct. Open and inspect the actual output.
* Files kept by the chat service are scoped to one owner and conversation. Their workspace expires after 24 hours of inactivity. A fresh VM receives only the selected inputs. Keep the application database protected and define a separate retention policy for backups.

## Operational checks

Check `systemctl status strata-workspace.socket` and `journalctl -u strata-workspace.service`. Confirm that a second job cannot read the first job's unselected file. Submit two jobs together, stop a running job, and verify that another job can start. Test recovery from a broker timeout and an invalid document. Never run generated code or the guest worker directly on the gateway host.
