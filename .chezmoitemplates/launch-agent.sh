domain="gui/$(id -u)"

# launchd keeps the old definition until the job is reloaded, and refuses to load
# it again until the old one has stopped.
unload_agent() {
  launchctl bootout "$domain/$1" 2>/dev/null || true
  for _ in $(seq 60); do
    launchctl print "$domain/$1" >/dev/null 2>&1 || return 0
    sleep 0.5
  done
  echo "$1 is still stopping after 30 seconds" >&2
  return 1
}

load_agent() {
  unload_agent "$1"
  launchctl bootstrap "$domain" "$HOME/Library/LaunchAgents/$1.plist"
}

remove_agent() {
  unload_agent "$1"
  rm -f "$HOME/Library/LaunchAgents/$1.plist"
}
