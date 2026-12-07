#!/usr/bin/env bash
# Run brewup against stub tools in a temporary HOME. Nothing real is updated.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp "$root/private_dot_local/private_bin/private_executable_brewup" "$tmp/brewup"
chmod +x "$tmp/brewup"

# stub DIR NAME: log each call; fail when "NAME args" starts with $FAIL.
stub() {
  cat >"$1/$2" <<EOF
#!/bin/bash
echo "$2 \$*" >>"\$LOG"
case "$2 \$*" in "\${FAIL:-//}"*) exit 1 ;; esac
[ "$2" = sudo ] && exec "\$@"
exit 0
EOF
  chmod +x "$1/$2"
}

mkdir -p "$tmp/all" "$tmp/none" "$tmp/home/.local/bin" "$tmp/sys"
# Only what brewup needs from the system, so no real package manager is reachable.
for t in bash env sed rm cat; do ln -s "$(command -v "$t")" "$tmp/sys/$t"; done
# Report macOS whatever the host is, so the expected logs hold everywhere.
printf '#!/bin/sh\necho Darwin\n' >"$tmp/sys/uname"
chmod +x "$tmp/sys/uname"
for t in npx chezmoi brew mas apt-get sudo softwareupdate; do stub "$tmp/all" "$t"; done
stub "$tmp/home/.local/bin" mise
touch "$tmp/home/.Brewfile"

pass=0 fail=0
# check NAME PATH FAIL WANT_EXIT WANT_LOG
check() {
  local log="$tmp/log.$1" code=0
  : >"$log"
  env -i HOME="$tmp/home" PATH="$2:$tmp/sys" FAIL="$3" LOG="$log" \
    "$tmp/brewup" </dev/null >"$tmp/out.$1" 2>&1 || code=$?
  if [ "$code" = "$4" ] && [ "$(cat "$log")" = "$5" ]; then
    pass=$((pass + 1)); echo "ok   $1"
  else
    fail=$((fail + 1)); echo "FAIL $1 (exit $code)"; cat "$log" "$tmp/out.$1"
  fi
}

full="npx -y skills@latest update -g -y
chezmoi update
brew update
brew upgrade
brew bundle --global
brew cleanup
brew doctor
sudo -n true
sudo mas upgrade
mas upgrade
mise self-update --yes
mise upgrade
sudo apt-get update
apt-get update
sudo apt-get upgrade -y
apt-get upgrade -y
softwareupdate --list"

check order "$tmp/all" "" 0 "$full"
check middle-failure "$tmp/all" "brew upgrade" 1 "$full"
check failure-before-reexec "$tmp/all" "chezmoi update" 1 "$full"
check apt-update-failure "$tmp/all" "apt-get update" 1 "$full"
check softwareupdate-failure "$tmp/all" "softwareupdate" 1 "$full"
check only-mise "$tmp/none" "" 0 "mise self-update --yes
mise upgrade"

grep -q 'failed: \[chezmoi\]' "$tmp/out.failure-before-reexec" || { fail=$((fail + 1)); echo "FAIL summary lost the pre-exec failure"; }
[ "$(grep -c '==> dotfiles' "$tmp/out.order")" = 1 ] || { fail=$((fail + 1)); echo "FAIL re-exec ran dotfiles twice"; }

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]
