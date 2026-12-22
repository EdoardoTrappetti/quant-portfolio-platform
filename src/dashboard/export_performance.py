"""Export daily wealth and drawdown charts for the explicit real-price research scenario."""
import argparse
from datetime import date
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
LABELS={'rolling_independent':'Mobile · classico','rolling_markov':'Mobile · Markov',
        'expanding_independent':'Espansiva · classico','expanding_markov':'Espansiva · Markov',
        'equal_weight_periodic':'Equiponderato periodico','equal_weight_buy_and_hold':'Equiponderato buy & hold',
        'initial_mix_buy_and_hold':'Mix iniziale buy & hold'}


def export(path,output):
    r=json.loads(Path(path).read_text()); groups=[]
    for name,case in r['cases'].items():
        values=np.array([row['value'] for row in case['daily']])
        found=next((group for group in groups if np.allclose(group['values'],values,atol=1e-8,rtol=0)),None)
        if found is not None: found['names'].append(name)
        else: groups.append({'names':[name],'values':values,'dates':[date.fromisoformat(row['date']) for row in case['daily']]})
    colors=['#087F77','#71899A','#233E58','#BB8158','#706C9A','#7B9194','#A76658']
    fig,axes=plt.subplots(2,1,figsize=(12,8),height_ratios=[2,1],sharex=True)
    fig.patch.set_facecolor('#F7FAFB')
    for ax in axes:
        ax.set_facecolor('#F7FAFB'); ax.grid(axis='y',color='#DDE6EA',linewidth=.7)
        ax.tick_params(length=0,labelcolor='#607584')
        for spine in ax.spines.values(): spine.set_visible(False)
    for group,color in zip(groups,colors):
        names=group['names']; values=group['values']
        label=(f'Macro · {len(names)} varianti coincidenti' if len(names)>1 else LABELS.get(names[0],names[0]))
        axes[0].plot(group['dates'],values,label=label,color=color,lw=2)
        peak=np.maximum.accumulate(np.r_[r['capital'],values])[1:]
        axes[1].plot(group['dates'],values/peak-1,color=color,lw=1.4)
    axes[0].set_ylabel('Patrimonio simulato (€)',color='#193447')
    axes[1].set_ylabel('Drawdown',color='#193447'); axes[1].yaxis.set_major_formatter(PercentFormatter(1))
    axes[0].legend(frameon=False,loc='upper left',fontsize=9)
    fig.suptitle('Tre anni sui dati reali' if r['months']==36 else f"{r['months']} mesi sui dati reali",x=.09,ha='left',fontsize=20,color='#193447',fontweight='bold')
    fig.text(.09,.91,f"{r['first_execution']} → {r['final_valuation']} · Capitale {r['capital']:,.0f} EUR",fontsize=11,color='#607584')
    fig.text(.09,.035,f"Scenario: {r['scenario']['fixed_fee_per_order']:g} €/ordine e spread {r['scenario']['full_bid_ask_spread_bps']:g} bps · Quote continue · Long only · Liquidità zero\n"
             'Costi ipotetici, prezzi osservati. Risultati nominali di ricerca; non ordini eseguibili né prova finale fuori campione.',fontsize=9,color='#607584',linespacing=1.7)
    fig.subplots_adjust(top=.85,bottom=.15,left=.09,right=.96,hspace=.12)
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    paths=[]
    for suffix in ('png','svg'):
        target=output/f'performance_3y.{suffix}';fig.savefig(target,dpi=170,facecolor=fig.get_facecolor());paths.append(target)
    plt.close(fig)
    return paths


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,default=ROOT/'data/processed/real_backtest/walk_forward_3y.json')
    p.add_argument('--output-dir',type=Path,default=ROOT/'data/processed/real_backtest')
    a=p.parse_args()
    for path in export(a.report,a.output_dir): print(path)


if __name__=='__main__': main()
