"""Presentation dashboard backed by audited real-price walk-forward reports."""
import json
from pathlib import Path
import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / 'data/processed/presentation/walk_forward_3y.json'
LABELS = {'rolling_independent':'Mobile · classico','rolling_markov':'Mobile · Markov','expanding_independent':'Espansiva · classico','expanding_markov':'Espansiva · Markov','equal_weight_periodic':'Equiponderato periodico','equal_weight_buy_and_hold':'Equiponderato buy & hold','initial_mix_buy_and_hold':'Mix iniziale buy & hold'}
CATALOG = {
'EUNL': ('Azioni paesi sviluppati','IE00B4L5Y983','MSCI World'),
'SXR8': ('Azioni Stati Uniti','IE00B5BMR087','S&P 500'),
'IS3N': ('Azioni mercati emergenti','IE00BKM4GZ66','MSCI Emerging Markets IMI'),
'EUNA': ('Obbligazioni globali · copertura EUR','IE00BDBRDM35','Global Aggregate EUR Hedged'),
}
COLORS=['#18a999','#536dce','#e3ad58','#a17bc5']
st.set_page_config(page_title='XPROJECT · Investire con metodo',page_icon='◈',layout='wide')
st.markdown('''<style>
.stApp {background:#f6f8fb;color:#14253c;} .block-container{padding-top:4rem;max-width:1400px}
h1,h2,h3{font-family:serif!important;letter-spacing:-.03em} h1{font-size:3.4rem!important}
[data-testid="stMetric"]{background:white;border:1px solid #e4eaf1;border-radius:16px;padding:18px}
[data-testid="stSidebar"]{background:#eaf0f5} .eyebrow{color:#168d83;letter-spacing:.18em;font-size:.75rem;font-weight:700}
.hero{background:#13283f;padding:32px;border-radius:22px;color:white;margin:16px 0 28px}.hero p{color:#c2d1df}
</style>''',unsafe_allow_html=True)
try:
    active=Path(st.session_state.get('presentation_active_report',str(REPORT)))
    report=json.loads(active.read_text())
except (OSError,ValueError):
    st.error('Il report diversificato non è disponibile. Esegui il comando di aggiornamento indicato in PRESENTATION.md.'); st.stop()
with st.sidebar:
    st.markdown('## ◈ XPROJECT')
    st.caption('MACRO · PORTAFOGLI · COSTI')
    page=st.radio('Esplora',['Portafoglio','Regimi macro','Statistiche avanzate','Universo ETF','Metodo e stato del progetto'])
    st.divider()
    window=st.selectbox('Campione',['Mobile','Espansivo'])
    dynamics=st.selectbox('Probabilità dei regimi',['Markov','Classiche'])
    key=('rolling' if window=='Mobile' else 'expanding')+('_markov' if dynamics=='Markov' else '_independent')
    st.caption(f"Dati: {report['first_execution']} → {report['final_valuation']}")
    st.caption('Ricerca su prezzi reali. Costi di esecuzione ipotetici. Nessun ordine inviato al broker.')
case=report['cases'][key]
assets=report['source']['fixed_assets']
last=case['decisions'][-1]
def ticker(asset): return asset.split('|')[2]
def nav_chart(names):
    rows=[dict(Data=r['date'],Valore=r['value'],Strategia=LABELS[name]) for name in names for r in report['cases'][name]['daily']]
    return alt.Chart(pd.DataFrame(rows)).mark_line(strokeWidth=2.4).encode(x=alt.X('Data:T',title=None),y=alt.Y('Valore:Q',title='Valore del portafoglio (€)',scale=alt.Scale(zero=False)),color=alt.Color('Strategia:N',scale=alt.Scale(range=COLORS),legend=alt.Legend(orient='bottom')),tooltip=['Data:T','Strategia:N',alt.Tooltip('Valore:Q',format=',.2f')]).properties(height=340).interactive()

