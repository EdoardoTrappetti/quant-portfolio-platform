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
    st.markdown('<section class="savings-heading"><div class="kicker">Perché pensarci</div><h2>Il potere d’acquisto dei tuoi risparmi</h2><p>Se i prezzi aumentano, con lo stesso saldo compri meno. Questo è l’effetto dell’inflazione.</p></section>',unsafe_allow_html=True)
    try:
        snapshot=load_snapshot(root)
    except (OSError,ValueError,TypeError,KeyError):
        st.info('I dati ufficiali sull’inflazione non sono disponibili o richiedono un aggiornamento. Il grafico tornerà dopo il controllo automatico; non mostriamo valori stimati al loro posto.')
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
    direction='in meno' if difference>=0 else 'in più'
    st.markdown('<div class="savings-summary"><div><span>Saldo dell’esempio</span><strong>'+html.escape(euros(amount))+'</strong><p>In euro, l’importo resta lo stesso.</p></div><div><span>Quanto può comprare a '+html.escape(month_label(end))+'</span><strong>≈ '+html.escape(approximate(final))+'</strong><p>Ai prezzi medi di '+html.escape(month_label(start))+'.</p></div><div><span>La differenza</span><strong>≈ '+html.escape(approximate(abs(difference)))+'</strong><p>Di potere d’acquisto '+direction+'.</p></div></div>',unsafe_allow_html=True)
    frame=pd.DataFrame([{'Data':r['month']+'-01','Valore':r['nominal'],'Lettura':'Saldo in euro'} for r in rows]+[{'Data':r['month']+'-01','Valore':r['real'],'Lettura':'Potere d’acquisto'} for r in rows])
    chart=alt.Chart(frame).mark_line(strokeWidth=3).encode(
        x=alt.X('Data:T',title=None,axis=alt.Axis(values=[alt.DateTime(year=int(rows[i]['month'][:4]),month=int(rows[i]['month'][5:]),date=1,utc=True) for i in (0,len(rows)//2,len(rows)-1)],labelFlush=True,labelBound=True,labelOverlap='greedy',labelExpr="['gen','feb','mar','apr','mag','giu','lug','ago','set','ott','nov','dic'][month(datum.value)]+' '+year(datum.value)")),y=alt.Y('Valore:Q',title='Euro',scale=alt.Scale(domain=[0,max(amount,max(r['real'] for r in rows))*1.05])),
        color=alt.Color('Lettura:N',scale=alt.Scale(domain=['Saldo in euro','Potere d’acquisto'],range=['#6e9184',THEMES[DEFAULT_THEME]['accent']]),legend=alt.Legend(title=None,orient='bottom',columns=1,direction='vertical')),
        strokeDash=alt.StrokeDash('Lettura:N',scale=alt.Scale(domain=['Saldo in euro','Potere d’acquisto'],range=[[5,4],[1,0]]),legend=None),
        tooltip=[alt.Tooltip('Data:T',title='Mese dell’indice',format='%m/%Y'),'Lettura',alt.Tooltip('Valore:Q',title='Euro',format=',.2f')]).properties(height=280,background='transparent').configure_view(stroke=None).configure_axis(labelFontSize=16,titleFontSize=16,labelColor='#6b5e70',titleColor='#6b5e70',gridColor='#ece5ee',domain=False).configure_legend(labelFontSize=16)
    st.altair_chart(chart,width='stretch')
    period=month_label(start)+' – '+month_label(end)
    st.write('**'+period.capitalize()+'** · Stesso periodo del backtest di riferimento sul catalogo completo. Saldo ipotizzato senza interessi e senza movimenti.')
    if end<reference['end']:st.info('Il grafico si ferma all’ultimo indice pubblicato: il backtest arriva più avanti. Non stimiamo i mesi non ancora disponibili.')
    st.markdown('[Fonte ufficiale: Eurostat]('+snapshot['source']+') · Ultimo indice: **'+month_label(latest)+'**.')
    st.markdown('<p class="savings-context">Investire può aiutare a cercare di proteggere il potere d’acquisto, ma comporta rischi. Una riserva per spese e imprevisti resta utile.</p>',unsafe_allow_html=True)
    with st.expander('Come leggere questo esempio'):
        st.write('Usiamo i livelli mensili dell’indice dei prezzi, non sommiamo i tassi annui. Calcolo: importo × indice iniziale / indice del mese. Ogni punto usa i prezzi medi del proprio mese; le date sono riferimenti mensili, non quotazioni giornaliere.')
        st.write('È un’analisi retrospettiva con gli indici oggi disponibili, non un’informazione usata per decidere gli investimenti nel passato. Il tuo paniere di spesa può essere diverso; interessi sul conto possono compensare parte dell’inflazione. Non mostriamo il rendimento di una strategia e non prevediamo l’inflazione futura.')
        st.write('Fonte pubblicata il '+snapshot['source_updated'][:10]+'; archivio aggiornato il '+snapshot['fetched_at'][:10]+'. Il grafico usa l’ultimo mese effettivamente pubblicato.')
