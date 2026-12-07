# The harnesses that wear the uniform (GLOSSARY.md), by their skills.sh names.
agents=(claude-code codex opencode pi antigravity)

add() {
    local source="$1"
    shift
    npx -y skills@latest add "$source" -g -y -a "${agents[@]}" -s "$@"
}
