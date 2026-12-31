#!/usr/bin/env python3
"""Apply the uniform source and run hook 06 against a temporary HOME.

Uses the real pinned rulesync through the machine's mise, installing it first if
needed (network). Never touches the real HOME's agent config.
"""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / '.chezmoiscripts/run_onchange_after_06-uniform.sh.tmpl'
SUBAGENT = ROOT / 'dot_config/uniform/dot_rulesync/exact_subagents/tldraw-offline.md.tmpl'
PENCIL = '/Applications/Pen.app/Contents/Resources/app.asar.unpacked/out/mcp-server-darwin-arm64'


def run(*args, **kwargs):
    result = subprocess.run(args, text=True, capture_output=True, **kwargs)
    if result.returncode:
        raise SystemExit(f'{args}: exit {result.returncode}\n{result.stdout}{result.stderr}')
    return result.stdout


def main():
    real_home = Path.home()
    mise = real_home / '.local/bin/mise'
    # Install under the real HOME first: pnpm links the install to a store in HOME.
    tool = re.search(r'exec (npm:rulesync@\S+)', HOOK.read_text()).group(1)
    run(str(mise), 'install', tool)
    with tempfile.TemporaryDirectory(prefix='dotfiles-uniform-') as tmp:
        base = Path(tmp).resolve()
        home = base / 'home'
        (home / '.local/bin').mkdir(parents=True)
        (home / '.local/bin/mise').symlink_to(mise)
        # The template looks for deja in HOME; stand one in so its gate is exercised.
        (home / '.local/bin/deja').symlink_to('/usr/bin/true')
        # Keep mise's installs and settings in the real HOME; only agent config is fake.
        env = {**os.environ, 'HOME': str(home),
               'MISE_DATA_DIR': str(real_home / '.local/share/mise'),
               'MISE_CACHE_DIR': str(real_home / '.cache/mise'),
               'MISE_CONFIG_DIR': str(real_home / '.config/mise'),
               'MISE_STATE_DIR': str(real_home / '.local/state/mise')}
        config = base / 'chezmoi.toml'
        config.write_text('[data]\ndevMachine = true\nwork = false\ntldrawOffline = true\n')
        chezmoi = ['chezmoi', '--source', str(ROOT), '--config', str(config)]

        disabled = run(*chezmoi, '--override-data', '{"devMachine":false}',
                       'execute-template', input=HOOK.read_text(), env=env)
        assert not disabled.strip()

        # Existing config: unrelated settings must survive; unlisted servers must go.
        (home / '.codex').mkdir()
        (home / '.codex/config.toml').write_text(
            'model = "keep"\n\n[mcp_servers.stale]\ncommand = "stale"\n\n[desktop]\nkeep = 1\n')
        (home / '.claude.json').write_text(json.dumps(
            {'numStartups': 7, 'mcpServers': {'stale': {'command': 'stale'}}}))
        (home / '.config/opencode').mkdir(parents=True)
        (home / '.config/opencode/opencode.json').write_text(json.dumps(
            {'$schema': 'https://opencode.ai/config.json', 'mcp': {'stale': {'type': 'local', 'command': ['stale']}}}))
        (home / '.claude/rules').mkdir(parents=True)
        (home / '.codex/AGENTS.md').write_text('old Codex instructions\n')

        # A rule retired from the source must not linger and keep being generated.
        (home / '.config/uniform/.rulesync/rules').mkdir(parents=True)
        (home / '.config/uniform/.rulesync/rules/retired.md').write_text(
            '---\nroot: true\ntargets: ["*"]\n---\nRETIRED RULE\n')
        run(*chezmoi, '--destination', str(home), 'apply', '--force', '--exclude', 'scripts',
            str(home / '.config/uniform'), env=env)
        hook = base / 'hook.sh'
        hook.write_text(run(*chezmoi, 'execute-template', input=HOOK.read_text(), env=env))
        run('bash', '-n', str(hook))
        run('bash', str(hook), env=env)

        # Instructions: one source in every harness; the sandbox line only in Codex.
        outputs = {'claude': '.claude/CLAUDE.md', 'codex': '.codex/AGENTS.md',
                   'opencode': '.config/opencode/AGENTS.md', 'pi': '.pi/agent/AGENTS.md',
                   'antigravity': '.gemini/GEMINI.md'}
        for name, path in outputs.items():
            text = (home / path).read_text()
            for phrase in ['Use YAGNI principles.', 'read `~/.agents/skills/unslop/SKILL.md`',
                           'through the `secrets` skill', 'Daybreak Blue', 'npx ctx7@latest library',
                           'one at a time under `nice`', 'no other running agent or thread']:
                assert phrase in text, (name, phrase)
            assert ('outside the sandbox' in text) == (name == 'codex'), name
            assert 'old Codex instructions' not in text and 'RETIRED RULE' not in text

        # Subagents: one source, each harness's own format and model.
        subagent = SUBAGENT.read_text()
        off = run(*chezmoi, '--override-data', '{"tldrawOffline":false}',
                  'execute-template', input=subagent, env=env)
        assert not off.strip()
        claude_agent = (home / '.claude/agents/tldraw-offline.md').read_text()
        assert 'model: sonnet' in claude_agent and 'tldraw canvas operator' in claude_agent
        codex_agent = tomllib.loads((home / '.codex/agents/tldraw-offline.toml').read_text())
        assert codex_agent['model'] == 'gpt-5.4-mini'
        assert 'tldraw canvas operator' in codex_agent['developer_instructions']
        assert str(home) in codex_agent['developer_instructions']

        # Turning tldrawOffline off afterwards removes every generated copy.
        agents = ['.claude/agents/tldraw-offline.md', '.codex/agents/tldraw-offline.toml',
                  '.config/opencode/agents/tldraw-offline.md', '.gemini/config/agents/tldraw-offline.md']
        assert all((home / a).exists() for a in agents)
        run(*chezmoi, '--override-data', '{"tldrawOffline":false}', '--destination', str(home),
            'apply', '--force', '--exclude', 'scripts', str(home / '.config/uniform'),
            *[str(home / a) for a in agents], env=env)
        run('bash', str(hook), env=env)
        assert not any((home / a).exists() for a in agents), [a for a in agents if (home / a).exists()]
        run(*chezmoi, '--destination', str(home), 'apply', '--force', '--exclude', 'scripts',
            str(home / '.config/uniform'), env=env)
        run('bash', str(hook), env=env)

        # MCP: shared servers follow what this machine has; pencil varies by harness.
        has_1password = shutil.which('1password-mcp') is not None
        has_pencil = Path(PENCIL).exists()
        shared = {'deja', 'posthog'}
        claude = json.loads((home / '.claude.json').read_text())
        codex = tomllib.loads((home / '.codex/config.toml').read_text())
        opencode = json.loads((home / '.config/opencode/opencode.json').read_text())
        pi = json.loads((home / '.pi/agent/mcp.json').read_text())
        antigravity = json.loads((home / '.gemini/config/mcp_config.json').read_text())
        servers = {
            'claude': set(claude['mcpServers']),
            'codex': set(codex['mcp_servers']),
            'opencode': set(opencode['mcp']['servers']) | (set(opencode['mcp']) - {'servers'}),
            'pi': set(pi['mcpServers']),
            'antigravity': set(antigravity['mcpServers']),
        }
        for name, found in servers.items():
            expected = set(shared)
            if has_1password:
                expected.add('1password')
            if has_pencil and name in {'claude', 'codex', 'opencode'}:
                expected.add('pencil')
            assert found == expected, (name, found, expected)
        if has_pencil:
            assert claude['mcpServers']['pencil']['args'][-1] == 'claudeCodeCLI'
            assert codex['mcp_servers']['pencil']['args'][-1] == 'codexCLI'
            assert opencode['mcp']['servers']['pencil']['command'][-1] == 'openCodeCLI'
        assert claude['numStartups'] == 7
        assert codex['model'] == 'keep' and codex['desktop']['keep'] == 1
        assert opencode['$schema'] == 'https://opencode.ai/config.json'

        # A second run changes nothing.
        before = {p: (home / p).read_bytes() for p in [*outputs.values(), '.claude.json', '.codex/config.toml']}
        run('bash', str(hook), env=env)
        assert before == {p: (home / p).read_bytes() for p in before}
    print('uniform: ok')


if __name__ == '__main__':
    main()
