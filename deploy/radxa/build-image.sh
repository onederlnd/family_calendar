#!/usr/bin/env bash
# Builds the Family Calendar image for the Radxa ZERO 3W with Armbian's build framework.
#   deploy/radxa/build-image.sh            # the newest release tag (vX.Y.Z)
#   deploy/radxa/build-image.sh v0.9.0     # a chosen release
# Needs Docker (your user in the docker group), about 25 GB free and the internet. The first
# build takes about an hour; later ones reuse Armbian's cache. See deploy/radxa/README.md.
set -euo pipefail

# Armbian build framework, pinned. v26.5.1 failed: its kernel patches no longer fit the newest
# 6.18 kernel it downloads (vsi-iommu), so this is a newer one from Armbian's weekly releases.
ARMBIAN_TAG="${FC_ARMBIAN_TAG:-v26.11.0-trunk.176}"
# The kernel: "vendor" is Rockchip's own (in Armbian's fork, the one Radxa ships). "current"
# (mainline 6.18) is newer, but Armbian's patches for it broke against new 6.18 releases twice.
KERNEL="${FC_KERNEL:-vendor}"
WORK="${FC_IMAGE_WORK:-$HOME/fc-image-build}"   # outside the repo: big, and not ours
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

TAG="${1:-$(git -C "$REPO" tag --list 'v*' --sort=-v:refname | head -1)}"
if [[ ! "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "Give a release tag like v0.9.0 (got '$TAG')." >&2
  exit 1
fi
if ! git ls-remote --exit-code --tags https://github.com/onederlnd/family_calendar.git "refs/tags/$TAG" >/dev/null; then
  echo "$TAG isn't on GitHub yet; the image installs the app from there. Push the tag first." >&2
  exit 1
fi
docker info >/dev/null 2>&1 || { echo "Docker isn't running, or you can't use it (docker group)." >&2; exit 1; }

mkdir -p "$WORK"
if [[ ! -d "$WORK/armbian/.git" ]]; then
  git clone --depth 1 --branch "$ARMBIAN_TAG" https://github.com/armbian/build "$WORK/armbian"
elif [[ "$(git -C "$WORK/armbian" describe --tags 2>/dev/null)" != "$ARMBIAN_TAG" ]]; then
  git -C "$WORK/armbian" fetch --depth 1 origin tag "$ARMBIAN_TAG"
  git -C "$WORK/armbian" checkout -q "$ARMBIAN_TAG"
fi

rm -rf "$WORK/armbian/userpatches"
cp -a "$HERE/userpatches" "$WORK/armbian/userpatches"
chmod +x "$WORK/armbian/userpatches/customize-image.sh"
echo "$TAG" > "$WORK/armbian/userpatches/overlay/fc-release"

cd "$WORK/armbian"
# Armbian runs arm64 programs inside the new image through qemu. Some Docker setups (the snap)
# can't register qemu from inside the build, so register it on the computer first, from a
# privileged container ("F": the kernel keeps qemu loaded, so it works in any container). It
# lasts until the computer restarts.
if [[ ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]]; then
  IMAGE="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -m1 -E 'armbian.local.only/armbian-build|docker-armbian-build' || true)"
  if [[ -z "$IMAGE" ]]; then
    ./compile.sh docker-shell -c true >/dev/null 2>&1 || true   # fetches Armbian's build image
    IMAGE="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -m1 -E 'armbian.local.only/armbian-build|docker-armbian-build')"
  fi
  echo "==> Registering qemu for arm64 (until the computer restarts)"
  docker run --rm --privileged "$IMAGE" bash -c 'mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc
    for a in aarch64 arm; do
      [ -e /proc/sys/fs/binfmt_misc/qemu-$a ] || cat /usr/lib/binfmt.d/qemu-$a.conf > /proc/sys/fs/binfmt_misc/register
    done'
fi
./compile.sh build \
  BOARD=radxa-zero3 BRANCH="$KERNEL" RELEASE=trixie \
  BUILD_MINIMAL=yes BUILD_DESKTOP=no KERNEL_CONFIGURE=no \
  COMPRESS_OUTPUTIMAGE=sha,xz

# Armbian names it after the board and kernel; keep a copy named after the release too
IMG="$(ls -t output/images/*.img.xz | head -1)"
OUT="$WORK/family-calendar-$TAG-radxa-zero3w.img.xz"
cp "$IMG" "$OUT"
(cd "$WORK" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256")
echo
echo "Done: $OUT"
