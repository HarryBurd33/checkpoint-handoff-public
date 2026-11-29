import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
INSTALL=Path(__file__).resolve().parents[1]/'install.py'
POWERSHELL = shutil.which('pwsh') or shutil.which('powershell')
class InstallationTests(unittest.TestCase):
    def bootstrap_checkout(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve() / 'Checkout With Spaces'
        (root / 'docs').mkdir(parents=True)
        subprocess.run(['git', '-C', str(root), 'init', '--quiet'], check=True,
                       capture_output=True)
        return root

    @unittest.skipUnless(shutil.which('git'), 'requires Git checkout support')
    def test_git_prefix_distinguishes_checkout_root_and_nested_paths(self):
        root = self.bootstrap_checkout()
        paths = [(root, ''), (root / 'docs', 'docs/')]
        other_case = root.with_name(root.name.lower())
        if other_case.exists():
            paths.append((other_case, ''))
        alias = root.parent / 'checkout alias'
        try:
            alias.symlink_to(root, target_is_directory=True)
        except OSError as exc:
            if os.name != 'nt' or exc.winerror != 1314:
                raise
        else:
            paths.extend([(alias, ''), (alias / 'docs', 'docs/')])
        for requested, expected in paths:
            with self.subTest(requested=requested):
                command = ['git', '-C', str(requested), 'rev-parse', '--show-prefix']
                result = subprocess.run(command, check=True, capture_output=True, text=True)
                self.assertEqual(result.stdout.rstrip('\r\n'), expected)

    @unittest.skipUnless(POWERSHELL and shutil.which('git'), 'requires PowerShell and Git')
    def test_bootstrap_refuses_nested_project_before_setup(self):
        root = self.bootstrap_checkout()
        subprocess.run(['git', '-C', str(root), 'remote', 'add', 'origin',
                        'https://github.com/example/repo.git'], check=True, capture_output=True)
        recorded = root.parent / 'setup-calls.txt'
        env = dict(os.environ, CHECKPOINT_BOOTSTRAP_FILE=str(INSTALL.with_name('bootstrap.ps1')),
                   CHECKPOINT_BOOTSTRAP_LOG=str(recorded))
        harness = """
function gh { $global:LASTEXITCODE = 0 }
function codex { $global:LASTEXITCODE = 0 }
function python {
  [IO.File]::AppendAllText($env:CHECKPOINT_BOOTSTRAP_LOG, $args[1] + [Environment]::NewLine)
  $global:LASTEXITCODE = 0
}
try {
  $bootstrap = [ScriptBlock]::Create([IO.File]::ReadAllText($env:CHECKPOINT_BOOTSTRAP_FILE))
  & $bootstrap -Repository 'example/repo' -Project $env:CHECKPOINT_BOOTSTRAP_PROJECT
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
"""
        command = [POWERSHELL, '-NoProfile', '-NonInteractive', '-Command', harness]
        env['CHECKPOINT_BOOTSTRAP_PROJECT'] = str(root / 'docs')
        rejected = subprocess.run(command, env=env, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn('Project path must be the checkout root', rejected.stderr)
        self.assertFalse(recorded.exists())
        env['CHECKPOINT_BOOTSTRAP_PROJECT'] = str(root)
        subprocess.run(command, env=env, capture_output=True, text=True, timeout=20, check=True)
        self.assertEqual(recorded.read_text().splitlines(), ['status', 'setup'])

    def test_tilde_skill_directory_uses_home_without_shell_expansion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            home = root / 'fixture home'
            home.mkdir()
            env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
            command = [sys.executable, str(INSTALL), '--skills-dir', '~/.agents/skills']
            subprocess.run(command + ['--repair'], cwd=root, env=env, check=True, capture_output=True)
            result = subprocess.run(command + ['--status'], cwd=root, env=env, check=True,
                                    capture_output=True, text=True)
            self.assertTrue(json.loads(result.stdout)['up_to_date'])
            self.assertTrue((home / '.agents/skills/task-checkpoint/SKILL.md').is_file())
            self.assertFalse((root / '~').exists())

    def test_install_preserves_existing_hooks_and_uninstall_restores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);skills=root/'skills';project=root/'project';hooks=project/'.codex/hooks.json'
            hooks.parent.mkdir(parents=True)
            initial=json.dumps({'hooks':{'SessionStart':[{'hooks':[{'type':'command','command':'existing-herdr-session-hook'}]}]}})+'\n'
            hooks.write_text(initial)
            cmd=[sys.executable,str(INSTALL),'--skills-dir',str(skills),'--project',str(project)]
            subprocess.run(cmd,check=True,capture_output=True)
            installed=json.loads(hooks.read_text())
            self.assertEqual(installed['hooks']['SessionStart'][0]['hooks'][0]['command'],'existing-herdr-session-hook')
            self.assertEqual(installed['hooks']['Interrupt'][0]['hooks'][0]['timeout'],3)
            self.assertTrue((skills/'task-checkpoint/.install-receipt.json').exists())
            subprocess.run(cmd+['--uninstall'],check=True,capture_output=True)
            self.assertEqual(hooks.read_text(),initial)
            self.assertFalse((skills/'task-checkpoint').exists())
    def test_modified_install_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills=Path(tmp)/'skills';cmd=[sys.executable,str(INSTALL),'--skills-dir',str(skills)]
            subprocess.run(cmd,check=True,capture_output=True)
            target=skills/'task-checkpoint/SKILL.md';target.write_text(target.read_text()+'\ncustomization\n')
            r=subprocess.run(cmd+['--uninstall'],capture_output=True)
            self.assertEqual(r.returncode,2)
            self.assertIn('customization',target.read_text())
if __name__=='__main__':unittest.main()
