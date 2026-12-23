#!/bin/bash
# Rebuild both locked iOS clients into an isolated tree and compare bytes.
set -euo pipefail
umask 077
cd -P -- "$(dirname -- "$0")/.."
if (( $# )); then
  [[ $# -eq 2 && ( "$1" == --emit || "$1" == --compare ) ]] || exit 2
  mode="${1#--}"
  root="$(cd -P -- "$2" && pwd)"
  [[ "$root/" != "$PWD/"* ]] || exit 2
  cd -P -- "$root"
else
  exec python3 -B -m _tools.monitor_rsa --verify
fi
export CARGO_NET_OFFLINE=true RUSTUP_AUTO_INSTALL=0
if [[ "$mode" == emit ]]; then
  mkdir -- monitor-go/assets
  mkdir -- monitor-go/assets/bin
fi
work="$(mktemp -d)"
trap 'rm -f -- "$work/cc" "$work/ar" "$work/result"; rmdir -- "$work"' EXIT
cat > "$work/cc" <<'EOF'
#!/bin/bash
set -euo pipefail
args=()
for arg in "$@"; do
  case "$arg" in
    --target=*) continue ;;
    *) args+=("$arg") ;;
  esac
done
exec zig cc -target "$ZIG_TRIPLE" "${args[@]}"
EOF
printf '%s\n' '#!/bin/sh' 'exec zig ar "$@"' > "$work/ar"
chmod 700 "$work/cc" "$work/ar"
lib="$(rustc --print target-libdir)"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$root/monitor-go/build/native/target}"
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}"
export RUSTFLAGS="--remap-path-prefix=$CARGO_HOME/registry/src=deps --remap-path-prefix=${CARGO_TARGET_DIR%/*}=build --remap-path-prefix=$root=src -C linker=rust-lld"
cd monitor-go/native
for target in armv7-unknown-linux-musleabihf aarch64-unknown-linux-musl; do
  case "$target" in
    armv7-*) export ZIG_TRIPLE=arm-linux-musleabihf ;;
    aarch64-*) export ZIG_TRIPLE=aarch64-linux-musl ;;
  esac
  export "CC_${target//-/_}=$work/cc" "AR_${target//-/_}=$work/ar"
  cargo build --release --frozen --target "$target"
  "$lib/../bin/llvm-objcopy" --remove-section=.comment \
    "$CARGO_TARGET_DIR/$target/release/monitor-ios" "$work/result"
  if [[ "$mode" == emit ]]; then
    install -m 0755 "$work/result" "../assets/bin/ios-${target%%-*}"
    continue
  fi
  cmp "$work/result" "../assets/bin/ios-${target%%-*}"
  printf '%s verified\n' "$target"
done
