#!/bin/bash
# Add the full workbench toolset to a guest root built by bootstrap.sh, never to the gateway.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
src=$(cd "$(dirname "$0")";pwd -P)
if [ "${STRATA_BUILD_UNSHARED:-}" != "yes" ]; then
 export STRATA_BUILD_UNSHARED=yes
 exec unshare --mount --pid --fork --propagation private /bin/bash "$0"
fi
cd /var/lib/strata-workbench-build
exec 8>.build.lock;flock -n 8
test -f rootfs/etc/debian_version && test -x rootfs/opt/py/bin/python
mount -t proc -o nosuid,nodev,noexec proc rootfs/proc
mount -t devpts -o newinstance,nosuid,noexec,ptmxmode=0666 devpts rootfs/dev/pts
cp --remove-destination /etc/resolv.conf rootfs/etc/resolv.conf
trap ': > rootfs/etc/resolv.conf' EXIT
chroot rootfs apt-get -o Acquire::Retries=2 update >guest-extras-update.log 2>&1 || { tail -12 guest-extras-update.log;exit 1; }
wanted=(
    # Text, documents, PDF, OCR, fonts
    pandoc ghostscript qpdf mupdf-tools tesseract-ocr tesseract-ocr-ita tesseract-ocr-eng tesseract-ocr-osd ocrmypdf
    fonts-dejavu-extra fonts-noto-core fonts-noto-mono fonts-noto-cjk fonts-lmodern fonts-freefont-ttf
    texlive-latex-base texlive-latex-recommended texlive-latex-extra texlive-lang-italian texlive-fonts-recommended
    texlive-xetex latexmk texlive-pictures texlive-science
    python3-pdfminer python3-pdfplumber python3-pymupdf python3-pikepdf python3-weasyprint python3-pytesseract
    python3-odf python3-xlrd python3-xlwt python3-pypandoc python3-docutils python3-jupyter-core python3-nbformat
    # Vector, image, audio and video processing
    inkscape graphviz librsvg2-bin webp libheif-examples libimage-exiftool-perl sox libsox-fmt-all mediainfo
    imagemagick librsvg2-common gifsicle poppler-utils potrace qrencode zbar-tools python3-pil.imagetk python3-mss
    python3-qrcode python3-opencv python3-av python3-pydub python3-soundfile python3-librosa python3-imageio
    # Data analysis, plotting, computation and geospatial tools
    python3-sympy python3-networkx python3-statsmodels python3-sqlalchemy python3-polars python3-pyarrow
    python3-plotly python3-altair python3-bokeh python3-mpmath python3-unidecode python3-regex python3-lxml
    python3-shapely python3-pyproj python3-geopandas python3-rapidfuzz python3-openpyxl python3-pandas
    python3-defusedxml python3-html5lib python3-dateutil python3-pil python3-zstandard python3-markdown-it
    python3-sklearn python3-requests python3-pydantic python3-psutil python3-pytest
    # Development, language runtimes, archives and manipulation
    bash git coreutils locales findutils gawk grep sed ripgrep fd-find tree bc diffutils patch shellcheck
    build-essential pkg-config cmake ninja-build python3-dev nodejs npm node-typescript ts-node
    default-jdk-headless golang-go rustc cargo ruby-full php-cli lua5.4 perl r-base-core
    jq yq sqlite3 xmlstarlet libxml2-utils miller csvkit 7zip unzip zip xz-utils zstd bzip2 gzip tar
    openssl libsqlite3-dev libxml2-dev libpng-dev libjpeg-dev dos2unix moreutils file
    chromium
)
chroot rootfs apt-cache pkgnames >guest-packages.list
available=()
missing=()
for pkg in "${wanted[@]}";do if grep -Fqx "$pkg" guest-packages.list;then available+=("$pkg");else missing+=("$pkg");fi;done
printf 'Not in APT index: %s\n' "${missing[*]}"
printf '%s\n' "${available[@]}" > install-extras.list
chroot rootfs apt-get -s --no-install-recommends --no-remove install "${available[@]}" >extras-sim.log 2>&1 || { tail -18 extras-sim.log;exit 1; }
grep -E 'upgraded,|newly installed,' extras-sim.log |tail -1
chroot rootfs apt-get -o Acquire::Retries=2 -y --no-install-recommends --no-remove install "${available[@]}" >extras.log 2>&1 || { tail -18 extras.log;exit 1; }
chroot rootfs apt-get clean
install -m0644 "$src/guest-python.lock" rootfs/tmp/guest-python.lock
chroot rootfs /opt/py/bin/pip --no-cache-dir install --disable-pip-version-check -r /tmp/guest-python.lock >extras-pip.log 2>&1 || { tail -16 extras-pip.log; exit 1; }
unlink rootfs/tmp/guest-python.lock
chroot rootfs /opt/py/bin/python -IB -c 'import numpy,scipy,matplotlib,pandas,pptx,openpyxl,docx,pypdf,PIL,pdfplumber,pymupdf,cv2,polars,pyarrow,duckdb,playwright,networkx,sympy;print("Runtime OK")'
chroot rootfs dpkg-query -W -f='${Package} ${Version}\n' >guest-debian.lock
chroot rootfs /opt/py/bin/pip freeze --local >guest-python.lock
du -shx rootfs
