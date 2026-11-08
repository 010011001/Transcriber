#!/usr/bin/env python3
"""Reject private files and literal test credentials without printing values.

Run from any directory. --staged checks the staged blobs, including files forced
past .gitignore. This supplements Gitleaks: weak passwords have low entropy and
are otherwise easily missed by general-purpose API-key detectors.
"""
from __future__ import annotations

import argparse
import ast
from pathlib import Path, PurePosixPath
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ENV_EXAMPLES = {'.env.example', '.env.test.example', '.env.production.example'}
PRIVATE_DIRS = {'e2e_accounts', 'e2e_reports', 'test-results', 'playwright-report'}
TOKEN_PATTERNS = {
    'private key': re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'Groq API key': re.compile(rb'gsk_[A-Za-z0-9]{30,}'),
    'JWT credential': re.compile(rb'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+'),
    'application API key': re.compile(rb'sk_live_[a-f0-9]{64}'),
}
PASSWORD_NAME = re.compile(r'(?:^|_)(?:PASS|PASSWORD|PASSWD|ADMIN_(?:USERNAME|EMAIL))$', re.I)


def private_path(filename: str) -> bool:
    path = PurePosixPath(filename)
    if path.name.startswith('.env') and path.name not in ENV_EXAMPLES:
        return True
    if any(part in PRIVATE_DIRS for part in path.parts):
        return True
    if filename.startswith(('tests/screenshots/', 'tests/artifacts/', 'backups/')):
        return True
    if filename.startswith('tests/secrets/') and path.name not in {'.gitignore', 'README.md'}:
        return True
    return (path.name in {'accounts.json', 'qa_results.json', 'id_rsa', 'id_ed25519', 'cookies.txt', '.npmrc', '.pypirc'}
            or path.name.endswith(('.cookies.txt', '.sql.gz'))
            or path.suffix in {'.pem', '.key', '.p12', '.pfx', '.har', '.sqlite', '.sqlite3', '.db', '.dump'}
            or path.suffix == '.json' and ('credentials' in path.name or path.name.startswith('service-account')))


def password_value(value: object) -> bool:
    return isinstance(value, str) and len(value) >= 4 and '\x1b' not in value


def inspect_file(filename: str, data: bytes) -> list[tuple[int, str]]:
    findings = []
    public_api_address = filename == 'frontend/.env.production' and re.fullmatch(
        rb'\s*VITE_API_URL=https://[A-Za-z0-9.-]+(?::[0-9]+)?/?\s*', data,
    )
    if private_path(filename) and not public_api_address:
        findings.append((1, 'private/generated file must not be tracked'))
    if b'\0' in data[:8192]:
        return findings
    for label, pattern in TOKEN_PATTERNS.items():
        for match in pattern.finditer(data):
            findings.append((data[:match.start()].count(b'\n') + 1, label))
    text = data.decode('utf-8', errors='replace')
    # Unit tests use synthetic credentials; manual tests connect to real accounts.
    if filename.startswith('tests/unit/'):
        return findings
    if filename.endswith('.py'):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return findings
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)]
            pairs = [(names[0], node.value)] if len(names) == 1 else []
            if isinstance(node.value, (ast.Tuple, ast.List)) and len(names) == len(node.value.elts):
                pairs = list(zip(names, node.value.elts))
            for name, value in pairs:
                if PASSWORD_NAME.search(name) and isinstance(value, ast.Constant) and password_value(value.value):
                    findings.append((value.lineno, 'hardcoded account credential; use private environment input'))
                if (PASSWORD_NAME.search(name) and isinstance(value, ast.Call)
                        and len(value.args) >= 2 and isinstance(value.args[1], ast.Constant)
                        and password_value(value.args[1].value)):
                    findings.append((value.lineno, 'hardcoded credential fallback'))
        if filename.startswith(('tests/', 'scripts/')):
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {'login', 'login_user'}:
                    if node.args and isinstance(node.args[-1], ast.Constant) and password_value(node.args[-1].value):
                        findings.append((node.lineno, 'hardcoded login arguments'))
                if isinstance(node, ast.Dict):
                    for key, value in zip(node.keys, node.values):
                        if (isinstance(key, ast.Constant) and key.value == 'password'
                                and isinstance(value, ast.Constant) and password_value(value.value)
                                and not re.search('wrong|invalid', value.value, re.I)):
                            findings.append((value.lineno, 'hardcoded account password in request/fixture'))
    elif filename.endswith(('.js', '.cjs', '.mjs', '.ts')):
        literal = re.compile(r'''(?:const|let)\s+([A-Za-z0-9_]+)\s*=\s*(?:process\.env\.[A-Z0-9_]+\s*\|\|\s*)?(["'])([^"'\n]{4,})\2''')
        for match in literal.finditer(text):
            if PASSWORD_NAME.search(match.group(1)):
                findings.append((text[:match.start()].count('\n') + 1, 'hardcoded account credential; use private environment input'))
        login = re.compile(r'''\blogin\([^,\n]+,\s*(["'])[^"'\n]+\1\s*,\s*(["'])[^"'\n]{4,}\2''')
        for match in login.finditer(text):
            findings.append((text[:match.start()].count('\n') + 1, 'hardcoded login arguments'))
    return sorted(set(findings))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--staged', action='store_true')
    args = parser.parse_args()
    names = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '-z']).decode().strip('\0').split('\0')
    found = []
    for name in filter(None, names):
        if args.staged:
            data = subprocess.check_output(['git', '-C', str(ROOT), 'show', ':' + name])
        else:
            path = ROOT / name
            if not path.is_file():
                continue
            data = path.read_bytes()
        found.extend((name, line, reason) for line, reason in inspect_file(name, data))
    for name, line, reason in found:
        print(f'{name}:{line}: {reason}')
    print(f'Secret guard: {len(names)} tracked files checked; {len(found)} findings. Values are never printed.')
    return bool(found)


if __name__ == '__main__':
    raise SystemExit(main())
