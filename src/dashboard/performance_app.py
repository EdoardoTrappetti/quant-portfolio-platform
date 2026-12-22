"""Inspect the real-close research walk-forward; no live allocation or broker execution."""

import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))

import altair as alt
import pandas as pd
import streamlit as st

from src.dashboard.performance_controls import recalculate_cap

LABELS={'rolling_independent':'Mobile · classico','rolling_markov':'Mobile · Markov',
        'expanding_independent':'Espansiva · classico','expanding_markov':'Espansiva · Markov',
        'equal_weight_periodic':'Equiponderato periodico','equal_weight_buy_and_hold':'Equiponderato buy & hold',
        'initial_mix_buy_and_hold':'Mix iniziale buy & hold'}

st.set_page_config(page_title='Statistiche avanzate · Quant Portfolio',page_icon='📈',layout='wide')
baseline_path=Path(os.environ.get('REAL_BACKTEST_REPORT',str(ROOT/'data/processed/real_backtest/walk_forward_3y.json')))
if st.session_state.get('baseline_report_path')!=str(baseline_path):
    st.session_state['baseline_report_path']=str(baseline_path)
    st.session_state['active_report_path']=str(baseline_path)
path=Path(st.session_state['active_report_path'])
try:
    baseline_report=json.loads(baseline_path.read_text())
    report=json.loads(path.read_text())
except (OSError,ValueError) as exc:
    st.error(f'Report non disponibile: {exc}'); st.stop()
st.title('Statistiche avanzate')
st.caption('Approfondimento facoltativo · '+('Tre anni sui dati reali' if report['months']==36 else f"{report['months']} mesi sui dati reali"))
with st.container(border=True):
    limit,action=st.columns([1.3,1],vertical_alignment='center')
    with limit:
        st.write(f"**Limite attuale per ETF: {report['max_weight']:.0%}**" if report['max_weight']<1 else '**Nessun limite aggiuntivo per ETF**')
        st.caption('Portafoglio sempre long only e interamente investito. Senza limite è ammesso fino al 100% in un solo ETF.')
    with action:
        if report['max_weight']<1:
            if st.button('Rimuovi limite per ETF',icon=':material/lock_open:',key='remove_etf_cap',width='stretch'):
                try:
                    with st.spinner('Ricalcolo dei pesi e delle statistiche senza il limite per ETF…'):
                        updated=recalculate_cap(baseline_path,1.0,ROOT)
                    st.session_state['active_report_path']=str(updated)
                    st.rerun()
                except (OSError,ValueError,KeyError,StopIteration) as exc:
                    st.error(str(exc))
        else:
            original_cap=baseline_report['max_weight']
            if original_cap<1:
                if st.button(f'Ripristina limite del {original_cap:.0%}',icon=':material/lock:',key='restore_etf_cap',width='stretch'):
                    st.session_state['active_report_path']=str(baseline_path)
                    st.rerun()
st.caption('Obiettivo di questo backtest: equilibrio rendimento atteso, rischio e costi. Lo Sharpe è una statistica, non l’obiettivo ottimizzato qui.')
st.caption('PREZZI OSSERVATI · COSTI IPOTETICI · QUOTE CONTINUE · RISULTATI NOMINALI IN EUR')
st.write(f"Dal {report['first_execution']} al {report['final_valuation']}. "
         f"Ogni mese le nuove osservazioni disponibili entrano nel campione; "
         f"la finestra mobile scorre, quella espansiva cresce.")
a,b,c=st.columns(3)
a.metric('Mesi di investimento',report['months'])
b.metric('Capitale iniziale',f"{report['capital']:,.0f} {report['currency']}")
c.metric('Scenario di costo',f"{report['scenario']['fixed_fee_per_order']:g} €/ordine",
         help=f"Spread bid/ask totale ipotizzato: {report['scenario']['full_bid_ask_spread_bps']:g} bps. "
              'Le quote sono continue: non è una verifica di eseguibilità di un broker.')