st.markdown('<div class="eyebrow">DAL CONTESTO ECONOMICO AL PORTAFOGLIO</div>',unsafe_allow_html=True)
if page=='Portafoglio':
    st.title('Investire con metodo.')
    st.markdown('<div class="hero"><h2>Un portafoglio che legge il contesto.</h2><p>Informazione macroeconomica, controllo del rischio e costi di negoziazione: tre elementi, una decisione mensile.</p></div>',unsafe_allow_html=True)
    a,b=st.columns(2)
    c,d=st.columns(2)
    a.metric('Rendimento cumulato netto',f"{case['total_net_return']:+.1%}")
    b.metric('Rendimento annuo composto',f"{case['annualized_net_return']:.1%}")
    c.metric('Volatilità annua',f"{case['annualized_volatility_daily']:.1%}")
    d.metric('Peggior drawdown',f"{case['maximum_drawdown_daily']:.1%}")
    st.caption(f"{report['months']} mesi · {LABELS[key]} · Capitale iniziale {report['capital']:,.0f} € · Risultati storici nominali, costi dello scenario inclusi.")
    selected_month=st.select_slider('Esplora la composizione nelle decisioni mensili',options=[d['month'] for d in case['decisions']],value=case['decisions'][-1]['month'])
    last=next(d for d in case['decisions'] if d['month']==selected_month)
    left,right=st.columns([1,1.5],gap='large')
    with left:
        st.subheader('Composizione del portafoglio')
        st.caption(f"Decisione simulata visualizzata: {last['date']}. Non è una raccomandazione aggiornata a oggi.")
        weights=pd.DataFrame([{'ETF':ticker(a),'Peso':w,'Esposizione':CATALOG[ticker(a)][0]} for a,w in last['weights_after'].items()])
        st.altair_chart(alt.Chart(weights).mark_arc(innerRadius=78,outerRadius=126).encode(theta='Peso:Q',color=alt.Color('ETF:N',scale=alt.Scale(range=COLORS)),tooltip=['ETF','Esposizione',alt.Tooltip('Peso:Q',format='.1%')]).properties(height=285),width='stretch')
        display_weights=weights.copy(); display_weights['Peso']=display_weights['Peso'].map(lambda value:f'{value:.1%}')
        st.dataframe(display_weights,hide_index=True,width='stretch')
        st.caption('Long only · 100% investito · nessuna liquidità strategica · quote continue nel modello di ricerca.')
    with right:
        st.subheader('Il percorso del capitale')
        st.altair_chart(nav_chart([key,'equal_weight_buy_and_hold']),width='stretch')
        st.caption(f"Commissioni simulate: 1 €/ordine. Spread totale: 10 bps. Costi del fondo incorporati nei prezzi. Decisione nel mese scelto: {last['decision']}.")
    with st.expander('Come sono cambiati i pesi nel tempo'):
        evolution=pd.DataFrame([{'Mese':d['month']+'-01','ETF':ticker(asset),'Peso':weight} for d in case['decisions'] for asset,weight in d['weights_after'].items()])
        st.altair_chart(alt.Chart(evolution).mark_area().encode(x=alt.X('Mese:T',title=None),y=alt.Y('Peso:Q',stack='zero',axis=alt.Axis(format='%'),scale=alt.Scale(domain=[0,1])),color=alt.Color('ETF:N',scale=alt.Scale(range=COLORS)),tooltip=['Mese:T','ETF',alt.Tooltip('Peso:Q',format='.1%')]).properties(height=270),width='stretch')
    st.info('Il regime cambia ogni mese; operare è una decisione distinta. Il motore confronta il beneficio atteso con rischio e costi, evitando scambi senza un miglioramento sufficiente.')
elif page=='Regimi macro':
    st.title('Leggere i regimi economici')
    valid=[r for r in case['calibrations'] if r['macro']['status']=='ok']
    months=[r['macro']['decision_month'] for r in valid]
    month=st.selectbox('Mese di decisione fuori campione',months,index=0)
    macro=valid[months.index(month)]['macro']
    probs=macro.get('regime_probabilities')
    if probs is None:
        st.json({k:v for k,v in macro.items() if k not in ('historical_signals','training_regimes')},expanded=False)
    else:
        data=pd.DataFrame({'Regime':[f'Regime {i}' for i in range(len(probs))],'Probabilità':probs})
        st.altair_chart(alt.Chart(data).mark_bar(cornerRadiusTopLeft=8,cornerRadiusTopRight=8,color='#18a999').encode(x='Regime:N',y=alt.Y('Probabilità:Q',axis=alt.Axis(format='%'),scale=alt.Scale(domain=[0,1])),tooltip=['Regime',alt.Tooltip('Probabilità:Q',format='.2%')]).properties(height=370),width='stretch')
    if dynamics=='Markov':
        forecast=macro['markov']['next_decision_forecast']
        st.subheader('Previsione per la prossima decisione')
        frame=pd.DataFrame({'Regime':[f'Regime {i}' for i in range(len(forecast))],'Probabilità':forecast})
        st.altair_chart(alt.Chart(frame).mark_bar(color='#536dce').encode(x='Regime:N',y=alt.Y('Probabilità:Q',axis=alt.Axis(format='%'),scale=alt.Scale(domain=[0,1])),tooltip=['Regime',alt.Tooltip('Probabilità:Q',format='.2%')]).properties(height=230),width='stretch')
        st.caption('Questa previsione è distinta dalle probabilità correnti usate per allocare: non è il rendimento futuro degli ETF.')
    st.caption('Il primo mese disponibile è selezionato di default. Le probabilità si riferiscono allo stato informativo al momento della decisione; i numeri dei regimi sono locali alla ricalibrazione e non identificano lo stesso regime nel tempo.')
    with st.expander('Dati del modello e probabilità Markov'):
        st.json({k:v for k,v in macro.items() if k not in ('historical_signals','training_regimes')},expanded=False)
    st.warning('Mesi con segnale macro non sufficientemente fresco: '+', '.join(case['unavailable_model_months'])+'. Restano inclusi nella performance: mantenimento o ripristino dei vincoli, senza inventare nuove previsioni.')
