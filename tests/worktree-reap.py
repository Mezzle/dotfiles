"""Exercise worktree-reap against temporary repositories only."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'private_dot_local/private_bin/private_executable_worktree-reap'
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader('reap', str(SCRIPT))
r = importlib.util.module_from_spec(importlib.util.spec_from_loader('reap', loader))
loader.exec_module(r)
real_busy_paths = r.busy_paths
FUTURE = time.time() + 30 * r.DAY  # ctime cannot be set, so move the clock instead


def git(where, *args):
    return subprocess.run(['/usr/bin/git', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgSign=false',
                           '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', str(where), *args],
                          capture_output=True, text=True, check=True).stdout.strip()


class ReapTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.object(r, 'ROOTS', [self.base]))
        stack.enter_context(patch.object(r, 'busy_paths', return_value=[]))
        stack.enter_context(patch.object(r, 'time', SimpleNamespace(time=lambda: FUTURE)))
        stack.enter_context(patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_AUTHOR_NAME': 't',
                                                    'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
                                                    'GIT_COMMITTER_EMAIL': 't@t'}))
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q', '-b', 'main')
        (self.repo / '.gitignore').write_text('.env\n.build/\n')
        (self.repo / 'a.txt').write_text('a')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-q', '-m', 'base')

    def worktree(self, name, *args):
        path = self.base / 'wt' / name
        git(self.repo, 'worktree', 'add', '-q', *args, str(path))
        return path

    def preview(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(sys, 'argv', ['worktree-reap']):
            r.main()
        return {Path(line.split('\t')[1]).name: line.split('\t')[0] for line in out.getvalue().splitlines()}

    def reap(self, *paths):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(sys, 'argv', ['worktree-reap', '--apply', *map(str, paths)]):
            code = r.main()
        return code, out.getvalue()

    def test_clean_idle_worktree_is_removed_and_branch_kept(self):
        wt = self.worktree('clean', '-b', 'feat/clean')
        self.assertEqual(self.preview(), {'clean': 'remove'})
        self.assertEqual(self.reap(wt)[0], 0)
        self.assertFalse(wt.exists())
        self.assertEqual(git(self.repo, 'rev-parse', 'feat/clean'), git(self.repo, 'rev-parse', 'main'))

    def test_real_changes_are_committed_artefacts_are_not(self):
        wt = self.worktree('dirty', '-b', 'feat/dirty')
        (wt / 'a.txt').write_text('changed')
        (wt / 'new.ts').write_text('x')
        (wt / 'x.tsbuildinfo').write_text('junk')
        (wt / 'node_modules').mkdir()
        (wt / 'node_modules/dep.js').write_text('junk')
        self.assertEqual(self.preview(), {'dirty': 'commit+remove'})
        self.reap(wt)
        self.assertFalse(wt.exists())
        files = git(self.repo, 'show', '--name-only', '--format=%s', 'feat/dirty').splitlines()
        self.assertEqual(files[0], 'wip: save uncommitted work before worktree clean-up')
        self.assertEqual(sorted(f for f in files[1:] if f), ['a.txt', 'new.ts'])

    def test_artefact_only_changes_remove_without_commit(self):
        wt = self.worktree('junk', '-b', 'feat/junk')
        (wt / '.build').mkdir()
        (wt / '.build/out').write_text('x')
        (wt / 'x.tsbuildinfo').write_text('x')
        self.assertEqual(self.preview(), {'junk': 'remove'})
        self.reap(wt)
        self.assertEqual(git(self.repo, 'rev-parse', 'feat/junk'), git(self.repo, 'rev-parse', 'main'))

    def test_changes_to_tracked_build_output_are_never_discarded(self):
        (self.repo / 'dist').mkdir()
        for name in ('edited.js', 'deleted.js'):
            (self.repo / 'dist' / name).write_text('old')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'tracked output')
        wt = self.worktree('output', '-b', 'feat/output')
        (wt / 'dist/edited.js').write_text('new')
        (wt / 'dist/deleted.js').unlink()
        self.reap(wt)
        self.assertFalse(wt.exists())
        self.assertEqual(git(self.repo, 'show', '--name-status', '--format=', 'feat/output').split(),
                         ['D', 'dist/deleted.js', 'M', 'dist/edited.js'])

    def test_unignored_secret_is_kept_and_never_committed(self):
        wt = self.worktree('leaky', '-b', 'feat/leaky')
        (wt / 'server.pem').write_text('key')
        self.assertEqual(self.preview(), {'leaky': 'keep'})
        self.reap(wt)
        self.assertTrue((wt / 'server.pem').exists())
        self.assertEqual(git(self.repo, 'rev-parse', 'feat/leaky'), git(self.repo, 'rev-parse', 'main'))

    def test_secret_inside_an_ignored_folder_is_kept(self):
        (self.repo / '.git/info/exclude').write_text('private/\n')
        wt = self.worktree('nested', '-b', 'feat/nested')
        (wt / 'private').mkdir()
        (wt / 'private/.env').write_text('TOKEN=x')
        self.assertEqual(self.preview(), {'nested': 'keep'})

    def test_nested_repository_is_kept(self):
        wt = self.worktree('outer', '-b', 'feat/outer')
        git(wt, 'init', '-q', 'inner')
        (wt / 'inner/work.txt').write_text('unsaved')
        self.assertEqual(self.preview(), {'outer': 'keep'})
        self.reap(wt)
        self.assertTrue((wt / 'inner/work.txt').exists())

    def test_unfinished_merge_is_kept(self):
        wt = self.worktree('merging', '-b', 'feat/merging')
        for where, text in ((wt, 'ours'), (self.repo, 'theirs')):
            (where / 'a.txt').write_text(text)
            git(where, 'commit', '-qam', text)
        before = git(wt, 'rev-parse', 'HEAD')
        with self.assertRaises(subprocess.CalledProcessError):
            git(wt, 'merge', 'main')
        self.assertEqual(self.preview(), {'merging': 'keep'})
        # A stash conflict leaves unmerged files but no MERGE_HEAD.
        Path(git(wt, 'rev-parse', '--absolute-git-dir'), 'MERGE_HEAD').unlink()
        self.assertEqual(self.preview(), {'merging': 'keep'})
        self.reap(wt)
        self.assertEqual(git(self.repo, 'rev-parse', 'feat/merging'), before)

    def test_moved_file_counts_as_recent(self):
        wt = self.worktree('moved', '-b', 'feat/moved')
        os.utime(wt, (FUTURE, FUTURE))
        self.assertEqual(self.preview(), {})

    def test_uppercase_secret_is_kept(self):
        wt = self.worktree('upper', '-b', 'feat/upper')
        (wt / 'cert.PEM').write_text('key')
        self.assertEqual(self.preview(), {'upper': 'keep'})

    def test_git_config_cannot_run_fsmonitor_or_demand_a_signature(self):
        hook = self.base / 'monitor'
        hook.write_text(f'#!/bin/sh\ntouch {self.base}/ran\n')
        hook.chmod(0o700)
        git(self.repo, 'config', 'core.fsmonitor', str(hook))
        git(self.repo, 'config', 'commit.gpgSign', 'true')
        git(self.repo, 'config', 'gpg.program', '/usr/bin/false')
        wt = self.worktree('config', '-b', 'feat/config')
        (wt / 'a.txt').write_text('changed')
        (self.base / 'ran').unlink(missing_ok=True)
        self.assertEqual(self.reap(wt)[0], 0)
        self.assertFalse(wt.exists())
        self.assertFalse((self.base / 'ran').exists())

    def test_failed_open_file_inventory_stops_the_run(self):
        partial = subprocess.CompletedProcess([], 0, 'n/elsewhere\n', '')
        with patch.object(r.subprocess, 'run', return_value=partial) as run:
            with self.assertRaises(RuntimeError):
                real_busy_paths()
        self.assertTrue(run.call_args.kwargs['check'])

    def test_locked_worktree_is_kept_uncommitted(self):
        wt = self.worktree('locked', '-b', 'feat/locked')
        (wt / 'a.txt').write_text('changed')
        git(self.repo, 'worktree', 'lock', str(wt))
        self.assertEqual(self.preview(), {'locked': 'keep'})
        self.reap(wt)
        self.assertEqual(git(self.repo, 'rev-parse', 'feat/locked'), git(self.repo, 'rev-parse', 'main'))

    def test_detached_unreferenced_head_gets_a_branch(self):
        wt = self.worktree('loose', '--detach')
        (wt / 'b.txt').write_text('b')
        git(wt, 'add', 'b.txt')
        git(wt, 'commit', '-q', '-m', 'only here')
        head = git(wt, 'rev-parse', 'HEAD')
        self.assertEqual(self.preview(), {'loose': 'branch+remove'})
        self.reap(wt)
        self.assertEqual(git(self.repo, 'rev-parse', f'wip/cleanup-loose-{head[:7]}'), head)

    def test_detached_referenced_head_needs_no_branch(self):
        wt = self.worktree('plain', '--detach')
        self.assertEqual(self.preview(), {'plain': 'remove'})
        self.reap(wt)
        self.assertNotIn('wip/cleanup-plain', git(self.repo, 'branch', '--list'))

    def test_kept_cases(self):
        secret = self.worktree('secret', '-b', 'feat/secret')
        (secret / '.env').write_text('TOKEN=x')
        busy = self.worktree('busy', '-b', 'feat/busy')
        primary = self.worktree('main-copy', '-b', 'master')
        fresh = self.worktree('fresh', '-b', 'feat/fresh')
        os.utime(fresh / 'a.txt', (FUTURE, FUTURE))
        with patch.object(r, 'busy_paths', return_value=[str(busy / 'a.txt')]):
            self.assertEqual(self.preview(), {'secret': 'keep', 'busy': 'keep', 'main-copy': 'keep'})
            code, out = self.reap(secret, busy, primary, fresh)
        self.assertEqual(code, 0)
        self.assertTrue(all(p.exists() for p in (secret, busy, primary, fresh)))
        self.assertEqual(out.count('keep\t'), 4)

    def test_orphan_whose_repository_is_gone_is_kept(self):
        wt = self.worktree('orphan', '-b', 'feat/orphan')
        (wt / '.git').write_text('gitdir: /nonexistent/.git/worktrees/orphan\n')
        self.assertEqual(self.preview(), {'orphan': 'keep'})
        self.reap(wt)
        self.assertTrue(wt.exists())

    def test_apply_refuses_paths_that_are_not_linked_worktrees(self):
        code, out = self.reap(self.repo, self.base / 'missing')
        self.assertTrue(self.repo.exists())
        self.assertEqual(out.count('not a linked worktree'), 2)


if __name__ == '__main__':
    unittest.main()
