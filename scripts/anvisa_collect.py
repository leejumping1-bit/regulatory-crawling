"""Run the separate English-reference monitor and safely publish only its data."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from collectors.anvisa import collect, write_json

DIRECTORY = ROOT / 'data/anvisa'
LEDGER = ROOT / 'data/regulations.json'
PUBLISHER = 'ANVISA (Brazil)'


def read_ledger():
    value = json.loads(LEDGER.read_text(encoding='utf-8'))
    if not isinstance(value, list):
        raise ValueError('invalid ledger')
    return value


def rows(ledger):
    return [{k: v for k, v in x.items() if k != 'no'} for x in ledger if x.get('publisher') == PUBLISHER]


def tree(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob('*') if p.is_file()} if path.exists() else {}


def apply_row(ledger, row):
    if row is None:
        return ledger
    indexes = [i for i, item in enumerate(ledger) if item.get('publisher') == PUBLISHER and item.get('doc_no') == row['doc_no']]
    if len(indexes) > 1:
        raise ValueError('duplicate ANVISA document')
    if indexes:
        old = ledger[indexes[0]]
        if old.get('summary') and old.get('summary_source') and not row.get('summary_source'):
            row = {**row, 'summary': old['summary']}
        elif row.get('summary') != old.get('summary'):
            old = {k: v for k, v in old.items() if not k.startswith('summary_')}
        row = {**old, **row, 'no': old['no']}
        ledger[indexes[0]] = row
    else:
        row['no'] = max((x.get('no', 0) for x in ledger), default=0) + 1
        ledger.append(row)
    return ledger


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, text=True, stdout=subprocess.PIPE).stdout


def publish():
    if git('status', '--porcelain', '--untracked-files=all').strip():
        raise RuntimeError('checkout must be clean')
    before_tree, before_rows = tree(DIRECTORY), rows(read_ledger())
    with tempfile.TemporaryDirectory(prefix='anvisa-') as tmp:
        output = Path(tmp) / 'anvisa'
        if DIRECTORY.exists():
            shutil.copytree(DIRECTORY, output)
        result = collect(output)
        changes = tree(output)
        for attempt in range(3):
            git('fetch', 'origin', 'main')
            git('checkout', '--detach', 'FETCH_HEAD')
            if tree(DIRECTORY) != before_tree or rows(read_ledger()) != before_rows:
                raise RuntimeError('ANVISA data changed concurrently; stale result rejected')
            DIRECTORY.mkdir(parents=True, exist_ok=True)
            for name, content in changes.items():
                path = DIRECTORY / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            if result.get('row'):
                write_json(LEDGER, apply_row(read_ledger(), result['row']))
            git('add', '--', 'data/anvisa', 'data/regulations.json')
            if not git('diff', '--cached', '--name-only').strip():
                return
            git('commit', '-m', 'chore: monitor ANVISA English reference [skip ci]')
            if subprocess.run(['git', 'push', 'origin', 'HEAD:main'], cwd=ROOT).returncode == 0:
                if result['status'] == 'error':
                    raise RuntimeError('ANVISA retrieval failed; previous evidence retained')
                return
            print(f'Push rejected; retrying against latest main ({attempt + 1}/3)')
        raise RuntimeError('push failed after three attempts')


def main():
    if sys.argv[1:] == ['--push']:
        publish()
    elif sys.argv[1:] == ['--local']:
        # Stage the entire collection; commit the watermark only after the ledger.
        with tempfile.TemporaryDirectory(prefix='anvisa-local-') as tmp:
            output = Path(tmp) / 'anvisa'
            if DIRECTORY.exists():
                shutil.copytree(DIRECTORY, output)
            result = collect(output)
            # A durable in-progress marker prevents readers seeing a fresh status
            # if any of the following independent replacements is interrupted.
            write_json(DIRECTORY / 'status.json', {'schema_version': 1, 'status': 'error', 'error': 'local publication interrupted or in progress'})
            if result.get('row'):
                write_json(LEDGER, apply_row(read_ledger(), result['row']))
            changes = tree(output)
            for name in sorted(changes, key=lambda n: (2 if n == 'status.json' else 1 if n == 'state.json' else 0, n)):
                path = DIRECTORY / name
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(path.suffix + '.tmp')
                temporary.write_bytes(changes[name])
                temporary.replace(path)
        print(json.dumps(result, ensure_ascii=False))
        if result['status'] == 'error':
            sys.exit(1)
    else:
        raise SystemExit('usage: python scripts/anvisa_collect.py --local|--push')


if __name__ == '__main__':
    main()
