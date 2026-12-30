"""Read-only inflation education; never changes the investment request or calls an optimizer."""
from datetime import date
import html
import altair as alt
import pandas as pd
import streamlit as st
from ..data_collection.purchasing_power import load_snapshot,purchasing_power
from .presentation import euros
from .visual_identity import THEMES,DEFAULT_THEME

MONTHS=('gennaio','febbraio','marzo','aprile','maggio','giugno','luglio','agosto','settembre','ottobre','novembre','dicembre')
def month_label(month):
    day=date.fromisoformat(month+'-01');return f'{MONTHS[day.month-1]} {day.year}'


def render(root):
    with st.container(key="savings_education"):
        _render(root)


def _render(root):
    st.markdown('<section class="savings-heading"><div class="kicker">Risparmi e inflazione</div><h2>Quanto valgono i tuoi risparmi nel tempo?</h2><p>Quando i prezzi aumentano, con la stessa somma puoi acquistare meno. Questo esempio mostra come cambia il valore dei risparmi nel tempo.</p></section>',unsafe_allow_html=True)
    try:
        snapshot=load_snapshot(root)
    except (OSError,ValueError,TypeError,KeyError):
        st.info('Il grafico non è disponibile perché i dati sull’inflazione mancano o non sono aggiornati. Tornerà visibile dopo il prossimo aggiornamento verificato.')
        return
    reference=snapshot['reference_backtest'];latest=snapshot['indices'][-1]['month']
    with st.expander('Cambia l’importo dell’esempio'):
        amount=st.number_input('Importo dell’esempio (€)',min_value=1.,max_value=1_000_000_000.,value=5000.,step=500.,key='education_amount')
    start=reference['start'];end=min(reference['end'],latest)
    try:rows=purchasing_power(snapshot,amount,start,end)
    except (ValueError,KeyError,TypeError):
        st.info('Gli indici ufficiali non coprono interamente questo periodo. Non completiamo i mesi mancanti con previsioni.')
        return
    final=rows[-1]['real'];difference=amount-final
    approximate=lambda v:euros(round(v/10)*10) if amount>=1000 else euros(v,2)
    change_label='Potere d’acquisto perso' if difference>0 else ('Potere d’acquisto guadagnato' if difference<0 else 'Variazione del potere d’acquisto')
    st.markdown('<div class="savings-summary"><div><span>Importo sul conto</span><strong>'+html.escape(euros(amount))+'</strong><p>La somma resta invariata.</p></div><div><span>Potere d’acquisto finale</span><strong>≈ '+html.escape(approximate(final))+'</strong><p>In euro di '+html.escape(month_label(start))+'.</p></div><div><span>'+change_label+'</span><strong>≈ '+html.escape(approximate(abs(difference)))+'</strong><p>Nel periodo analizzato.</p></div></div>',unsafe_allow_html=True)
    theme=THEMES.get(st.session_state.get('site_palette',DEFAULT_THEME),THEMES[DEFAULT_THEME])
    frame=pd.DataFrame([{'Data':r['month']+'-01','Valore':r['nominal'],'Lettura':'Saldo in euro'} for r in rows]+[{'Data':r['month']+'-01','Valore':r['real'],'Lettura':'Potere d’acquisto'} for r in rows])
    frame['Importo']=[euros(value,2) for value in frame['Valore']]
    chart=alt.Chart(frame).mark_line(strokeWidth=3).encode(
        x=alt.X('Data:T',title=None,axis=alt.Axis(values=[alt.DateTime(year=int(rows[i]['month'][:4]),month=int(rows[i]['month'][5:]),date=1,utc=True) for i in (0,len(rows)//2,len(rows)-1)],labelFlush=True,labelBound=True,labelOverlap='greedy',labelExpr="['gen','feb','mar','apr','mag','giu','lug','ago','set','ott','nov','dic'][month(datum.value)]+' '+year(datum.value)")),y=alt.Y('Valore:Q',title='Euro',axis=alt.Axis(labelExpr="replace(format(datum.value, ',.0f'), regexp(',', 'g'), '.')"),scale=alt.Scale(domain=[0,max(amount,max(r['real'] for r in rows))*1.05])),
        color=alt.Color('Lettura:N',scale=alt.Scale(domain=['Saldo in euro','Potere d’acquisto'],range=[theme['palette'][1],theme['accent']]),legend=alt.Legend(title=None,orient='bottom',columns=1,direction='vertical')),
        strokeDash=alt.StrokeDash('Lettura:N',scale=alt.Scale(domain=['Saldo in euro','Potere d’acquisto'],range=[[5,4],[1,0]]),legend=None),
        tooltip=[alt.Tooltip('Data:T',title='Mese dell’indice',format='%m/%Y'),'Lettura',alt.Tooltip('Importo:N',title='Valore')]).properties(height=280,background='transparent').configure_view(stroke=None).configure_axis(labelFontSize=16,titleFontSize=16,labelColor=theme['muted'],titleColor=theme['muted'],gridColor=theme['grid'],domain=False).configure_legend(labelFontSize=16)
    st.altair_chart(chart,width='stretch')
    period=month_label(start)+' – '+month_label(end)
    st.write('L’esempio copre il periodo **'+period+'**, lo stesso della simulazione storica, e non include interessi, versamenti o prelievi.')
    if end<reference['end']:st.info('Il grafico si ferma all’ultimo indice pubblicato: il backtest arriva più avanti. Non stimiamo i mesi non ancora disponibili.')
    st.markdown('[Dati ufficiali Eurostat]('+snapshot['source']+') · Ultimo mese disponibile: **'+month_label(latest)+'**.')
    st.markdown('<p class="savings-context">Investire può aiutare a difendere il valore dei risparmi, ma comporta rischi. È utile mantenere una riserva per le spese quotidiane e gli imprevisti.</p>',unsafe_allow_html=True)
    with st.expander('Come leggere questo esempio'):
        st.write('Usiamo i livelli mensili dell’indice dei prezzi, non sommiamo i tassi annui. Calcolo: importo × indice iniziale / indice del mese. Ogni punto usa i prezzi medi del proprio mese; le date sono riferimenti mensili, non quotazioni giornaliere.')
        st.write('È un’analisi retrospettiva con gli indici oggi disponibili, non un’informazione usata per decidere gli investimenti nel passato. Il tuo paniere di spesa può essere diverso; interessi sul conto possono compensare parte dell’inflazione. Non mostriamo il rendimento di una strategia e non prevediamo l’inflazione futura.')
        st.write('Fonte pubblicata il '+snapshot['source_updated'][:10]+'; archivio aggiornato il '+snapshot['fetched_at'][:10]+'. Il grafico usa l’ultimo mese effettivamente pubblicato.')
