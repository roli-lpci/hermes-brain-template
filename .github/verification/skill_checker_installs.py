"""Fork-only verification of the proposal through the template's installers."""

import ast
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

CHECKER = Path('_System/Scripts/vault/skill_quality_checker.py')


def run(*command: str | Path, capture: bool = False) -> str:
    result = subprocess.run(
        [str(argument) for argument in command],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else None,
        encoding='utf-8',
    )
    return result.stdout or ''


def main() -> None:
    print(f'Host {platform.system()} {platform.machine()}, Python {platform.python_version()}', flush=True)
    with TemporaryDirectory(prefix='hermes-brain-verify-') as temporary:
        destination = Path(temporary) / 'Hermes Brain verification'
        installer_dir = Path('_System/Scripts/Installers')
        if os.name == 'nt':
            command = ('pwsh', '-NoProfile', '-NonInteractive', '-File', installer_dir / 'install.ps1',
                       '-Dest', destination, '-Backend', 'skip', '-Test')
        else:
            command = ('bash', installer_dir / 'install.sh', '--dest', destination, '--backend', 'skip', '--test')
        install_log = run(*command, capture=True)
        for marker in ('Dashboard.md exists', 'Self-test complete.'):
            assert marker in install_log, install_log
        print(install_log, end='')

        checker = destination / CHECKER
        assert checker.read_bytes() == CHECKER.read_bytes()
        assert (destination / 'docs/CONTRIBUTING.md').read_bytes() == Path('docs/CONTRIBUTING.md').read_bytes()
        print('Installer copied the exact reviewed checker and contributor guide.', flush=True)

        environment = Path(temporary) / 'review-environment'
        run(sys.executable, '-m', 'venv', environment)
        python = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        run(python, '-m', 'pip', 'install', '--disable-pip-version-check', 'PyYAML==6.0.4')
        run(python, '-c', 'import importlib.util; assert importlib.util.find_spec("lintlang") is None')
        self_tests = run(python, '-B', checker, '--vault', destination, '--test', capture=True)
        assert '6 passed, 0 failed' in self_tests, self_tests
        print(self_tests, end='')

        vault = Path(temporary) / 'scratch-vault'
        skill = vault / 'valid-skill'
        skill.mkdir(parents=True)
        fixture = next(
            item.value for item in ast.walk(ast.parse(checker.read_text(encoding='utf-8')))
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
            and item.value.startswith('---\nname: valid-skill\n')
        )
        (skill / '__init__.py').write_text('"""Valid skill package."""\n', encoding='utf-8')
        (skill / 'skill_module.py').write_text('def main():\n    pass\n', encoding='utf-8')
        skill_file = skill / 'SKILL.md'
        unbounded = fixture.replace('Exits 0 on success, 1 on test failure.',
                                    'If the lookup fails, keep trying until you succeed.')
        skill_file.write_text(unbounded, encoding='utf-8')
        native_check = (python, '-B', checker, '--vault', vault, '--skill', 'valid-skill')
        assert 'READY: 1 |' in run(*native_check, capture=True)

        run(python, '-m', 'pip', 'install', '--disable-pip-version-check', 'lintlang==0.10.0')
        scanner = python.parent / ('lintlang.exe' if os.name == 'nt' else 'lintlang')
        assert run(scanner, '--version', capture=True).strip() == 'lintlang 0.10.0'
        scan = (scanner, 'scan', '--format', 'json', '--', skill_file)
        before, = json.loads(run(*scan, capture=True))
        assert any(item['code'] == 'H2' for item in before['structural_findings']), before
        skill_file.write_text(unbounded.replace('keep trying until you succeed',
                              'retry at most three times. Stop after the third failure and report the error'),
                              encoding='utf-8')
        assert 'READY: 1 |' in run(*native_check, capture=True)
        after, = json.loads(run(*scan, capture=True))
        assert all(item['code'] != 'H2' for item in after['structural_findings']), after
        print('Native READY on both controls. LintLang found H2 on the unbounded retry and cleared it after the edit.')


if __name__ == '__main__':
    main()
