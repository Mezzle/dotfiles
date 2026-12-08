#!/usr/bin/env python3
"""Drive the `uniform` script against a temporary HOME and a copy of this source.

Hook 06 runs the real pinned rulesync through the machine's mise (network on first
install). skills.sh is a stub. Never touches the real HOME or this checkout.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'private_dot_local/private_bin/private_executable_uniform'
HOOK = ROOT / '.chezmoiscripts/run_onchange_after_06-uniform.sh.tmpl'
HARNESSES = ['Claude Code', 'Codex', 'OpenCode', 'pi', 'Antigravity']

# skills.sh stand-in: state.json holds every installed skill, its source and agents.
STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
home = pathlib.Path(os.environ['HOME'])
state_file = home / 'skills-state.json'
state = json.loads(state_file.read_text()) if state_file.exists() else {}
names = {'claude-code': 'Claude Code', 'codex': 'Codex', 'opencode': 'OpenCode',
         'pi': 'Pi', 'antigravity': 'Antigravity'}
args = sys.argv[1:]
assert args[:2] == ['-y', 'skills@latest'], args
command = args[2]
if command == 'ls':
    print(json.dumps([{'name': n, **s} for n, s in state.items()]))
    sys.exit()
if command == 'add':
    source = args[3]
    agents = [names[a] for a in args[args.index('-a') + 1:args.index('-s')]]
    selected = args[args.index('-s') + 1:]
    for name in (['file-pr'] if selected == ['*'] else selected):
        state[name] = {'source': source, 'agents': agents}
elif command == 'remove':
    for name in args[5:]:
        del state[name]
state_file.write_text(json.dumps(state))
lock = home / '.agents/.skill-lock.json'
lock.parent.mkdir(parents=True, exist_ok=True)
lock.write_text(json.dumps({'skills': {n: {'source': s['source']} for n, s in state.items() if s['source']}}))
'''


def run(*args, ok=True, **kwargs):
    result = subprocess.run(args, text=True, capture_output=True, **kwargs)
    if ok is not None and bool(result.returncode) == ok:
        raise SystemExit(f'{args}: exit {result.returncode}\n{result.stdout}{result.stderr}')
    return result.stdout + result.stderr


def main():
    real_home = Path.home()
    mise = real_home / '.local/bin/mise'
    run(str(mise), 'install', re.search(r'exec (npm:rulesync@\S+)', HOOK.read_text()).group(1))
    with tempfile.TemporaryDirectory(prefix='dotfiles-uniform-script-') as tmp:
        base = Path(tmp).resolve()
        home, source, bin_dir, mezzle = base / 'home', base / 'source', base / 'bin', base / 'mezzle'
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns('.git'))
        git_env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_AUTHOR_NAME': 't',
                   'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        run('git', 'init', '-q', str(source), env=git_env)
        run('git', '-C', str(source), 'add', '-A', env=git_env)
        run('git', '-C', str(source), 'commit', '-qm', 'source', env=git_env)
        (home / '.local/bin').mkdir(parents=True)
        (home / '.local/bin/mise').symlink_to(mise)
        (home / '.local/bin/deja').symlink_to('/usr/bin/true')
        (home / '.config/chezmoi').mkdir(parents=True)
        (home / '.config/chezmoi/chezmoi.toml').write_text(
            f'sourceDir = "{source}"\n[data]\ndevMachine = true\nwork = false\ntldrawOffline = true\n')
        bin_dir.mkdir()
        (bin_dir / 'npx').write_text(STUB)
        (bin_dir / 'npx').chmod(0o755)
        (mezzle / 'scripts').mkdir(parents=True)
        (mezzle / 'scripts/install_skills.py').write_text('')
        env = {**os.environ, 'HOME': str(home), 'MEZZLE_SKILLS_SOURCE': str(mezzle),
               'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
               'MISE_DATA_DIR': str(real_home / '.local/share/mise'),
               'MISE_CACHE_DIR': str(real_home / '.cache/mise'),
               'MISE_CONFIG_DIR': str(real_home / '.config/mise'),
               'MISE_STATE_DIR': str(real_home / '.local/state/mise')}

        def uniform(*args, ok=True):
            return run('python3', str(SCRIPT), *args, ok=ok, env=env)

        def data():
            return json.loads((source / '.chezmoidata/uniform.json').read_text())['uniform']

        # Never applied: status says so and fails.
        out = uniform('status', ok=False)
        assert 'never been applied' in out, out

        # MCP add and remove edit the source and show the diff.
        out = uniform('mcp', 'add', 'context7', '--', 'npx', '-y', '@upstash/context7-mcp')
        assert '+      "context7": {' in out and 'uniform apply' in out, out
        assert data()['mcp']['context7'] == {'command': 'npx', 'args': ['-y', '@upstash/context7-mcp']}
        uniform('mcp', 'add', 'web', '--url', 'https://example.com/mcp')
        assert data()['mcp']['web'] == {'type': 'http', 'url': 'https://example.com/mcp'}
        assert 'already' in uniform('mcp', 'add', 'web', '--url', 'https://x', ok=False)
        assert 'either' in uniform('mcp', 'add', 'nothing', ok=False)
        assert '-      "web": {' in uniform('mcp', 'remove', 'web')  # diff even back at HEAD
        assert 'web' not in data()['mcp']
        assert 'not in the uniform' in uniform('mcp', 'remove', 'web', ok=False)

        # Skill add and remove: names merge, '*' covers a whole source.
        uniform('skill', 'add', 'someone/skills', 'one', 'two')
        uniform('skill', 'add', 'someone/skills', 'two', 'three')
        entry = next(e for e in data()['skills'] if e['source'] == 'someone/skills')
        assert entry['skills'] == ['one', 'two', 'three'], entry
        assert 'already lists' in uniform('skill', 'add', 'someone/skills', 'one', ok=False)
        uniform('skill', 'remove', 'someone/skills', 'one')
        assert 'does not list' in uniform('skill', 'remove', 'someone/skills', 'one', ok=False)
        uniform('skill', 'remove', 'someone/skills')
        assert all(e['source'] != 'someone/skills' for e in data()['skills'])
        uniform('skill', 'add', 'someone/skills')
        assert data()['skills'][-1] == {'source': 'someone/skills', 'skills': ['*']}
        uniform('skill', 'remove', 'someone/skills')
        assert 'not in the manifest' in uniform('skill', 'remove', 'nobody/skills', ok=False)

        # Apply puts the uniform on this HOME, with context7 in every harness.
        uniform('apply', '--force')
        out = uniform('status')
        assert out.count('in uniform') == 5 and 'OUT' not in out, out
        assert 'domain-modeling' in out and 'file-pr' in out, out
        # A '*' source that isn't installed yet means every harness is missing skills.
        uniform('skill', 'add', 'someone/skills')
        assert uniform('status', ok=False).count('skills missing: every skill from someone/skills') == 5
        uniform('skill', 'remove', 'someone/skills')
        assert 'context7' in out and 'subagents: not carried' in out, out

        # Drift: a hand-added server, edited instructions, a plugin and stray skills.
        claude = json.loads((home / '.claude.json').read_text())
        claude['mcpServers']['by-hand'] = {'command': 'by-hand'}
        (home / '.claude.json').write_text(json.dumps(claude))
        with (home / '.codex/AGENTS.md').open('a') as f:
            f.write('edited by hand\n')
        settings = json.loads((home / '.claude/settings.json').read_text())
        settings['enabledPlugins']['1password@1password'] = True
        (home / '.claude/settings.json').write_text(json.dumps(settings))
        state = json.loads((home / 'skills-state.json').read_text())
        state['by-hand'] = {'source': 'someone/else', 'agents': ['Antigravity']}
        state['untracked'] = {'source': '', 'agents': ['Pi']}
        del state['domain-modeling']
        (home / '.codex/skills/by-hand-codex').mkdir(parents=True)
        (home / '.codex/skills/by-hand-codex/SKILL.md').write_text('mine\n')
        (home / '.codex/skills/README.md').write_text('not a skill\n')
        (home / '.config/opencode/opencode.json').write_text('{}\n')
        # OpenCode accepts JSONC; comments and trailing commas must not break status.
        opencode = home / '.config/opencode/opencode.jsonc'
        opencode.write_text('// mine\n' + opencode.read_text().replace('"mcp": {', '"mcp": { /* c */', 1)[:-2] + ',}\n')
        (home / 'skills-state.json').write_text(json.dumps(state))
        out = uniform('status', ok=False)
        for flag in ['MCP servers outside the uniform (next apply removes): by-hand',
                     'rules: ~/.codex/AGENTS.md differs',
                     'plugins outside the uniform: 1password@1password',
                     'skills outside the uniform: by-hand', 'skills outside the uniform: untracked',
                     'skills missing: domain-modeling',
                     'skills outside the uniform: by-hand-codex',
                     'both ~/.config/opencode/opencode.json and ~/.config/opencode/opencode.jsonc exist']:
            assert flag in out, (flag, out)
        assert out.count('OUT OF UNIFORM') == 5, out
        # Apply wipes all of that without any source change, except an untracked
        # skill, which only its owner can remove.
        uniform('apply', '--force')
        out = uniform('status', ok=False)
        assert out.count('OUT OF UNIFORM') == 3 and 'skills outside the uniform: untracked' in out and 'by-hand-codex' in out, out
        assert 'by-hand' not in json.loads((home / '.claude.json').read_text())['mcpServers']
        shutil.rmtree(home / '.codex/skills/by-hand-codex')
        (home / '.config/opencode/opencode.json').unlink()
        state = json.loads((home / 'skills-state.json').read_text())
        del state['untracked']
        (home / 'skills-state.json').write_text(json.dumps(state))
        assert uniform('status').count('in uniform') == 5

        # A local source is part of the uniform only where it exists, and is stored
        # with ~/ so the manifest stays portable.
        uniform('skill', 'add', str(home / 'mine'), 'mine')
        assert data()['skills'][-1] == {'source': '~/mine', 'skills': ['mine']}
        assert uniform('status').count('in uniform') == 5
        (home / 'mine/mine').mkdir(parents=True)
        assert uniform('status', ok=False).count('skills missing: mine') == 5
        uniform('apply', '--force')
        assert uniform('status').count('in uniform') == 5
        assert json.loads((home / 'skills-state.json').read_text())['mine']['source'] == str(home / 'mine')
        uniform('skill', 'remove', str(home / 'mine'))  # as added, by absolute path
        uniform('apply', '--force')
        assert 'mine' not in json.loads((home / 'skills-state.json').read_text())

        # A source change not yet applied shows as pending.
        uniform('mcp', 'remove', 'context7')
        out = uniform('status', ok=False)
        assert 'not applied yet' in out and 'MCP servers outside the uniform (next apply removes): context7' in out, out
        assert not (ROOT / 'tests' / 'skills-state.json').exists()
    print('uniform script: ok')


if __name__ == '__main__':
    main()
