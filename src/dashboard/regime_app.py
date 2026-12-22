"""Streamlit entry point: inspect real out-of-sample regime probabilities."""

import os
from pathlib import Path
import sys

# streamlit run executes this file as a script; resolve imports independently of cwd.
ROOT=Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

import pandas as pd
import streamlit as st

from src.dashboard.regime_data import DEFAULT_REPORT, METHODS, WINDOWS, load_dashboard, month_label, percent, snapshot, timeline
from src.dashboard.regime_charts import probability_chart, transition_chart, history_chart

st.set_page_config(page_title='Regimi macro · Quant Portfolio',page_icon='◌',layout='wide')
st.html('''<style>
[data-testid="stAppViewContainer"] {background:#F7FAFB;color:#193447;}
[data-testid="stHeader"] {background:rgba(247,250,251,.95);}
.block-container {max-width:1320px;padding-top:4.7rem;padding-bottom:3rem;}
h1,h2,h3 {letter-spacing:-.035em;color:#193447;}
[data-testid="stMetricValue"] {font-size:1.65rem;color:#193447;}
[data-testid="stMetricLabel"] {color:#607584;}
[data-testid="stVerticalBlockBorderWrapper"] {border-radius:16px;}
[data-testid="stExpander"] {background:transparent;}
</style>''')


@st.cache_data(show_spinner=False)
def read_report(path,modified,size):
    return load_dashboard(path)


def back_to_first():
    st.session_state['decision_month']=st.session_state['first_oos_month']


def availability_text(record):
    if not record:
        return 'Metodo assente dal report'
    if record['reason']=='Latest complete macro signal is stale':
        return 'L’ultimo mese macro completo supera la soglia di anzianità prevista.'
    return record['reason']


