#!/usr/bin/env python3
"""Render and apply the hansard set-up against a temporary HOME.

launchctl, mise and gh are stubs and the proxy is a stand-in on a free port, so
this never touches the real HOME, launchd or a running proxy.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import tempfile
import threading
import tomllib

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / '.chezmoiscripts'
PROXY, COLLECT = (f'uk.co.innox.hansard-{name}' for name in ('proxy', 'collect'))
ENV = {'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_GATEWAY_HINT_HEADERS'}


class StandIn(BaseHTTPRequestHandler):
    answer = b'hansard: unknown route\n'

    def do_GET(self):
        self.send_response(404)
        self.end_headers()
        self.wfile.write(self.answer)

    def log_message(self, *args):
        pass


def run(*args, ok=True, **kwargs):
    result = subprocess.run(args, text=True, capture_output=True, **kwargs)
    if (result.returncode == 0) != ok:
        raise SystemExit(f'{args}: exit {result.returncode}\n{result.stdout}{result.stderr}')
    return result.stdout if ok else result.stdout + result.stderr


def main():
    if sys.platform != 'darwin':
        print('hansard: skipped, macOS only')
        return
    with tempfile.TemporaryDirectory(prefix='dotfiles-archive-') as tmp:
        base = Path(tmp).resolve()
        home, stubs, calls = base / 'home', base / 'bin', base / 'calls'
        for existing in ['.claude', '.claude_clean', '.config', '.local/bin', 'Library/LaunchAgents']:
            (home / existing).mkdir(parents=True)
        stubs.mkdir()
        for path, body in {
            # Loaded agents are files beside the log of calls.
            stubs / 'launchctl': f'''echo "$1 ${{2##*/}} ${{3##*/}}" >> {calls}
case "$1" in
  bootstrap) [ -f "$3" ] && touch "{base}/$(basename "$3" .plist).loaded" ;;
  bootout) rm "{base}/${{2##*/}}.loaded" ;;
  print) [ -e "{base}/${{2##*/}}.loaded" ] ;;
esac''',
            stubs / 'gh': 'echo invented-token',
            home / '.local/bin/mise': f'echo "mise $1 ${{MISE_GITHUB_TOKEN:-no token}}" >> {calls}',
        }.items():
            path.write_text(f'#!/bin/bash\n{body}\n')
            path.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k != 'MISE_GITHUB_TOKEN'}
        env |= {'HOME': str(home), 'PATH': f'{stubs}{os.pathsep}{os.environ["PATH"]}'}
        config = base / 'chezmoi.toml'
        config.write_text('[data]\n')
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]

        def chezmoi(*args, template=None, **data):
            data = {'devMachine': True, 'work': False, 'tldrawOffline': False,
                    'hansard': {'port': port}} | data
            return run('chezmoi', '--source', str(ROOT), '--config', str(config), '--destination', str(home),
                       '--persistent-state', str(base / 'state.boltdb'),
                       '--override-data', json.dumps(data), *args, env=env, input=template)

        def hook(name, ok=True, **data):
            """Run a hook as chezmoi would, and return what it called and printed."""
            script = chezmoi('execute-template', template=(HOOKS / name).read_text(), **data)
            if not script.strip():
                return None
            (base / 'hook.sh').write_text(script)
            run('bash', '-n', str(base / 'hook.sh'))
            calls.write_text('')
            return run('bash', str(base / 'hook.sh'), ok=ok, env=env) + calls.read_text()

        def managed(**data):
            return set(chezmoi('managed', '--exclude', 'externals,scripts', **data).splitlines())

        def settings(name='.claude', **data):
            chezmoi('apply', '--force', '--exclude', 'scripts', str(home / name / 'settings.json'), **data)
            return json.loads((home / name / 'settings.json').read_text())

        hansard_files = {'.config/hansard', '.config/hansard/betterleaks.toml', '.config/hansard/config.json',
                         f'Library/LaunchAgents/{PROXY}.plist'}
        hooks = ['run_onchange_after_08-hansard-proxy.sh.tmpl', 'run_onchange_after_08-hansard-collect.sh.tmpl']
        mise_hook = 'run_onchange_after_02-install-mise.sh.tmpl'
        every = dict(hansardProxy=True, hansardRoute=True, hansardCollect=True)

        server = HTTPServer(('127.0.0.1', port), StandIn)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        # Nothing on work machines or outside development, whatever the flags and
        # even with a proxy answering.
        for off in [{'work': True}, {'devMachine': False}]:
            data = every | off
            assert not [f for f in managed(**data) if 'hansard' in f or 'claude_' in f], off
            # A machine that stops qualifying stops what it was running.
            for name, agent in zip(hooks, [PROXY, COLLECT]):
                loaded, plist = base / f'{agent}.loaded', home / f'Library/LaunchAgents/{agent}.plist'
                loaded.touch()
                plist.touch()
                assert 'bootstrap' not in hook(name, **data)
                assert not loaded.exists() and not plist.exists(), (off, name)
            for source in ['private_dot_claude/settings.json.tmpl', 'dot_config/mise/config.toml.tmpl',
                           f'.chezmoiscripts/{mise_hook}']:
                text = (ROOT / source).read_text()
                rendered = chezmoi('execute-template', template=text, **data)
                assert not any(word in rendered for word in ['hansard', 'betterleaks', 'ANTHROPIC', '127.0.0.1']), source
                assert rendered == chezmoi('execute-template', template=text, **off), source

        # Off by default, and route and collect do nothing without the proxy flag.
        for data in [{}, every | {'hansardProxy': False}]:
            assert not [f for f in managed(**data) if 'hansard' in f.lower()], data
            assert 'env' not in settings(**data) and 'env' not in settings('.claude_clean', **data)
            assert 'bootstrap' not in hook(hooks[0], **data) + hook(hooks[1], **data)
            assert 'no token' in hook(mise_hook, **data)

        # The proxy alone: installed, configured, started; no route and no timer.
        on = {'hansardProxy': True}
        files = managed(**on)
        assert hansard_files <= files and f'Library/LaunchAgents/{COLLECT}.plist' not in files
        assert 'env' not in settings(**on)
        assert 'mise install invented-token' in hook(mise_hook, **on)
        tools = tomllib.loads(chezmoi('execute-template', **on,
                                      template=(ROOT / 'dot_config/mise/config.toml.tmpl').read_text()))['tools']
        assert tools['github:Mezzle/hansard'] == '0.2.0'
        assert tools['github:betterleaks/betterleaks'] == '1.10.1'
        chezmoi('apply', '--force', '--exclude', 'scripts', str(home / 'Library/LaunchAgents'),
                str(home / '.config/hansard'), hansardCollectOnlyDirs=['~/recovered'], **on)
        agent = plistlib.loads((home / f'Library/LaunchAgents/{PROXY}.plist').read_bytes())
        assert agent['KeepAlive'] and agent['RunAtLoad']
        assert agent['ProgramArguments'][0].startswith(f'{home}/.local/share/mise/installs/')
        conf = json.loads((home / '.config/hansard/config.json').read_text())
        assert conf['claudeConfigDirs'] == ['~/.claude', '~/.claude_clean', '~/recovered']
        assert conf['policyCommand'] == [f'{home}/dev/home/scripts/archive-policy.ts']
        rules = tomllib.loads((home / '.config/hansard/betterleaks.toml').read_text())
        assert rules['extend']['useDefault'] and {r['id'] for r in rules['rules']} == {'url-token', 'bearer-token'}
        out = hook(hooks[0], **on)
        assert 'bootstrap' in out and 'proxy is up' in out, out
        assert 'bootstrap' not in hook(hooks[1], **on)

        # Routed in both live config directories while the proxy answers.
        route = on | {'hansardRoute': True}
        for name in ['.claude', '.claude_clean']:
            written = settings(name, **route)
            assert written['env'] == {'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{port}/anthropic',
                                      'CLAUDE_CODE_GATEWAY_HINT_HEADERS': '1'}
            assert written['cleanupPeriodDays'] == 3650
        # Something else on the port, or nothing, takes the route out again.
        StandIn.answer = b'not the one\n'
        assert 'env' not in settings(**route)
        StandIn.answer = b'hansard: unknown route\n'
        assert ENV == set(settings(**route)['env'])

        # Collect: a timer, and turning it on leaves the proxy running.
        both = on | {'hansardCollect': True}
        proxy_hook = (HOOKS / hooks[0]).read_text()
        assert (chezmoi('execute-template', template=proxy_hook, **on)
                == chezmoi('execute-template', template=proxy_hook, **route, hansardCollect=True))
        chezmoi('apply', '--force', '--exclude', 'scripts', str(home / 'Library/LaunchAgents'), **both)
        agent = plistlib.loads((home / f'Library/LaunchAgents/{COLLECT}.plist').read_bytes())
        assert agent['StartInterval'] == 900 and agent['RunAtLoad'] and 'KeepAlive' not in agent
        assert 'bootstrap' in hook(hooks[1], **both)

        # Off again: the timer goes, then the route, then the proxy.
        hook(hooks[1], **route)
        assert not (home / f'Library/LaunchAgents/{COLLECT}.plist').exists()
        assert (base / f'{PROXY}.loaded').exists() and not (base / f'{COLLECT}.loaded').exists()
        assert 'env' not in settings(**on) and 'env' not in settings('.claude_clean', **on)
        hook(hooks[0])
        assert not (home / f'Library/LaunchAgents/{PROXY}.plist').exists()
        assert not (base / f'{PROXY}.loaded').exists()

        # A proxy that is down: no route, and its hook fails and says what to do.
        server.shutdown()
        server.server_close()
        assert 'env' not in settings(**route)
        chezmoi('apply', '--force', '--exclude', 'scripts', str(home / 'Library/LaunchAgents'), **route)
        out = hook(hooks[0], ok=False, **route)
        assert 'chezmoi apply ~/.claude ~/.claude_clean\n' in out, out
        assert not (home / f'Library/LaunchAgents/{PROXY}.plist').exists()
        assert not (base / f'{PROXY}.loaded').exists()
        (home / '.claude_personal').mkdir(mode=0o700)
        chezmoi('apply', '--force', '--exclude', 'scripts', str(home / 'Library/LaunchAgents'), **route)
        assert '~/.claude_clean ~/.claude_personal\n' in hook(hooks[0], ok=False, **route)
        assert settings('.claude_personal', **route) == {'cleanupPeriodDays': 3650}
        assert (home / '.claude_personal').stat().st_mode & 0o777 == 0o700

        # The local config keeps the flags when it is generated again.
        init = (ROOT / '.chezmoi.yaml.tmpl').read_text()
        kept = chezmoi('execute-template', '--init', template=init, hansardCollectOnlyDirs=['~/recovered'], **route)
        for line in ['hansardProxy: true', 'hansardRoute: true', 'hansardCollect: false',
                     'hansardCollectOnlyDirs: ["~/recovered"]']:
            assert line in kept, line
        assert 'hansardProxy: false' in chezmoi('execute-template', '--init', template=init)
    print('hansard: ok')


if __name__ == '__main__':
    main()
