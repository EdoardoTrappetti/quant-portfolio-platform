"""Restore portable source paths on Community Cloud without fabricating freshness."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from .cloud_bundle import PLACEHOLDER, rebase

ROOT = Path(__file__).resolve().parents[2]


def initialize(root=ROOT):
    root = Path(root).resolve()
    manifest_path = root / 'cloud_manifest.json'
    if not manifest_path.is_file():
        raise ValueError('Usare una copia prodotta da cloud_bundle, non il repository locale')
    manifest = json.loads(manifest_path.read_text())
    runtime = root / '.cloud_runtime'
    runtime.mkdir(exist_ok=True, mode=0o700)
    marker = runtime / 'seed.sha256'
    fingerprint = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if not marker.is_file() or marker.read_text() != fingerprint:
        # A warm Git update keeps JSON paths and database metadata modified by
        # the previous runtime. On a new deployment, recover only those seeded
        # data/config files from the exact committed bytes declared by the manifest.
        # Never accept a mismatched source file or recover an uninitialized bundle.
        restored = []
        warm_update = marker.is_file()
        # Validate all sources before restoring files or changing any path metadata.
        for name, info in manifest['files'].items():
            path = root / name
            if path.resolve().is_relative_to(root) is False:
                raise ValueError('Percorso cloud non valido')
            if hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256']:
                raw = None
                relative = Path(name)
                mutable_seed = relative.parts[0] in ('config', 'data') and path.suffix in ('.json', '.sqlite')
                if warm_update and mutable_seed:
                    try:
                        result = subprocess.run(['git', 'show', 'HEAD:' + name], cwd=root,
                            capture_output=True, timeout=10, check=True)
                        if hashlib.sha256(result.stdout).hexdigest() == info['sha256']:
                            raw = result.stdout
                    except (OSError, subprocess.SubprocessError):
                        pass
                if raw is None:
                    raise ValueError('Copia cloud modificata: ' + name)
                restored.append((path, raw))
        for path, raw in restored:
            path.write_bytes(raw)
        for name, info in manifest['files'].items():
            path = root / name
            if path.suffix == '.json':
                value = json.loads(path.read_text())
                portable = rebase(value, PLACEHOLDER, str(root))
                if portable != value:
                    path.write_text(json.dumps(portable, ensure_ascii=False, indent=2) + '\n')
            # A checkout date is not a new observation/publication/retrieval date.
            os.utime(path, (info['mtime'], info['mtime']))
        marker.write_text(fingerprint)
    return root


def ensure_market_environment(root=ROOT):
    root = Path(root)
    directory = root / '.cloud_runtime/market'
    python = directory / 'bin/python'
    stamp = directory / 'requirements.sha256'
    requirements = root / 'requirements-cloud-market.txt'
    expected = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if stamp.is_file() and python.is_file() and stamp.read_text() == expected:
        return python
    subprocess.run([sys.executable, '-m', 'venv', str(directory)], check=True)
    subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check',
                    '-r', str(requirements)], check=True)
    stamp.write_text(expected)
    return python


def refresh_gate(root=ROOT):
    from .frontend_readiness import build
    from datetime import datetime, timezone
    root = Path(root)
    config = json.loads((root / 'config/investment_workflow_frontend.json').read_text())
    # Broker acquisition is scheduled independently. A public-source outage must
    # never prevent the whole dashboard from starting. Per-plan freshness is enforced.
    # Revalidate existing evidence; never change source observation dates or costs.
    return build(root)
