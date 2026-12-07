#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

version=8.30.1
gitleaks_bin=$(command -v gitleaks || true)
if [[ -z $gitleaks_bin ]]; then
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) asset=linux_x64 sum=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;;
    Linux-aarch64) asset=linux_arm64 sum=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080 ;;
    *) printf 'gitleaks: install gitleaks %s on PATH for this platform\n' "$version" >&2; exit 1 ;;
  esac
  dir=.tools/gitleaks-$version
  gitleaks_bin=$dir/gitleaks
  if [[ ! -x $gitleaks_bin ]]; then
    mkdir -p "$dir"
    tarball=$dir/gitleaks.tar.gz
    curl -fsSL -o "$tarball" "https://github.com/gitleaks/gitleaks/releases/download/v$version/gitleaks_${version}_$asset.tar.gz"
    printf '%s  %s\n' "$sum" "$tarball" | sha256sum -c --quiet -
    tar -xzf "$tarball" -C "$dir" gitleaks
    rm "$tarball"
  fi
fi

tree=$(mktemp -d)
trap 'rm -rf "$tree"' EXIT
git ls-files -z | xargs -0 -r cp --parents -t "$tree"
"$gitleaks_bin" dir --redact --no-banner --exit-code 1 "$tree"
"$gitleaks_bin" git --redact --no-banner --exit-code 1 --log-opts=--all .