elif page=='Statistiche avanzate':
    st.title('Statistiche avanzate')
    st.write('Confronta campioni mobili ed espansivi, probabilità classiche e Markov, con benchmark soggetti allo stesso scenario di costi.')
    names=st.multiselect('Strategie da confrontare',list(LABELS),default=[key,'equal_weight_periodic','equal_weight_buy_and_hold'],format_func=LABELS.get)
    if names: st.altair_chart(nav_chart(names),width='stretch')
    table=[{'Strategia':LABELS[n],'Rendimento netto':v['total_net_return'],'CAGR':v['annualized_net_return'],'Volatilità annua':v['annualized_volatility_daily'],'Drawdown':v['maximum_drawdown_daily'],'Costi (€)':v['trading_cost'],'Ordini':v['order_count']} for n,v in report['cases'].items()]
    table_frame=pd.DataFrame(table)
    for column in ['Rendimento netto','CAGR','Volatilità annua','Drawdown']:
        table_frame[column]=table_frame[column].map(lambda value:f'{value:.2%}')
    st.dataframe(table_frame,hide_index=True,width='stretch')
    if report['max_weight']<1:
        if st.button('Rimuovi limite per ETF',icon=':material/lock_open:'):
            from src.dashboard.performance_controls import recalculate_cap
            try:
                with st.spinner('Ricalcolo dello scenario senza limite aggiuntivo…'):
                    updated=recalculate_cap(REPORT,1.0,ROOT)
                st.session_state['presentation_active_report']=str(updated)
                st.rerun()
            except (ValueError,OSError,KeyError) as exc:
                st.error(str(exc))
    elif st.button('Ripristina limite del 65%',icon=':material/lock:'):
        st.session_state['presentation_active_report']=str(REPORT)
        st.rerun()
    st.subheader('Decisioni mensili')
    st.dataframe(pd.DataFrame([{k:v for k,v in r.items() if k in ('month','decision','reason','cost','equity_after','utility_gain')} for r in case['decisions']]),hide_index=True,width='stretch')
    st.download_button('Scarica il report completo JSON',active.read_bytes(),file_name='xproject_backtest.json',mime='application/json')
    st.caption(f"Gamma: {report['gamma']} · limite per ETF: {report['max_weight']:.0%} · passo della griglia: {report['search']['weight_step']:.0%}. Ricerca approssimata, nessuna garanzia di ottimo continuo globale.")
elif page=='Universo ETF':
    st.title('Quattro esposizioni, un ecosistema')
    st.write('L’universo di ricerca comprende azioni sviluppate, Stati Uniti, mercati emergenti e obbligazioni globali. World e S&P 500 mantengono una sovrapposizione: quattro strumenti non equivalgono a quattro rischi indipendenti.')
    for symbol,(exposure,isin,index) in CATALOG.items():
        with st.container(border=True):
            st.subheader(f'{symbol} · {exposure}')
            st.write(f'ISIN {isin} · {index} · Xetra · negoziazione in EUR · accumulazione')
    st.markdown('[Scheda ufficiale IS3N](https://www.ishares.com/de/professionelle-anleger/de/literature/fact-sheet/eimi-ishares-core-msci-em-imi-ucits-etf-fund-fact-sheet-en-de.pdf) · [KID ufficiale EUNA](https://www.ishares.com/de/privatanleger/de/literature/kiid/eu-priips-ishares-core-global-aggregate-bond-ucits-etf-eur-hedged-acc-ie00bdbrdm35-en.pdf)')
    st.caption('La quotazione in EUR non elimina il rischio valutario delle azioni sottostanti. EUNA è la classe obbligazionaria con copertura EUR.')
    st.subheader('Le due modalità previste per il prodotto')
    st.write('Caricamento del KID oppure ricerca per esposizione, per esempio “Azioni America”. Il percorso guidato con selezione automatica dell’ETF e profilo personale resta da integrare: questa presentazione mostra il motore e i risultati già disponibili.')
else:
    st.title('Come arriviamo ai pesi')
    for title,body in [('01 · Informazioni disponibili','Snapshot macro storici: ogni mese si utilizzano solo dati disponibili prima della decisione, rispettando i ritardi e le revisioni registrate.'),('02 · Standardizzazione e PCA','Trasformazioni ricalibrate sul campione di stima. Selezione del modello e del numero di regimi con validazione cronologica.'),('03 · Probabilità e stime ETF','Metodo classico oppure filtro Markov. Rendimenti attesi e covarianze condizionati alle probabilità; stime dei regimi rari regolarizzate.'),('04 · Allocazione e costi','Mean–variance con avversione al rischio gamma e confronto con HOLD, commissioni e spread. La selezione mensile tra diversi algoritmi della tesi resta da collegare.'),('05 · Valutazione fuori campione','Ogni mese il campione acquisisce le nuove osservazioni disponibili. Finestra mobile o espansiva; report economico dopo ogni blocco di 12 mesi.')]:
        with st.container(border=True): st.subheader(title); st.write(body)
    st.subheader('Confini del prototipo')
    for item in report['limitations']: st.write('• '+item)
    st.caption('Lo scenario non è un tariffario ufficiale. Il backtest utilizza quote continue, non garantisce esecuzione di frazioni dal broker. Sharpe è calcolato come statistica, non massimizzato in questo confronto.')
