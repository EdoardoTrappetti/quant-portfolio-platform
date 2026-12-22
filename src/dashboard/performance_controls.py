"""Build and run reproducible weight-limit scenarios without changing a baseline report."""

import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cap_command(report,baseline_path,cap,root):
    root=Path(root).resolve(); baseline_path=Path(baseline_path).resolve()
    if not math.isfinite(cap) or not 0<cap<=1:
        raise ValueError('Il limite per ETF deve essere maggiore di zero e al massimo 100%.')
    source=report['source']
    assets=source['fixed_assets']
    if cap*len(assets)<1-1e-10:
        raise ValueError('Il limite richiesto non permette di investire tutto il capitale.')
    paths=report.get('source_paths',{})
    macro=Path(paths.get('vintages',root/'data/processed/expanded_macro/macro_selected_vintages.csv'))
    manifest=Path(paths.get('feature_manifest',root/'data/processed/expanded_macro/macro_feature_manifest.json'))
    market=Path(paths.get('market_provenance',root/'data/processed/real_inputs/market_provenance.json'))
    for path,expected in [(macro,source['macro_sha256']),(manifest,source['manifest_sha256']),
                          (market,source['provenance_sha256'])]:
        if not path.exists() or _sha(path)!=expected:
            raise ValueError('I dati sorgente differiscono dal report: rigenerare esplicitamente il confronto prima di cambiare il limite.')
    provenance=json.loads(market.read_text())
    by_asset={item['asset_id']:item for item in provenance['sources']}
    for asset in assets:
        path=Path(by_asset[asset]['cache'])
        path=path if path.is_absolute() else root/path
        if not path.exists() or _sha(path)!=source['price_cache_sha256'][asset]:
            raise ValueError('Lo storico dei prezzi è cambiato: il limite non viene confrontato su dati diversi.')
    digest=hashlib.sha256((_sha(baseline_path)+'|'+str(float(cap))).encode()).hexdigest()[:12]
    output=baseline_path.with_name(f'{baseline_path.stem}_cap_{round(cap*100)}_{digest}.json')
    calibration=next(row['macro'] for case in report['cases'].values() for row in case.get('calibrations',[])
                     if row['macro']['status']=='ok')
    components=report.get('components',calibration['preprocessing']['pca_components'])
    command=[sys.executable,'-m','src.portfolio.real_data_walk_forward',
        '--end',report['end'][:7],'--months',str(report['months']),
        '--capital',str(report['capital']),'--gamma',str(report['gamma']),
        '--max-weight',str(cap),'--scenario-fee',str(report['scenario']['fixed_fee_per_order']),
        '--scenario-spread-bps',str(report['scenario']['full_bid_ask_spread_bps']),
        '--weight-step',str(report['search']['weight_step']),
        '--training-months',str(report['training_months']),'--components',str(components),
        '--max-stale-months',str(report.get('max_stale_months',3)),
        '--currency',report['currency'],'--vintages',str(macro),'--feature-manifest',str(manifest),
        '--market-provenance',str(market),'--output',str(output)]
    for asset in assets: command.extend(['--asset',asset])
    return command,output


def recalculate_cap(baseline_path,cap,root):
    report=json.loads(Path(baseline_path).read_text())
    command,output=cap_command(report,baseline_path,cap,root)
    try:
        completed=subprocess.run(command,cwd=str(root),capture_output=True,text=True,timeout=240,check=False)
    except subprocess.TimeoutExpired:
        raise ValueError('Il ricalcolo ha superato il tempo previsto; riprova dal terminale.') from None
    if completed.returncode!=0:
        detail=(completed.stderr or completed.stdout).strip()
        raise ValueError(f'Ricalcolo non completato: {detail[-1200:]}')
    result=json.loads(output.read_text())
    if not math.isclose(result['max_weight'],cap) or result['months']!=report['months']:
        raise ValueError('Il risultato del ricalcolo non corrisponde ai parametri richiesti.')
    return output