def main():
    path=Path(os.environ.get('REGIME_REPORT',str(DEFAULT_REPORT))).expanduser()
    try:
        metadata=path.stat()
        data=read_report(str(path),metadata.st_mtime_ns,metadata.st_size)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        st.title('Il quadro macroeconomico')
        st.error(f'Impossibile leggere il report delle probabilità: {exc}')
        st.code('.venv/bin/python -m src.models.regime_window_comparison --help',language='bash')
        st.stop()
    st.caption('QUANT PORTFOLIO  /  OSSERVATORIO MACRO')
    st.title('Il quadro macroeconomico')
    st.write('Esplora le probabilità dei regimi prima della decisione d’investimento.')
    st.caption('Ricostruzione storica mensile sui dati disponibili al momento della decisione. Le barre rappresentano probabilità, non pesi del portafoglio.')
    st.session_state['first_oos_month']=data['first_oos_month']
    windows=[window for window in WINDOWS if any(key[0]==window for key in data['cases'])]
    if not windows:
        st.error('Il report non contiene finestre utilizzabili.'); st.stop()
    c1,c2,c3=st.columns([1.15,1.15,.85],vertical_alignment='bottom')
    with c1:
        window=st.selectbox('Finestra di osservazione',windows,key='window',
                           format_func=lambda value:'Mobile · finestra fissa' if value=='rolling' else 'Espansiva · tutto lo storico')
    with c2:
        if st.session_state.get('decision_month') not in data['months']:
            st.session_state['decision_month']=data['first_oos_month']
        month=st.selectbox('Mese fuori campione',data['months'],key='decision_month',format_func=month_label)
    with c3:
        st.button('Torna al primo mese',on_click=back_to_first,width='stretch')
    view=snapshot(data,window,month)
    title='Primo mese fuori campione' if view['is_first_oos'] else 'Decisione fuori campione'
    st.subheader(f'{title} · {month_label(month)}')
    methods=view['methods']
    valid={key:record for key,record in methods.items() if record and record['status']=='ok'}
    if not valid:
        st.info('Probabilità non disponibili per questo mese. '+availability_text(next((r for r in methods.values() if r),None)))
    else:
        reference=next(iter(valid.values()))
        cards=st.columns([1,1,1.3])
        for column,method in zip(cards[:2],METHODS):
            record=methods[method]
            with column:
                with st.container(border=True):
                    if record and record['status']=='ok':
                        index=max(range(len(record['probabilities'])),key=record['probabilities'].__getitem__)
                        st.metric(METHODS[method],percent(record['probabilities'][index]))
                        st.caption(f'Regime {index+1} prevalente · {len(record["probabilities"])} regimi stimati')
                    else:
                        st.metric(METHODS[method],'—'); st.caption(availability_text(record))
        with cards[2]:
            with st.container(border=True):
                st.metric('Informazioni prima del',reference['cutoff'][8:10]+'/'+reference['cutoff'][5:7]+'/'+reference['cutoff'][:4])
                st.caption('Segnale macro: '+month_label(reference['signal_month']))
        st.caption('Probabilità del regime prevalente. Valori vicini al 100% descrivono il modello e richiedono ancora una verifica di calibrazione empirica.')
        if view['aligned'] or len(valid)==1:
            st.altair_chart(probability_chart(view['current']),width='stretch',theme=None,
                            alt='Confronto delle probabilità di ogni regime alla stessa decisione, con e senza Markov.')
        else:
            st.info('I due metodi hanno stati diversi: le distribuzioni sono mostrate separatamente.')
            columns=st.columns(len(valid))
            for column,(method,record) in zip(columns,valid.items()):
                with column:
                    st.write(METHODS[method])
                    st.altair_chart(probability_chart([r for r in view['current'] if r['method']==METHODS[method]]),width='stretch',theme=None)
        probability_table=pd.DataFrame(view['current'])
        if view['aligned']:
            state_order=list(dict.fromkeys(row['state'] for row in view['current']))
            probability_table=probability_table.pivot(index='state',columns='method',values='label').reindex(state_order).reset_index()
            probability_table.columns.name=None
            probability_table=probability_table.rename(columns={'state':'Regime locale'})
        else:
            probability_table=probability_table[['state','method','label']].rename(columns={'state':'Regime locale','method':'Metodo','label':'Probabilità'})
        st.dataframe(probability_table,hide_index=True,width='stretch')
        st.caption('Gli stati hanno significato locale al modello di questo mese. Il Regime 1 di una finestra può differire dal Regime 1 di un’altra finestra o di un altro mese.')
    st.divider()
    if view['forecast']:
        markov=methods['markov']
        st.subheader('La prossima decisione · '+month_label(markov['forecast_month']))
        st.write('Previsione Markov prima di ricevere nuove pubblicazioni macroeconomiche.')
        left,right=st.columns([1.2,1])
        with left:
            st.altair_chart(probability_chart(view['forecast'],forecast=True),width='stretch',theme=None,
                            alt='Previsione Markov per il mese successivo, separata dalle probabilità della decisione selezionata.')
            st.dataframe(pd.DataFrame([{'Regime locale':r['state'],'Previsione':r['label']} for r in view['forecast']]),hide_index=True,width='stretch')
        with right:
            st.write('Come possono cambiare gli stati')
            st.altair_chart(transition_chart(view['transitions']),width='stretch',theme=None,
                            alt='Matrice di transizione Markov: ogni riga somma al 100%.')
            st.caption('Ogni riga somma al 100%. Le celle indicano la probabilità di passare dallo stato della riga a quello della colonna.')
        st.caption('La previsione del mese successivo è distinta dalla probabilità filtrata usata alla decisione corrente. Il filtro è di primo ordine e viene ristimato mensilmente.')
        st.divider()
    st.subheader('Le decisioni nel tempo')
    rows,gaps=timeline(data,window)
    st.caption('Probabilità del regime prevalente a ogni decisione. Il grigio indica mesi senza un segnale utilizzabile; le linee si interrompono nei periodi mancanti.')
    st.altair_chart(history_chart(rows,gaps,month),width='stretch',theme=None,
                    alt='Probabilità prevalente dei due metodi nel tempo; nessuna linea collega i mesi senza dati.')
    st.caption('Si confronta la probabilità prevalente, senza presumere che gli indici dei regimi identifichino lo stesso stato tra ricalibrazioni.')
    with st.expander('Dati, finestre e metodo'):
        st.write(f'Periodo del report: {month_label(data["start"])} – {month_label(data["end"])}. Variabili macro: {len(data["features"])}.')
        for method,record in valid.items():
            st.write(f'{METHODS[method]} · training da {month_label(record["training_start"])} a {month_label(record["training_end"])} · '
                     f'{record["training_observations"]} osservazioni · {record["preprocessing"]["pca_components"]} componenti PCA.')
            st.caption('Ultima disponibilità degli input utilizzati: '+record['latest_available_on']+'. Il mese del segnale è escluso dal fitting.')
        st.write('Classico: probabilità del classificatore sui dati macro disponibili. Markov: filtro delle probabilità con transizioni regolarizzate sui regimi informativi. Il numero di regimi è selezionato nella validazione macro interna.')
        st.caption('Questo report non contiene allocazioni né performance economiche. Le probabilità storiche sono ricostruzioni del modello, non previsioni live archiviate all’epoca.')
        st.caption(f'Fonte locale: {data["source_name"]} · impronta del report: {data["source_sha256"][:16]}')
    export_rows=view['current']+view['forecast']
    if export_rows:
        st.download_button('Scarica le probabilità del mese',pd.DataFrame(export_rows).to_csv(index=False).encode('utf-8-sig'),
                           file_name=f'probabilita_{window}_{month}.csv',mime='text/csv')


if __name__=='__main__':
    main()
