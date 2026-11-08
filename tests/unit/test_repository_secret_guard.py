"""Prevent forced environment files and weak test passwords escaping into Git."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/check_repository_secrets.py'
spec = importlib.util.spec_from_file_location('repository_secret_guard', SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def test_private_environment_and_generated_evidence_are_rejected():
    for name in ['.env', 'frontend/.env.production', '.env.test',
                 'tests/secrets/session.json', 'tests/screenshots/session.png',
                 'frontend/tests/e2e_reports/result.json', 'deploy.pem',
                 'youtube.cookies.txt', '.npmrc', 'browser.har', 'credentials.json']:
        assert guard.inspect_file(name, b'')


def test_examples_and_runtime_environment_lookups_are_allowed():
    assert not guard.inspect_file('.env.test.example', b'TEST_PASSWORD=\n')
    assert not guard.inspect_file('scripts/smoke.py', b'PASSWORD = os.environ["TEST_PASSWORD"]\n')
    assert not guard.inspect_file('tests/manual.cjs', b"const PASSWORD = credential('TEST_PASSWORD');\n")


def test_public_frontend_address_is_allowed_but_additional_values_are_rejected():
    public = b'VITE_API_URL=https://api.example.com\n'
    assert not guard.inspect_file('frontend/.env.production', public)
    assert guard.inspect_file('frontend/.env.production', public + b'VITE_API_KEY=private-value\n')
    assert guard.inspect_file('frontend/.env.production', b'VITE_API_URL=https://user:pass@api.example.com\n')


def test_low_entropy_passwords_are_detected_without_printing_them():
    value = 'shared' + '-weak-password'
    for name, source in [
        ('scripts/smoke.py', f'OWNER_PASS = {value!r}\n'),
        ('tests/manual.cjs', f'const USER1_PASSWORD = {value!r};\n'),
        ('tests/manual.js', f"login(page, 'tester@example.com', {value!r});\n"),
        ('scripts/smoke.py', f"accounts = [{{'password': {value!r}}}]\n"),
        ('app/config.py', f"ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', {value!r})\n"),
        ('app/config.py', f"ADMIN_PASSWORD: str = os.getenv('ADMIN_PASSWORD', {value!r})\n"),
        ('frontend/tests/login.ts', f"const PASSWORD = process.env.TEST_PASSWORD || {value!r};\n"),
        ('frontend/src/admin.ts', "const ADMIN_EMAIL = 'operator@example.com';\n"),
    ]:
        findings = guard.inspect_file(name, source.encode())
        assert findings
        assert value not in repr(findings)


def test_status_colours_and_synthetic_unit_credentials_are_allowed():
    assert not guard.inspect_file('scripts/smoke.py', b'PASS = "\\033[92mPASS\\033[0m"\n')
    assert not guard.inspect_file('tests/unit/test_auth.py', b'PASSWORD = "synthetic-unit-input"\n')


def test_provider_keys_are_detected_even_outside_test_scripts():
    value = 'gsk_' + 'A' * 40
    assert guard.inspect_file('frontend/src/config.ts', f'export default "{value}"'.encode())


def test_staged_check_reads_index_and_rejects_forced_ignored_files(tmp_path):
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    shutil.copyfile(SCRIPT, scripts / SCRIPT.name)
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    (tmp_path / '.gitignore').write_text('.env\n')
    env_file = tmp_path / '.env'
    env_file.write_text('SECRET=private-runtime-value\n')
    subprocess.run(['git', '-C', str(tmp_path), 'add', '-f', '.env'], check=True)
    env_file.write_text('')  # A clean worktree must not conceal the staged secret.
    result = subprocess.run([sys.executable, str(scripts / SCRIPT.name), '--staged'],
                            capture_output=True, text=True)
    assert result.returncode == 1
    assert '.env:1:' in result.stdout
    assert 'private-runtime-value' not in result.stdout
