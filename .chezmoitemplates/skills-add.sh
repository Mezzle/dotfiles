# Harnesses that receive global skills.sh installs.
agents=(claude-code codex opencode cursor droid gemini-cli pi)

add() {
    local source="$1"
    shift
    npx -y skills@latest add "$source" -g -y -a "${agents[@]}" -s "$@"
}
