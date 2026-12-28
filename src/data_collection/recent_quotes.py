"""Recent completed-session closes for sizing, separate from monthly model history."""
import argparse
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

from .etf_universe_pipeline import asset_id, digest, inspect_rows, load_catalog
from .operational_market_refresh import clean_payload, complete_tail
from .openbb_market_collector import fetch_bars


def prices_for(ids, payload, as_of):
    """Use a common observed close strictly before the request date; no filling."""
    retrieved = datetime.fromisoformat(payload['retrieved_at'])
    if retrieved.tzinfo is None or retrieved.astimezone(ZoneInfo('Europe/Rome')).date() != as_of or date.fromisoformat(payload['as_of']) != as_of:
        raise ValueError('Quote acquisition is not from the request day')
    maps = {}
    for ident in ids:
        rows = payload['assets'][ident]['bars']
        days = [date.fromisoformat(str(r['date'])[:10]) for r in rows]
        if days != sorted(set(days)):
            raise ValueError('Duplicate or unordered quote sessions')
        values = {}
        for day, row in zip(days, rows):
            if day >= as_of:
                raise ValueError('Unfinished or future quote session')
            value = row['close']
            if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0:
                raise ValueError('Invalid recent close')
            values[day] = float(value)
        maps[ident] = values
    common = set.intersection(*(set(values) for values in maps.values()))
    if not common or not 0 < (as_of - max(common)).days <= 7:
        raise ValueError('No fresh common completed close')
    day = max(common)
    return day, [maps[ident][day] for ident in ids]


def collect(catalog_path, ids, as_of, fetcher=fetch_bars):
    catalog = load_catalog(catalog_path)
    assets = {asset_id(a): a for a in catalog['assets'] if a.get('enabled', True)}
    if not ids or len(ids) != len(set(ids)) or set(ids) - set(assets):
        raise ValueError('Unsupported quote selection')
    result = {'schema_version': 1, 'as_of': str(as_of),
        'retrieved_at': datetime.now(timezone.utc).isoformat(), 'catalog_sha256': digest(catalog_path),
        'source': 'OpenBB openbb-yfinance; completed daily closes, not executable bid/ask', 'assets': {}}
    start = as_of - timedelta(days=21)
    for ident in ids:
        asset = assets[ident]
        if asset['trading_currency'] != 'EUR':
            raise ValueError('Recent quote FX is not supported')
        raw = clean_payload(fetcher(asset['provider_symbol'], str(start), str(as_of)))
        rows, omitted = complete_tail(raw)
        bars, audit = inspect_rows(rows, start, as_of, max_gap_weekdays=5,
                                   max_daily_move=.25, max_flat_run=20)
        if audit['issues']:
            raise ValueError('Recent quote history requires review: ' + asset['ticker'])
        result['assets'][ident] = {'symbol': asset['provider_symbol'], 'currency': 'EUR',
            'bars': [{'date': str(day), 'close': row['close']} for day, row in bars.items()],
            'raw_sha256': hashlib.sha256(json.dumps(raw, sort_keys=True, allow_nan=False).encode()).hexdigest(),
            'omitted_unfinished_tail': [str(r['date']) for r in omitted], 'audit': audit}
    prices_for(ids, result, as_of)
    return result


def obtain(root, catalog_path, ids, as_of, *, executor=None):
    root = Path(root)
    config = json.loads((root / 'config/frontend_update.json').read_text())
    python = Path(config['market_python'])
    if not python.is_absolute():
        python = root / python
    if not python.is_file():
        raise ValueError('Recent quote provider environment is not ready')
    ids = sorted(set(ids))
    identity = hashlib.sha256(json.dumps([digest(catalog_path), str(as_of), ids]).encode()).hexdigest()
    folder = root / 'data/processed/recent_quotes' / str(as_of)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (identity + '.json')
    with (folder / (identity + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not target.is_file():
            command = [str(python), '-m', 'src.data_collection.recent_quotes', '--catalog',
                str(catalog_path), '--as-of', str(as_of), '--output', str(target)]
            for ident in ids:
                command += ['--asset', ident]
            result = (executor or subprocess.run)(command, cwd=root, capture_output=True,
                text=True, timeout=180, check=False)
            if result.returncode:
                raise ValueError('Recent prices unavailable or not verified; no stale quote fallback')
        payload = json.loads(target.read_text())
        if payload['catalog_sha256'] != digest(catalog_path) or set(payload['assets']) != set(ids):
            raise ValueError('Recent quote request identity mismatch')
        prices_for(ids, payload, as_of)
    return payload, {'path': str(target.resolve()), 'sha256': digest(target)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--asset', action='append', required=True)
    parser.add_argument('--as-of', type=date.fromisoformat, default=datetime.now(ZoneInfo('Europe/Rome')).date())
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.as_of != datetime.now(ZoneInfo('Europe/Rome')).date():
            raise ValueError('Recent acquisition is only for today')
        result = collect(args.catalog, args.asset, args.as_of)
        temporary = args.output.with_suffix('.tmp')
        temporary.write_text(json.dumps(result, allow_nan=False))
        temporary.replace(args.output)
        print('Recent completed-session quotes acquired and verified')
        return 0
    except Exception:
        print('Recent quote acquisition failed; no replacement was published', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
