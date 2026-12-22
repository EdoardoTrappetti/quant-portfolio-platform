"""Export decision-local out-of-sample probability figures without refitting models."""

import argparse
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

from .regime_data import DEFAULT_REPORT, ROOT, METHODS, WINDOWS, load_dashboard, month_label, percent, snapshot

CLASSIC='#2D4962'
MARKOV='#087F77'


def export(report,output,month=None):
    data=load_dashboard(report)
    month=month or data['first_oos_month']
    windows=[window for window in WINDOWS if any(key[0]==window for key in data['cases'])]
    if not windows:
        raise ValueError('No windows to plot')
    fig,axes=plt.subplots(2,len(windows),figsize=(7*len(windows),9.2),squeeze=False)
    fig.patch.set_facecolor('#F7FAFB')
    fig.suptitle('Probabilità dei regimi · '+month_label(month),x=.06,ha='left',fontsize=21,color='#193447',fontweight='bold')
    fig.text(.06,.916,'Primo mese fuori campione del report' if month==data['first_oos_month'] else 'Decisione fuori campione del report',fontsize=11,color='#607584')
    for column,window in enumerate(windows):
        view=snapshot(data,window,month)
        ax=axes[0,column]
        ax.set_title(WINDOWS[window]+' · alla decisione',loc='left',fontsize=13,pad=17)
        valid={key:record for key,record in view['methods'].items() if record and record['status']=='ok'}
        if len(valid)==2 and not view['aligned']:
            plt.close(fig)
            raise ValueError('State identities differ: use the dashboard for separate distributions')
        if valid:
            count=len(next(iter(valid.values()))['probabilities'])
            x=list(range(count))
            for method,(offset,color) in zip(METHODS,[(-.19,CLASSIC),(.19,MARKOV)]):
                record=valid.get(method)
                if not record:
                    continue
                bars=ax.bar([i+offset for i in x],record['probabilities'],width=.34,color=color,label=METHODS[method],zorder=3)
                for i,bar in enumerate(bars):
                    value=record['probabilities'][i]
                    ax.annotate(percent(value),(bar.get_x()+bar.get_width()/2,value),
                        xytext=(0,8 if method=='independent' else 24),textcoords='offset points',
                        ha='center',fontsize=8.5,color=color)
            ax.set_xticks(x,[f'Regime {i+1}' for i in x])
            ax.legend(loc='upper right',frameon=False,fontsize=10)
            reference=next(iter(valid.values()))
            ax.text(0,-.18,f"Informazioni prima del {reference['cutoff']} · segnale {reference['signal_month']}",
                    transform=ax.transAxes,fontsize=9,color='#607584')
        else:
            ax.text(.5,.5,'Segnale non disponibile',ha='center',transform=ax.transAxes,color='#607584')
        ax=axes[1,column]
        forecast=view['forecast']
        if forecast:
            ax.set_title(WINDOWS[window]+' · previsione Markov per '+month_label(forecast[0]['probability_month']),
                         loc='left',fontsize=12,pad=17)
            bars=ax.bar(list(range(len(forecast))),[row['probability'] for row in forecast],color=MARKOV,width=.5,zorder=3)
            ax.set_xticks(list(range(len(forecast))),[row['state'] for row in forecast])
            for bar,row in zip(bars,forecast):
                ax.annotate(row['label'],(bar.get_x()+bar.get_width()/2,row['probability']),
                            xytext=(0,8),textcoords='offset points',ha='center',fontsize=10,color=MARKOV)
        else:
            ax.set_title(WINDOWS[window]+' · previsione successiva',loc='left')
            ax.text(.5,.5,'Previsione non disponibile',ha='center',transform=ax.transAxes,color='#607584')
    for ax in axes.flat:
        ax.set_facecolor('#F7FAFB')
        ax.set_ylim(0,1.17)
        ax.set_yticks([0,.25,.5,.75,1])
        ax.yaxis.set_major_formatter(PercentFormatter(1,decimals=0))
        ax.grid(axis='y',color='#DDE6EA',linewidth=.7,zorder=0)
        ax.tick_params(axis='both',length=0,labelsize=10,labelcolor='#607584',pad=8)
        for spine in ax.spines.values(): spine.set_visible(False)
    fig.text(.06,.035,'Stati locali a ogni modello: gli indici non identificano gli stessi regimi tra finestre o mesi.\n'
             'Probabilità del modello, non allocazioni. Fonte: '+data['source_name']+' · '+data['source_sha256'][:12],
             fontsize=9,color='#607584',linespacing=1.7)
    fig.subplots_adjust(left=.065,right=.96,top=.85,bottom=.14,hspace=.62,wspace=.24)
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    paths=[]
    for suffix in ('png','svg'):
        path=output/f'probabilita_regimi_{month}.{suffix}'
        fig.savefig(path,dpi=170,facecolor=fig.get_facecolor())
        paths.append(path)
    plt.close(fig)
    return paths


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=DEFAULT_REPORT)
    parser.add_argument('--month')
    parser.add_argument('--output-dir',type=Path,default=ROOT/'data/processed/regime_charts')
    args=parser.parse_args()
    try:
        for path in export(args.report,args.output_dir,args.month): print(path)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.exit(2,f'Cannot export regime probabilities: {exc}\n')


if __name__=='__main__': main()