rows=[]
for name,case in report['cases'].items():
    rows.append({'Portafoglio':LABELS.get(name,name),'Rendimento totale %':100*case['total_net_return'],
                 'CAGR %':100*case['annualized_net_return'],'Volatilità annua %':100*case['annualized_volatility_daily'],
                 'Drawdown massimo %':100*case['maximum_drawdown_daily'],
                 'Costi simulati €':case['trading_cost'],'Ordini':case['order_count']})
st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch',
             column_config={name:st.column_config.NumberColumn(format='%.2f') for name in rows[0] if name not in ('Portafoglio','Ordini')})
st.caption('Rendimenti al netto dei costi di negoziazione simulati; spese correnti ETF già nei prezzi. '
           'Volatilità e drawdown della tabella sono calcolati sui NAV giornalieri.')
selected=st.multiselect('Portafogli da confrontare',list(report['cases']),default=list(report['cases']),
                       format_func=lambda name:LABELS.get(name,name))
curve=[]
for name in selected:
    for row in report['cases'][name]['daily']:
        curve.append({'Data':row['date'],'Portafoglio':LABELS.get(name,name),
                      'Valore':row['value'],'Rendimento cumulato':row['value']/report['capital']-1})
if curve:
    frame=pd.DataFrame(curve)
    chart=alt.Chart(frame).mark_line(strokeWidth=2).encode(
        x=alt.X('Data:T',title=None),y=alt.Y('Valore:Q',title='Patrimonio simulato (€)',scale=alt.Scale(zero=False)),
        color=alt.Color('Portafoglio:N',legend=alt.Legend(orient='bottom',columns=2)),
        tooltip=['Data:T','Portafoglio:N',alt.Tooltip('Valore:Q',format='.2f'),
                 alt.Tooltip('Rendimento cumulato:Q',format='.2%')]).properties(height=370)
    st.altair_chart(chart,width='stretch')
st.caption('Curve sovrapposte indicano risultati coincidenti: stime macro differenti possono portare agli stessi pesi e ordini. '
           'I benchmark buy & hold possono derivare oltre i limiti di peso dopo l’investimento iniziale.')
name=st.selectbox('Dettaglio del portafoglio',list(report['cases']),format_func=lambda name:LABELS.get(name,name))
case=report['cases'][name]
st.subheader('Le tre finestre annuali')
annual=pd.DataFrame(case['annual_periods'])
if not annual.empty:
    annual=annual[['start','end','months','total_net_return','annualized_volatility','maximum_drawdown_monthly']].copy()
    for column in ['total_net_return','annualized_volatility','maximum_drawdown_monthly']: annual[column]*=100
    annual=annual.rename(columns={'start':'Inizio','end':'Fine','months':'Mesi','total_net_return':'Rendimento %',
        'annualized_volatility':'Volatilità da mesi %','maximum_drawdown_monthly':'Drawdown mensile %'})
    st.dataframe(annual,hide_index=True,width='stretch')
if case['calibrations']:
    st.subheader('Come si aggiorna il campione')
    audit=[]
    for item,decision in zip(case['calibrations'],case['decisions']):
        macro,estimates=item['macro'],item['estimates']
        audit.append({'Decisione':item['decision_date'],'Dati prima del':item['signal_cutoff'],
            'Inizio training macro':macro.get('history_observation_start'),'Fine training macro':macro.get('history_observation_end'),
            'Mesi macro':macro.get('history_observations'),'Mesi ETF':estimates.get('observations'),
            'Ultimo rendimento in sample':item['latest_training_return_month'],
            'Modello disponibile':decision['model_available'],'Azione':decision['decision'],'Motivo':decision['reason']})
    st.dataframe(pd.DataFrame(audit),hide_index=True,width='stretch')
    st.caption('Nei mesi senza stime nuove le posizioni vengono mantenute; il periodo resta incluso nella performance. '
               'Un eventuale ripristino del limite di peso viene indicato separatamente.')
with st.expander('Ipotesi e limiti della ricerca'):
    for value in report['limitations']: st.write('• '+value)
    st.write('Ricerca su griglia dei pesi: il massimo continuo non è garantito. '
             'La performance esterna non viene usata per scegliere il modello.')
summary=path.with_name(path.stem+'_summary.csv')
if summary.exists():
    st.download_button('Scarica le statistiche',summary.read_bytes(),file_name=summary.name,mime='text/csv')
