"""Plain-language instrument cards, bound to ISIN and official fund documents."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def describe(asset,root=ROOT):
    path=Path(root)/'config/fund_descriptions.json'
    rows=json.loads(path.read_text())['funds'] if path.is_file() else {}
    return {**rows.get(asset['isin'],{'tracks':asset['name'],'summary':'Consulta il KID ufficiale per obiettivo e politica di investimento.',
        'main_risk':'Il valore può diminuire.'}),
        'isin':asset['isin'],'product_type':asset.get('product_type','ETF'),
        'fund_currency':asset.get('fund_currency'),'trading_currency':asset.get('trading_currency'),
        'distribution_policy':asset.get('distribution_policy'),'source':asset.get('source'),
        'currency_note':rows.get(asset['isin'],{}).get('currency_note','La quotazione in euro non elimina il rischio delle valute degli investimenti sottostanti.'),
        'is_personalized_recommendation':False}
