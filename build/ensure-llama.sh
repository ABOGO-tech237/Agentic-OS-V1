#!/usr/bin/env bash
# Fournit llama-server.
# Paquet Ubuntu llama.cpp-tools s'il est au moins le build 8681
# (resolute : 8681+dfsg-1, GGML_NATIVE=OFF, variantes CPU).
# Sinon, construit le tag amont b8681 en .deb, baseline x86-64-v2,
# dispatch AVX2 via GGML_CPU_ALL_VARIANTS.
set -euo pipefail

TAG=b8681
COMMIT=506200cf8b5c8419ce97d16dc8c50f4634e21ebe
DEB_PATH=${1:-llama-cpp-agentic_8681_amd64.deb}

as_root() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@"
  else
    sudo "$@"
  fi
}

version_ok() {
  local ver=$1 upstream num
  if [[ -z "$ver" || "$ver" == "(none)" ]]; then
    return 1
  fi
  upstream=${ver##*:}
  # Schéma 1.x (postérieur aux tags bNNNN) : plus récent que b8681.
  if [[ "$upstream" == [0-9]*.[0-9]* ]]; then
    return 0
  fi
  num=${upstream%%[^0-9]*}
  [[ "$num" =~ ^[0-9]+$ ]] && [[ "$num" -ge 8681 ]]
}

have_binary() {
  command -v llama-server >/dev/null 2>&1
}

if have_binary; then
  installed=$(dpkg-query -W -f='${Version}' llama.cpp-tools 2>/dev/null || true)
  agentic=$(dpkg-query -W -f='${Version}' llama-cpp-agentic 2>/dev/null || true)
  if version_ok "$installed" || version_ok "$agentic"; then
    echo "moteur=deja-installe llama.cpp-tools=${installed:-absent} llama-cpp-agentic=${agentic:-absent}"
    llama-server --version || true
    exit 0
  fi
fi

as_root apt-get update -qq
candidate=$(apt-cache policy llama.cpp-tools | awk '/Candidate:/ {print $2; exit}')
echo "candidat llama.cpp-tools=${candidate:-absent}"
if version_ok "$candidate"; then
  as_root apt-get install -y --no-install-recommends llama.cpp-tools
  echo "moteur=paquet-ubuntu version=$candidate"
  llama-server --version || true
  exit 0
fi

if [[ -f "$DEB_PATH" ]]; then
  as_root dpkg -i "$DEB_PATH" || as_root apt-get install -f -y
  if have_binary; then
    echo "moteur=deb-cache $DEB_PATH"
    llama-server --version || true
    exit 0
  fi
fi

echo "moteur=construction tag=$TAG commit=$COMMIT"
as_root apt-get install -y --no-install-recommends \
  build-essential cmake ninja-build git ca-certificates pkg-config

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
src="$work/llama.cpp"
git clone --depth 1 --branch "$TAG" https://github.com/ggml-org/llama.cpp.git "$src"
got=$(git -C "$src" rev-parse HEAD)
if [[ "$got" != "$COMMIT" ]]; then
  echo "commit llama.cpp inattendu : $got" >&2
  exit 1
fi

cmake -S "$src" -B "$work/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX=/usr \
  -DCMAKE_INSTALL_RPATH=/usr/lib/llama-cpp-agentic \
  -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON \
  -DBUILD_SHARED_LIBS=ON \
  -DGGML_NATIVE=OFF \
  -DGGML_CPU_ALL_VARIANTS=ON \
  -DGGML_BACKEND_DL=ON \
  -DGGML_BACKEND_DIR=/usr/lib/llama-cpp-agentic \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_EXAMPLES=OFF \
  -DLLAMA_CURL=OFF \
  -DLLAMA_OPENSSL=OFF \
  -DCMAKE_C_FLAGS=-march=x86-64-v2 \
  -DCMAKE_CXX_FLAGS=-march=x86-64-v2
cmake --build "$work/build" --target llama-server
cmake --install "$work/build" --prefix "$work/stage/usr"

bin=$(find "$work/stage" -type f -name llama-server | head -n 1)
if [[ -z "$bin" ]]; then
  echo "llama-server absent après l'installation cmake" >&2
  exit 1
fi

pkg=$(mktemp -d)
mkdir -p "$pkg/usr/bin" "$pkg/usr/lib/llama-cpp-agentic" \
  "$pkg/usr/share/doc/llama-cpp-agentic" "$pkg/DEBIAN"
install -m 0755 "$bin" "$pkg/usr/bin/llama-server"
while IFS= read -r lib; do
  install -m 0644 "$lib" "$pkg/usr/lib/llama-cpp-agentic/$(basename "$lib")"
done < <(find "$work/stage" -type f \( -name '*.so' -o -name '*.so.*' \))
cat >"$pkg/usr/share/doc/llama-cpp-agentic/BUILD" <<EOF
tag=$TAG
commit=$COMMIT
GGML_NATIVE=OFF
GGML_CPU_ALL_VARIANTS=ON
GGML_BACKEND_DL=ON
march=x86-64-v2
EOF
cat >"$pkg/usr/share/doc/llama-cpp-agentic/copyright" <<'EOF'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: llama.cpp
Source: https://github.com/ggml-org/llama.cpp

Files: *
Copyright: llama.cpp contributors
License: MIT
 The upstream llama.cpp sources are under the MIT license.
 This Debian wrapper is built by Agentic OS for machines that do not
 ship llama.cpp-tools >= 8681. The emperor-ia client remains GPL-3.
EOF
cat >"$pkg/DEBIAN/control" <<EOF
Package: llama-cpp-agentic
Version: 8681
Section: science
Priority: optional
Architecture: amd64
Maintainer: Agentic OS <agentic-os@localhost>
Depends: libgomp1, libstdc++6, libc6 (>= 2.35)
Description: llama-server du tag b8681
 Binaire CPU générique (x86-64-v2, variantes AVX2) utilisé quand le
 paquet Ubuntu 26.04 est absent ou plus ancien.
EOF
(
  cd "$pkg"
  find . -type f ! -path './DEBIAN/*' -print0 \
    | LC_ALL=C sort -z \
    | xargs -0 md5sum \
    | sed 's|  \./|  |' \
    > DEBIAN/md5sums
)
chmod 644 "$pkg/DEBIAN/control" "$pkg/DEBIAN/md5sums"
mkdir -p "$(dirname "$DEB_PATH")"
dpkg-deb --root-owner-group --build "$pkg" "$DEB_PATH"
echo "ldd :"
ldd "$pkg/usr/bin/llama-server" || true
if ldd "$pkg/usr/bin/llama-server" | grep -q 'not found'; then
  echo "bibliothèque manquante dans le paquet llama-cpp-agentic" >&2
  ldd "$pkg/usr/bin/llama-server" >&2
  exit 1
fi
as_root dpkg -i "$DEB_PATH" || as_root apt-get install -f -y
echo "moteur=deb-construit $DEB_PATH"
llama-server --version || true
rm -rf "$pkg"
