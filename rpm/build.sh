#!/usr/bin/env bash
# Builds the quevibe-desktop RPM with the Python (aiortc/av) stack vendored
# inside the package, so every runtime dependency comes from official Fedora
# repos and `sudo dnf install ./quevibe-desktop-*.rpm` resolves on its own.
#
# Usage:  ./rpm/build.sh          (version from the VERSION file)
#         QUEVIBE_VERSION=1.2.3 ./rpm/build.sh   (override, e.g. in CI)
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${QUEVIBE_VERSION:-$(cat VERSION)}"
BUILD=.rpm-build
VENDOR="$BUILD/vendor"
STAGE="$BUILD/stage/quevibe-desktop-$VERSION"

mkdir -p "$BUILD"
rm -rf "$VENDOR" "$BUILD/stage"
mkdir -p "$VENDOR" "$STAGE"

# 1) vendor aiortc (pulls av, aioice, cryptography, pylibsrtp, …)
#    wheels only — no compilers or -devel packages needed
python3 -m pip install --only-binary=:all: --target "$VENDOR" aiortc

# 2) stage the app + vendored deps
cp -a desktop/quevibe desktop/quevibe-desktop.desktop "$STAGE/"
cp -a "$VENDOR" "$STAGE/vendor"

# 3) tarball + spec
mkdir -p ~/rpmbuild/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
tar -czf ~/rpmbuild/SOURCES/quevibe-desktop-$VERSION.tar.gz \
    -C "$BUILD/stage" "quevibe-desktop-$VERSION"
cp rpm/quevibe-desktop.spec ~/rpmbuild/SPECS/

# 4) build (clean env: the desktop app sandbox pollutes LD_LIBRARY_PATH)
env -i HOME="$HOME" PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    rpmbuild -ba ~/rpmbuild/SPECS/quevibe-desktop.spec

echo
echo "RPM ready:"
ls -1 ~/rpmbuild/RPMS/*/quevibe-desktop-$VERSION-*.rpm
