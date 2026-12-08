#!/usr/bin/env python3
"""Exercise rendered hooks with a fake network installer and a temporary HOME."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ['claude-code', 'codex', 'opencode', 'pi', 'antigravity']
PATHS = ['.claude/skills', '.codex/skills', '.config/opencode/skills', '.pi/agent/skills',
         '.gemini/config/skills']

# Models canonical copies, per-agent links, and source-based update records. This
# deliberately does not invoke npm or claim to integration-test skills.sh itself.
STUB = r'''#!/usr/bin/env python3
import json, os, pathlib, shutil, sys
home = pathlib.Path(os.environ['HOME'])
args = sys.argv[1:]
state_file = home / 'sources.json'
state = json.loads(state_file.read_text()) if state_file.exists() else {}
lock = home / '.agents/.skill-lock.json'


def save():
    state_file.write_text(json.dumps(state))
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({'skills': {n: {'source': s} for n, s in state.items()}}))


if args[:3] == ['-y', 'skills@latest', 'remove']:
    assert args[3:5] == ['-g', '-y'], args
    with (home / 'calls.jsonl').open('a') as log:
        log.write(json.dumps(['remove', args[5:]]) + '\n')
    for name in args[5:]:
        del state[name]
        shutil.rmtree(home / '.agents/skills' / name, ignore_errors=True)
        for directory in json.loads(os.environ['TEST_PATHS']):
            target = home / directory / name
            if target.is_symlink():
                target.unlink()
    save()
    sys.exit()
assert args[:3] == ['-y', 'skills@latest', 'add'], args
assert args[4:6] == ['-g', '-y'], args
agents = args[args.index('-a') + 1:args.index('-s')]
assert agents == json.loads(os.environ['TEST_AGENTS'])
source = args[3]
selected = args[args.index('-s') + 1:]
with (home / 'calls.jsonl').open('a') as log:
    log.write(json.dumps([source, selected]) + '\n')
if selected == ['*']:
    assert source == 'Mezzle/skills'
    manifest = json.loads((pathlib.Path(os.environ['MEZZLE_SKILLS_SOURCE']) / '.claude-plugin/plugin.json').read_text())
    selected = [pathlib.Path(p).name for p in manifest['skills']]
for name in selected:
    canonical = home / '.agents/skills' / name
    canonical.mkdir(parents=True, exist_ok=True)
    (canonical / 'SKILL.md').write_text(source)
    # skills.sh records a moved repository's new name, as for kepano/obsidian-skills.
    state[name] = 'moved/obsidian-skills' if source == 'obsidianmd/obsidian-skills' else source
    for directory in json.loads(os.environ['TEST_PATHS']):
        target = home / directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        elif target.exists():
            shutil.rmtree(target)
        target.symlink_to(canonical)
save()
'''


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, capture_output=True, **kwargs).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skills-source', required=True, type=Path)
    args = parser.parse_args()
    source = args.skills_source.resolve()
    manifest = json.loads((source / '.claude-plugin/plugin.json').read_text())
    wayfinder = 'skills/engineering/wayfinder'
    assert any(Path(p).as_posix().removeprefix('./') == wayfinder for p in manifest['skills'])
    text = (source / wayfinder / 'SKILL.md').read_text()
    for phrase in ['ready-for-agent', 'ready-for-human', 'agent brief',
                   'blocked ticket', 'neither ready role', 'unblocked, and unclaimed']:
        assert phrase in text, phrase
    with tempfile.TemporaryDirectory(prefix='dotfiles-skills-') as tmp:
        base = Path(tmp).resolve()
        home = base / 'home'
        home.mkdir()
        editable = base / 'editable'
        # Copy only installer inputs; no writes to the supplied source checkout.
        for relative in ['scripts/install_skills.py', '.claude-plugin/plugin.json']:
            target = editable / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, target)
        for relative in [*manifest['skills'], 'skills/in-progress/security-review']:
            shutil.copytree(source / relative, editable / relative)
        bin_dir = base / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'npx').write_text(STUB)
        (bin_dir / 'npx').chmod(0o755)
        # Fail if a hook unexpectedly attempts a clone/network fetch.
        (bin_dir / 'git').write_text('#!/bin/sh\nexit 99\n')
        (bin_dir / 'git').chmod(0o755)
        config = base / 'chezmoi.toml'
        config.write_text('[data]\ndevMachine = true\n')
        env = {**os.environ, 'HOME': str(home), 'MEZZLE_SKILLS_SOURCE': str(editable),
               'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
               'TEST_AGENTS': json.dumps(AGENTS), 'TEST_PATHS': json.dumps(PATHS)}
        hooks = []
        for name in ['run_after_04-install-mezzle-skills', 'run_onchange_after_05-agent-skills']:
            template = ROOT / '.chezmoiscripts' / f'{name}.sh.tmpl'
            rendered = run('chezmoi', '--source', str(ROOT), '--config', str(config),
                           'execute-template', input=template.read_text(), env=env)
            script = base / f'{name}.sh'
            script.write_text(rendered)
            run('bash', '-n', str(script))
            hooks.append(script)
            disabled = run('chezmoi', '--source', str(ROOT), '--config', str(config),
                           '--override-data', '{"devMachine":false}', 'execute-template',
                           input=template.read_text(), env=env)
            assert not disabled.strip()

        def check():
            state = json.loads((home / 'sources.json').read_text())
            assert state['wayfinder'] == 'Mezzle/skills'
            assert state['triage'] == state['setup-matt-pocock-skills'] == 'mattpocock/skills'
            for directory in PATHS:
                target = home / directory / 'wayfinder'
                if directory in PATHS[:2]:
                    assert target.resolve() == editable / wayfinder, (target, target.resolve(), editable / wayfinder)
                else:
                    assert target.resolve() == home / '.agents/skills/wayfinder'
                    assert (target / 'SKILL.md').read_text() == 'Mezzle/skills'
            calls = [json.loads(line) for line in (home / 'calls.jsonl').read_text().splitlines()]
            for remote, selection in calls:
                if remote == 'remove':
                    assert selection == ['stale'], selection
                if remote == 'mattpocock/skills':
                    assert 'wayfinder' not in selection
                    assert 'triage' in selection and 'setup-matt-pocock-skills' in selection

        # Start with stale upstream ownership and a skill the manifest doesn't list,
        # then exercise initial order and reruns.
        (home / 'sources.json').write_text(json.dumps(
            {'wayfinder': 'mattpocock/skills', 'stale': 'someone/else'}))
        for hook in [*hooks, *hooks, hooks[1], hooks[0]]:
            run('bash', str(hook), env=env)
            if (home / 'calls.jsonl').exists():
                check()
        # Hook 05 uninstalled the unlisted skill, once, and kept named skills whose
        # repository moved.
        assert json.loads((home / 'sources.json').read_text())['obsidian-cli'] == 'moved/obsidian-skills'
        assert 'stale' not in json.loads((home / 'sources.json').read_text())
        assert sum(line.startswith('["remove"') for line in (home / 'calls.jsonl').read_text().splitlines()) == 1
        # Simulated update reinstalls from recorded sources, as the CLI does.
        state = json.loads((home / 'sources.json').read_text())
        for remote in sorted(set(state.values())):
            names = [name for name, owner in state.items() if owner == remote]
            run('npx', '-y', 'skills@latest', 'add', remote, '-g', '-y', '-a', *AGENTS,
                '-s', *names, env=env)
        assert json.loads((home / 'sources.json').read_text())['wayfinder'] == 'Mezzle/skills'
        # Refresh can replace editable links; hook 04, which runs on every apply, restores them.
        run('bash', str(hooks[0]), env=env)
        check()

        # With a git checkout, hook 04 fast-forwards it and refreshes skills.sh copies
        # once per new revision. Real git only here; the stub above still guards the rest.
        real = {**env, 'PATH': env['PATH'].split(os.pathsep, 1)[1],
                'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        origin = base / 'origin'
        run('git', 'init', '-q', '-b', 'main', str(editable), env=real)
        run('git', '-C', str(editable), 'add', '-A', env=real)
        run('git', '-C', str(editable), 'commit', '-qm', 'one', env=real)
        run('git', 'clone', '-q', '--bare', str(editable), str(origin), env=real)
        run('git', '-C', str(editable), 'remote', 'add', 'origin', str(origin), env=real)
        run('git', '-C', str(editable), 'fetch', '-q', 'origin', env=real)
        run('git', '-C', str(editable), 'branch', '-q', '-u', 'origin/main', env=real)
        run('git', '-C', str(editable), 'remote', 'set-head', 'origin', 'main', env=real)
        upstream = base / 'upstream'
        run('git', 'clone', '-q', str(origin), str(upstream), env=real)
        (upstream / 'NEW').write_text('new')
        run('git', '-C', str(upstream), 'add', 'NEW', env=real)
        run('git', '-C', str(upstream), 'commit', '-qm', 'two', env=real)
        run('git', '-C', str(upstream), 'push', '-q', 'origin', 'main', env=real)

        def mezzle_adds():
            return sum(json.loads(line)[0] == 'Mezzle/skills'
                       for line in (home / 'calls.jsonl').read_text().splitlines())

        # Keep the npx stub, but let hook 04 reach real git.
        hook_env = {**real, 'PATH': str(bin_dir) + os.pathsep + real['PATH']}
        (bin_dir / 'git').unlink()
        before = mezzle_adds()
        run('bash', str(hooks[0]), env=hook_env)
        assert (editable / 'NEW').exists(), 'hook 04 did not fast-forward the checkout'
        assert mezzle_adds() == before + 1
        run('bash', str(hooks[0]), env=hook_env)
        assert mezzle_adds() == before + 1, 'refreshed skills.sh copies without a new revision'
        check()
        # A failed skills.sh install still relinks Codex and Claude and retries next apply.
        stamp = home / '.local/state/mezzle-skills/global-revision'
        stamp.unlink()
        working_npx = (bin_dir / 'npx').read_text()
        (bin_dir / 'npx').write_text('#!/bin/sh\nexit 1\n')
        for directory in PATHS[:2]:
            (home / directory / 'wayfinder').unlink()
        run('bash', str(hooks[0]), env=hook_env)
        assert not stamp.exists()
        check()
        (bin_dir / 'npx').write_text(working_npx)
        run('bash', str(hooks[0]), env=hook_env)
        assert stamp.exists() and mezzle_adds() == before + 2
        # An ignored local file that upstream starts tracking is never overwritten.
        (editable / '.git/info/exclude').write_text('LOCAL\n')
        (editable / 'LOCAL').write_text('mine')
        (upstream / 'LOCAL').write_text('theirs')
        run('git', '-C', str(upstream), 'add', 'LOCAL', env=real)
        run('git', '-C', str(upstream), 'commit', '-qm', 'tracks LOCAL', env=real)
        run('git', '-C', str(upstream), 'push', '-q', 'origin', 'main', env=real)
        run('bash', str(hooks[0]), env=hook_env)
        assert (editable / 'LOCAL').read_text() == 'mine', 'hook 04 overwrote an ignored file'
        check()
        # Including one inside a directory that upstream replaces with a file.
        (editable / 'LOCAL').unlink()
        (editable / '.git/info/exclude').write_text('dir/*.tmp\n')
        (editable / 'dir').mkdir()
        (editable / 'dir/mine.tmp').write_text('mine')
        run('git', '-C', str(upstream), 'rm', '-q', 'LOCAL', env=real)
        (upstream / 'dir').write_text('theirs')
        run('git', '-C', str(upstream), 'add', 'dir', env=real)
        run('git', '-C', str(upstream), 'commit', '-qm', 'adds dir', env=real)
        run('git', '-C', str(upstream), 'push', '-q', 'origin', 'main', env=real)
        run('bash', str(hooks[0]), env=hook_env)
        assert (editable / 'dir/mine.tmp').read_text() == 'mine', 'hook 04 deleted an ignored file'
        check()
        # A dirty checkout is left alone, and linking still succeeds.
        (upstream / 'NEW2').write_text('new')
        run('git', '-C', str(upstream), 'add', 'NEW2', env=real)
        run('git', '-C', str(upstream), 'commit', '-qm', 'three', env=real)
        run('git', '-C', str(upstream), 'push', '-q', 'origin', 'main', env=real)
        (editable / 'scripts/install_skills.py').write_text(
            (editable / 'scripts/install_skills.py').read_text() + '\n')
        run('bash', str(hooks[0]), env=hook_env)
        assert not (editable / 'NEW2').exists(), 'hook 04 pulled into a dirty checkout'
        check()
    print('PASS: rendering, syntax, readiness, stale-owner migration, five harnesses, '
          'unlisted-skill pruning, checkout fast-forward with one refresh per revision, offline, ignored-file and dirty-checkout fallbacks, '
          'hook ordering/reruns, editable links, and simulated source-based refresh')


if __name__ == '__main__':
    main()
