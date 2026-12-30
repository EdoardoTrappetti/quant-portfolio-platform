"""Simple instrument dialogs and explicit, deferred selection changes."""
import streamlit as st


def apply_pending(data,broker,state=None):
    state=st.session_state if state is None else state
    event=state.pop('catalog_selection_pending',None)
    if not event:return None
    if not isinstance(event,dict) or event.get('broker')!=broker or event.get('action') not in ('add','remove'):return 'La scelta non è stata modificata: ricontrolla il broker selezionato.'
    byid={a['asset_id']:a for a in (data or {}).get('assets',[])};ident=event.get('asset_id')
    if not isinstance(ident,str) or ident not in byid:return 'Lo strumento non è più disponibile nel catalogo verificato.'
    row=byid[ident];availability=row.get('broker_availability',{}).get(broker,{})
    if event['action']=='add' and (availability.get('status')=='unsupported_product' or not row.get('eligible_for_planning',True)):
        return 'Questo strumento non può essere selezionato per il piano corrente.'
    key='selected_etfs_'+broker
    current=[a for a in state.get(key,[]) if a in byid]
    if event['action']=='add':current=list(dict.fromkeys([*current,ident]))
    else:current=[a for a in current if a!=ident]
    state[key]=current;state['custom_areas']=True
    return row['ticker']+(' è stato aggiunto alla tua selezione.' if event['action']=='add' else ' è stato rimosso dalla tua selezione.')


def details(row,broker=None):
    """Facts only; no optimistic fallback for missing risk or costs."""
    info=row.get('description') or {};kid=row.get('kid_summary') or {}
    st.markdown('**'+row['name']+'**')
    st.write(row.get('product_type',info.get('product_type','ETF'))+' · ISIN '+row['isin'])
    if info.get('tracks'):st.write('**Cosa segue:** '+info['tracks'])
    if info.get('summary'):st.write(info['summary'])
    left,right=st.columns(2)
    with left:
        value=row.get('annual_management_administration_percent')
        st.markdown('**Gestione e amministrazione**')
        st.write((str(value).replace('.',',')+'% all’anno') if value is not None else 'Dato non disponibile.')
        internal=row.get('annual_internal_transaction_percent')
        if internal is not None:st.write('Transazioni interne stimate nel KID: '+str(internal).replace('.',',')+'% all’anno.')
    with right:
        st.markdown('**Rischio indicato nel KID**')
        st.write(str(kid['sri'])+' su 7' if kid.get('sri') is not None else 'Dato non disponibile nel documento verificato.')
        period=kid.get('recommended_holding_period')
        if period:st.write('Durata raccomandata: '+period['label']+'.')
    st.write('Le spese del fondo sono già incorporate nel suo valore. Le commissioni del broker e il prezzo di acquisto sono costi distinti.')
    if info.get('main_risk'):st.write('**Da considerare:** '+info['main_risk'])
    if kid.get('sri') is not None:st.write('La scala del rischio va da 1 a 7. Anche il livello 1 non implica assenza di rischio.')
    if info.get('distribution_policy')=='Accumulating':st.write('I proventi vengono reinvestiti nel fondo.')
    elif info.get('distribution_policy')=='Distributing':st.write('Lo strumento può distribuire proventi.')
    if info.get('trading_currency'):st.write('Quotazione di riferimento: '+info['trading_currency']+'. '+info.get('currency_note',''))
    if broker:
        availability=row.get('broker_availability',{}).get(broker,{})
        st.write(availability.get('message','Disponibilità da verificare nel conto.'))
        if availability.get('broker_ticker'):st.write('Ticker sul broker: **'+availability['broker_ticker']+'**. Cerca sempre per ISIN.')
    if row.get('kid_source'):st.markdown('[Leggi il KID ufficiale]('+row['kid_source']+') · Documento del '+row.get('kid_date','data non disponibile')+'.')


@st.dialog('Lo strumento in breve',width='large')
def show(row,broker,selected):
    details(row,broker)
    selected=row['asset_id'] in selected
    blocked=row.get('broker_availability',{}).get(broker,{}).get('status')=='unsupported_product'
    st.write('La proposta confronterà soltanto gli strumenti che scegli. Selezionare un ETF non impone un peso minimo e non comporta alcun acquisto.')
    if st.button('Rimuovi dalla selezione' if selected else 'Seleziona per la proposta',type='primary',disabled=blocked and not selected,key='catalog_choose_'+row['asset_id'],width='stretch'):
        st.session_state['catalog_selection_pending']={'asset_id':row['asset_id'],'broker':broker,'action':'remove' if selected else 'add'}
        st.rerun()
