"""Exercise disk-reclaim using temporary Git repos and stand-in tools only."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'private_dot_local/private_bin/private_executable_disk-reclaim'
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader('reclaim', str(SCRIPT))
module = importlib.util.module_from_spec(importlib.util.spec_from_loader('reclaim', loader))
loader.exec_module(module)
r = module
real_activity = r.active_paths
FUTURE = time.time() + 60 * r.DAY


def write(path, value='data', recent=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value)
    if recent:
        os.utime(path, (FUTURE, FUTURE))
    return path


def git(where, *args):
    subprocess.run(['/usr/bin/git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
                    '-C', str(where), *args], capture_output=True, check=True)


def store(root, version='v11'):
    p = root / '.pnpm-store'
    write(p / version / 'files/ae' / ('b' * 126 + '-exec'))
    if version == 'v11':
        write(p / version / 'index.db')
    return p


def turbo(path, stem, fresh=False):
    return [write(path / (stem + tail), recent=fresh and tail == '-meta.json')
            for tail in ('-meta.json', '-manifest.json', '.tar.zst')]


class ReclaimTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / 'home'
        self.dev = self.base / 'dev'
        self.t3 = self.home / '.t3'
        self.tools = self.base / 'bin'
        self.calls = self.base / 'calls'
        self.state = self.home / '.local/state/disk-reclaim'
        self.home.mkdir()
        self.dev.mkdir()
        self.tools.mkdir()
        self.shared = [self.dev / '.pnpm-store', self.home / 'Library/pnpm/store']
        self.stack.enter_context(patch.multiple(
            r, HOME=self.home, DEV=self.dev, T3=self.t3, DATA=self.base, STATE=self.state,
            ROOTS=[self.dev, self.t3 / 'worktrees', self.t3 / 'scratch', self.t3 / 'projects'],
            SHARED=self.shared, TOOLS=str(self.tools)))
        self.stack.enter_context(patch.dict(os.environ, {
            'HOME': str(self.home), 'PATH': str(self.tools), 'RECLAIM_CALLS': str(self.calls),
            'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null', 'IDLE_DAYS': '14',
            'CACHE_DAYS': '14', 'ANDROID_DAYS': '30', 'DOCKER_UNTIL': '168h',
        }, clear=True))
        for name in ('docker', 'pnpm', 'mise'):
            stub = ('#!/bin/sh\n'
                    'if [ "$1" = context ]; then echo unix:///tmp/mock.sock; exit 0; fi\n'
                    'printf "%s %s\\n" "${0##*/}" "$*" >> "$RECLAIM_CALLS"\n')
            write(self.tools / name, stub).chmod(0o700)
        self.log = io.StringIO()
        self.stack.enter_context(contextlib.redirect_stdout(self.log))
        self.stack.enter_context(patch.object(r, 'active_paths', return_value=set()))
        self.project = self.repo('project with spaces')
        self.android = self.project / 'android/app/build/intermediates'
        write(self.project / 'android/app/build.gradle')

    def repo(self, name):
        repo = self.dev / name
        repo.mkdir(parents=True)
        git(repo, 'init', '-q')
        write(repo / '.gitignore', 'node_modules/\n.next/\n.turbo/\n.pnpm-store/\nandroid/app/build/\ntarget/\n')
        git(repo, 'add', '.gitignore')
        return repo

    def run_job(self, apply=True):
        job = r.Reclaim(apply)
        job.now = FUTURE
        job.run()
        return job

    def test_dry_run_has_no_side_effect_then_apply_cleans_only_known_items(self):
        targets = [write(self.android / n / 'lib.so') for n in r.NATIVE]
        targets += [store(self.project), store(self.repo('other'), 'v3'),
                    write(self.home / '.npm/_npx/abc/bin/file'),
                    write(self.home / 'Library/Caches/JetBrains/Toolbox/backup/old/ide'),
                    write(self.home / 'Library/Caches/JetBrains/Toolbox/download/old.zip')]
        keep = [write(self.android / 'intermediary_bundle/release.aab'),
                write(self.android.parent / 'outputs/apk/app.apk'), self.project / '.gitignore',
                write(self.project / 'android/app/build/outputs/mapping/release/mapping.txt'),
                write(self.project / 'src/main.kt'), write(self.project / 'build/cxx/data'),
                write(self.shared[0] / 'v11/files/owned'), write(self.shared[1] / 'v11/files/owned')]
        self.run_job(False)
        self.assertTrue(all(p.exists() for p in targets + keep))
        self.assertEqual(self.calls.read_text().splitlines(), [
            'docker --host unix:///tmp/mock.sock info',
            'docker --host unix:///tmp/mock.sock system df',
            'docker --host unix:///tmp/mock.sock volume ls -q',
            'docker --host unix:///tmp/mock.sock volume ls -q --filter dangling=true',
            'mise prune --dry-run'])
        self.assertFalse(self.state.exists())
        job = self.run_job()
        self.assertEqual(job.errors, 0)
        self.assertFalse(any(p.exists() for p in targets))
        self.assertTrue(all(p.exists() for p in keep))
        calls = self.calls.read_text()
        self.assertNotIn('volume rm', calls)
        self.assertIn('docker --host unix:///tmp/mock.sock image prune -a -f --filter until=168h', calls)
        self.assertIn('docker --host unix:///tmp/mock.sock builder prune -f --filter until=168h', calls)
        self.assertEqual(calls.count('pnpm store prune'), 2)
        self.assertEqual(self.run_job().count, 0)

    def test_skip_tracked_recent_unrecognised_and_locked_output(self):
        cxx = write(self.android / 'cxx/tracked')
        git(self.project, 'add', '-f', str(cxx))
        recent = write(self.android / 'merged_native_libs/fresh.so', recent=True)
        bundle = write(self.android / 'stripped_native_libs/kept.aab')
        user = write(self.project / 'target/notes')
        locked = self.repo('locked')
        write(locked / '.git/index.lock')
        kept = write(locked / '.next/expired')
        unknown = write(self.dev / 'unknown/node_modules/src')
        subgit = write(self.project / 'node_modules/dep/.git/HEAD')
        other = self.repo('not ignored')
        write(other / '.gitignore', '')
        ignored = write(other / '.next/assets')
        self.run_job()
        for p in [cxx, recent, bundle, user, kept, unknown, subgit, ignored]:
            self.assertTrue(p.exists(), p)

    def test_busy_or_changed_during_scan(self):
        f = write(self.android / 'cxx/lib.so')
        with patch.object(r, 'active_paths', side_effect=[set(), {str(self.project)}]):
            self.run_job()
        self.assertTrue(f.exists())
        with patch.object(r, 'active_paths', return_value={str(self.project)}):
            self.run_job()
        self.assertTrue(f.exists())

    def test_no_symlink_escape(self):
        original = write(self.base / 'unrelated/never-delete')
        self.android.mkdir(parents=True)
        (self.android / 'cxx').symlink_to(original.parent, target_is_directory=True)
        (self.project / '.next').symlink_to(original.parent, target_is_directory=True)
        link = self.project / 'node_modules/.bin/out'
        link.parent.mkdir(parents=True)
        link.symlink_to(original)
        self.run_job()
        self.assertFalse(link.exists())
        self.assertTrue((self.project / '.next').is_symlink())
        self.assertTrue(original.exists())

    def test_stores_in_use_and_unrecognised_stores(self):
        linked = store(self.project)
        json_linked = store(self.repo('JSON store'))
        same_checkout = store(self.repo('installed'))
        unknown = store(self.repo('unknown'))
        young = store(self.repo('young'))
        alias = store(self.repo('alias'))
        write(same_checkout.parent / 'pkg/node_modules/example/package.json')
        write(unknown / 'v11/files/data.txt')
        write(young / 'v11/index.db', recent=True)
        write(self.repo('dependent') / 'node_modules/.modules.yaml', f'storeDir: {linked}/v11\n')
        write(self.repo('json metadata') / 'node_modules/.modules.yaml',
              json.dumps({'storeDir': str(json_linked / 'v11')}, indent=2))
        (self.repo('dependent2') / '.pnpm-store').symlink_to(alias, target_is_directory=True)
        unused = store(self.repo('unused'))
        self.run_job()
        self.assertFalse(unused.exists())
        self.assertTrue(all(p.exists() for p in (linked, json_linked, same_checkout, unknown, young, alias)))

    def test_unreadable_store_format_blocks_store_removal(self):
        p = store(self.project)
        write(self.repo('unknown') / 'node_modules/.modules.yaml', '{"storeDir": ')
        job = self.run_job()
        self.assertFalse(job.inventory_ok)
        self.assertTrue(p.exists())

    def test_no_deletion_if_metadata_changes_just_before_removal(self):
        p = store(self.project)
        dep = write(self.repo('external') / 'node_modules/.modules.yaml',
                    f'storeDir: {self.shared[0]}/v11\n', recent=True)
        def making_install():
            write(dep, f'storeDir: {p}/v11\n', recent=True)
            return set()
        with patch.object(r, 'active_paths') as activity:
            activity.side_effect = lambda: making_install() if activity.call_count == 2 else set()
            self.run_job()
        self.assertTrue(p.is_dir())

    def test_new_deep_file_cancels_removal(self):
        p = write(self.android / 'cxx/nested/unmodified.so')
        def on_check():
            write(p.parent / 'just-created.so', recent=True)
            return set()
        with patch.object(r, 'active_paths') as activity:
            activity.side_effect = lambda: on_check() if activity.call_count == 2 else set()
            self.run_job()
        self.assertTrue(p.exists())

    def test_crossing_back_to_low_does_not_send_a_new_warning(self):
        job = r.Reclaim(True)
        with patch.object(r.subprocess, 'run') as runner:
            for free in [88, 42, 55, 65, 82, 71]:
                r.record(dict(free=100), dict(free=free), job)
        self.assertEqual(runner.call_count, 2)

    def test_weekly_report_only(self):
        linked = self.dev / 't3-worktrees/test/feature'
        git(self.project, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
            'commit', '-qm', 'init')
        git(self.project, 'worktree', 'add', '-q', '--detach', str(linked))
        work = write(linked / 'unpublished.txt')
        job = r.Reclaim(True)
        job.now = FUTURE
        job.weekly = True
        job.run()
        self.assertIn(f'review worktree (no deletion): {linked}', self.log.getvalue())
        self.assertTrue(work.exists())
        self.assertTrue((linked / '.git').is_file())

    def test_turbo_preserves_mixed_age_groups_unknown_files_and_config(self):
        cache = self.project / '.turbo/cache'
        old = turbo(cache, 'c'*16)
        young = turbo(cache, 'd'*16, True)
        extra = [write(cache / ('f'*16 + '.tar.zst')), write(cache / 'notes'),
                 write(cache.parent / 'config.json')]
        self.run_job()
        self.assertFalse(any(p.exists() for p in old))
        self.assertTrue(all(p.exists() for p in young + extra))

    def test_bare_and_linked_worktrees(self):
        bare = self.dev / 'bundle'
        bare.mkdir()
        git(bare, 'init', '-q', '--bare', '.bare')
        write(bare / '.git', 'gitdir: ./.bare\n')
        cache = turbo(bare / '.turbo/cache', 'a'*16)
        git(self.project, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
            'commit', '-qm', 'init')
        linked = self.dev / 't3-worktrees/project/linked'
        git(self.project, 'worktree', 'add', '-q', '--detach', str(linked))
        files = [write(linked / 'node_modules/dependency'), write(linked / '.next/output')]
        dirty = write(linked / 'my-local-work.txt')
        self.run_job()
        self.assertFalse(any(p.exists() for p in cache + files))
        self.assertTrue(dirty.exists())
        self.assertTrue((linked / '.git').is_file())
        self.assertTrue((bare / '.bare/HEAD').exists())

    def test_fresh_index_and_recent_changes_veto_deletion(self):
        p = write(self.project / 'node_modules/user')
        q = write(self.android / 'cxx/new')
        job = r.Reclaim(True)
        job.run()
        self.assertTrue(p.exists())
        self.assertTrue(q.exists())
        job.now = time.time() + 20 * r.DAY
        job.run()
        self.assertFalse(p.exists())
        self.assertTrue(q.exists())

    def test_failed_inventory_never_deletes(self):
        target = store(self.project)
        with patch.object(r, 'active_paths', side_effect=RuntimeError('inventory missing')):
            with self.assertRaises(RuntimeError):
                self.run_job()
        self.assertTrue(target.is_dir())
        self.assertFalse(self.calls.exists())

    def test_external_failures_reported(self):
        write(self.tools / 'mise', '#!/bin/sh\nexit 1\n')
        self.assertEqual(self.run_job().errors, 1)

    def test_remote_docker_context_is_never_pruned(self):
        write(self.tools / 'docker',
              '#!/bin/sh\nif [ "$1" = context ]; then echo ssh://remote; exit 0; fi\n'
              'echo unexpected >> "$RECLAIM_CALLS"\n')
        self.run_job()
        self.assertNotIn('unexpected', self.calls.read_text())

    def docker_volumes(self, rows):
        # rows: name, compose project, CreatedAt; every listed volume is unattached.
        names = ' '.join(n for n, _, _ in rows)
        table = '\\n'.join('\\t'.join(r) for r in rows)
        write(self.tools / 'docker',
              '#!/bin/sh\nif [ "$1" = context ]; then echo unix:///tmp/mock.sock; exit 0; fi\n'
              'printf "%s %s\\n" "${0##*/}" "$*" >> "$RECLAIM_CALLS"\n'
              f'case "$*" in *"volume ls"*) echo "{names}";; *"volume inspect"*) printf "{table}\\n";; esac\n'
              ).chmod(0o700)

    def removed_volumes(self):
        return [line.rsplit(' ', 1)[1] for line in self.calls.read_text().splitlines()
                if ' volume rm ' in line]

    def test_volumes_go_only_after_their_checkout_disappears(self):
        old, new = '2026-01-01T00:00:00Z', time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(FUTURE))
        self.repo('gone')
        self.docker_volumes([('gone_db', 'gone', new), ('projectwithspaces_db', 'projectwithspaces', old),
                             ('named-elsewhere_db', 'named-elsewhere', old), ('a' * 64, '', old),
                             ('b' * 64, '', new), ('shared-cache', '', old)])
        self.run_job(False)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.removed_volumes(), [])
        self.run_job()
        self.assertEqual(self.removed_volumes(), ['a' * 64])
        self.assertEqual(json.loads((self.state / 'volumes.json').read_text()),
                         {'gone_db': new, 'projectwithspaces_db': old})
        shutil.rmtree(self.dev / 'gone')
        self.calls.unlink()
        self.run_job(False)
        self.assertEqual(self.removed_volumes(), [])
        self.assertIn('would run docker --host unix:///tmp/mock.sock volume rm gone_db', self.log.getvalue())
        self.run_job()
        self.assertEqual(sorted(self.removed_volumes()), sorted(['gone_db', 'a' * 64]))

    def test_volume_never_seen_with_its_checkout_is_kept(self):
        # Same project label as a removed checkout, but another or a recreated volume.
        self.repo('gone')
        self.docker_volumes([('gone_db', 'gone', '2026-01-01T00:00:00Z')])
        self.run_job()
        shutil.rmtree(self.dev / 'gone')
        self.docker_volumes([('gone_db', 'gone', '2026-02-02T00:00:00Z'),
                             ('foreign_db', 'gone', '2026-01-01T00:00:00Z')])
        self.run_job()
        self.assertEqual(self.removed_volumes(), [])

    def test_incomplete_scan_keeps_volumes(self):
        self.docker_volumes([('gone_db', 'gone', '2026-01-01T00:00:00Z')])
        write(self.state / 'volumes.json', '{"gone_db": "2026-01-01T00:00:00Z"}')
        with patch.object(r, 'protected_store_paths', return_value=None):
            self.run_job()
        self.assertEqual(self.removed_volumes(), [])
        self.assertNotIn('volume ls', self.calls.read_text())

    def test_missing_development_volume_keeps_volumes(self):
        self.docker_volumes([('gone_db', 'gone', '2026-01-01T00:00:00Z')])
        write(self.state / 'volumes.json', '{"gone_db": "2026-01-01T00:00:00Z"}')
        shutil.rmtree(self.dev)
        for mounted_empty in (False, True):
            if mounted_empty:
                self.dev.mkdir()
            self.run_job()
            self.assertEqual(self.removed_volumes(), [])

    def test_weekly_simulator_clean_up(self):
        write(self.tools / 'xcrun', '#!/bin/sh\nprintf "xcrun %s\\n" "$*" >> "$RECLAIM_CALLS"\n').chmod(0o700)
        with patch.object(r.dt, 'date') as date:
            date.today.return_value.weekday.return_value = 2
            self.run_job()
            self.assertNotIn('simctl', self.calls.read_text())
            date.today.return_value.weekday.return_value = 6
            self.run_job(False)
            self.assertNotIn('simctl', self.calls.read_text())
            self.run_job()
        self.assertIn('xcrun simctl delete unavailable', self.calls.read_text())

    def test_actual_open_file_blocks_removal(self):
        target = write(self.android / 'cxx/nested/lib.so')
        with patch.object(r, 'active_paths', real_activity), target.open():
            self.assertIn(str(self.project), real_activity())
            self.run_job()
        self.assertTrue(target.exists())
        self.run_job()
        self.assertFalse(target.exists())

    def test_existing_output_types_and_rust_marker(self):
        compiled = write(self.project / 'target/release/output')
        missing = write(self.repo('nonrust') / 'target/keep')
        write(self.project / 'Cargo.toml')
        self.run_job()
        self.assertFalse(compiled.exists())
        self.assertTrue(missing.exists())

    def test_history_is_bounded_and_alerts_only_on_crossing(self):
        job = r.Reclaim(True)
        with patch.object(r.subprocess, 'run') as runner:
            for free in [112] * 92 + [73, 74, 46, 44, 99, 73]:
                r.record(dict(free=112), dict(free=free), job)
        self.assertEqual(runner.call_count, 3)
        self.assertTrue(all(c.args[0][0] == '/usr/bin/osascript' for c in runner.call_args_list))
        events = json.loads((self.state / 'history.json').read_text())
        self.assertEqual(len(events), 90)
        self.assertEqual(events[-1]['net_free_gb'], -39)
        self.assertEqual(events[-1]['level'], 'low')
        self.assertEqual(events[-3]['level'], 'critical')

    def test_job_cli_and_lock(self):
        with patch.object(sys, 'argv', [str(SCRIPT)]):
            self.assertEqual(r.main(), 0)
            self.assertFalse(self.state.exists())
        with patch.object(sys, 'argv', [str(SCRIPT), '--apply']):
            with SCRIPT.open('rb') as stream:
                r.fcntl.flock(stream, r.fcntl.LOCK_EX)
                self.assertEqual(r.main(), 1)
            with patch.object(r, 'free_gb', return_value=115):
                self.assertEqual(r.main(), 0)
        self.assertTrue((self.state / 'history.json').is_file())
        with patch.object(sys, 'argv', [str(SCRIPT), '--app']), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                r.main()


if __name__ == '__main__':
    unittest.main()
