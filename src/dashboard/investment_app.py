"""Accessible local frontend over the verified planning service."""
import base64
import html
import hashlib
import json
from datetime import date,datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import altair as alt
import pandas as pd
import streamlit as st
from ..api.service import InvestmentService,ServiceError
from ..api.transaction_history import export_csv
from ..operations.frontend_update import status as update_status,ACTIVE
from .savings_education import render as render_savings_education
from .catalog_carousel import render as render_catalog_carousel
from .instrument_details import details as instrument_details,show as instrument_dialog,apply_pending
from .proposal_pdf import build_pdf
from .visual_identity import THEMES,DEFAULT_THEME,RISK_MESSAGE,theme_styles,introduction,benefits,catalog_spotlight
from .presentation import PROFILES,euros,percent,result_rows,summary,find_isin,fingerprint,friendly_error,human_label,filter_catalog
ROOT=Path(__file__).resolve().parents[2]


def service():return InvestmentService()

@st.cache_data(ttl=60,show_spinner=False)
def catalog():return service().public_catalog()


def active_theme():return THEMES.get(st.session_state.get('site_palette',DEFAULT_THEME),THEMES[DEFAULT_THEME])


def palette():return active_theme()['palette']


def setup():
    st.set_page_config(page_title='Io Investo · Trova la tua direzione',page_icon='🧭',layout='wide',initial_sidebar_state='collapsed')
    name=st.session_state.get('site_palette',DEFAULT_THEME)
    if name not in THEMES:st.session_state['site_palette']=DEFAULT_THEME;name=DEFAULT_THEME
    st.markdown('<style>'+theme_styles((ROOT/'src/dashboard/style.css').read_text(),name)+'</style>',unsafe_allow_html=True)
    with st.container(horizontal=True,horizontal_alignment='distribute',vertical_alignment='center'):
        st.markdown('<div class="brand"><span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 32 32" focusable="false"><path d="M16 3 20 12 29 16 20 20 16 29 12 20 3 16 12 12Z" fill="currentColor"/><circle class="brand-center" cx="16" cy="16" r="3"/></svg></span><span>io investo<span class="brand-subtitle">Trova la tua direzione.</span></span></div>',unsafe_allow_html=True)
        with st.popover('Aspetto',icon=':material/palette:'):
            st.radio('Colori del sito',list(THEMES),index=list(THEMES).index(DEFAULT_THEME),key='site_palette',captions=[THEMES[n]['description'] for n in THEMES])


def link(page,label,icon):
    pages=st.session_state.get('_navigation_pages',{})
    if page.__name__ in pages:st.page_link(pages[page.__name__],label=label,icon=icon)


def footer():
    st.markdown('<div class="footer">Io Investo aiuta a capire e confrontare. Non è un broker e non effettua acquisti.<br>Il valore degli investimenti può scendere. Le simulazioni e le stime non garantiscono risultati futuri.</div>',unsafe_allow_html=True)


def load_catalog():
    st.session_state.pop('data_block_reason',None)
    if update_status().get('status') in ACTIVE:
        st.session_state['data_block_reason']='Aggiornamento dei dati in corso. La proposta sarà disponibile al termine dei controlli.'
        return None
    try:return catalog()
    except (ServiceError,OSError,ValueError) as exc:
        code=getattr(exc,'code','DATA_UNAVAILABLE')
        messages={'DATA_REFRESH_REQUIRED':'I dati non sono disponibili o richiedono una verifica. L’aggiornamento è automatico: riprova più tardi.',
                  'DATA_CHANGED':'Stiamo verificando i dati aggiornati. La proposta sarà disponibile al termine dei controlli.',
                  'RESTART_REQUIRED':'Il servizio si sta aggiornando. Riapri la pagina tra qualche istante.',
                  'DATA_UPDATE_RUNNING':'Aggiornamento automatico dei dati in corso. Riprova tra qualche minuto.'}
        st.session_state['data_block_reason']=messages.get(code,'I dati non sono disponibili in questo momento. Riprova più tardi.')
        return None


def last_data_update(root=ROOT):
    """Use the last verified snapshot, never the daily check or checkout time."""
    try:
        receipt=json.loads((Path(root)/'data/processed/frontend_ready/monthly_snapshot.json').read_text())
        if not isinstance(receipt,dict) or receipt.get('status')!='verified':return None
        stamp=datetime.fromisoformat(receipt['completed_at'])
        if stamp.tzinfo is None:return None
        day=stamp.astimezone(ZoneInfo('Europe/Rome')).date()
        if day>datetime.now(ZoneInfo('Europe/Rome')).date():return None
        months=('gennaio','febbraio','marzo','aprile','maggio','giugno','luglio','agosto','settembre','ottobre','novembre','dicembre')
        return f'{day.day} {months[day.month-1]} {day.year}'
    except (OSError,ValueError,TypeError,KeyError):return None


@st.fragment(run_every=15)
def data_controls():
    state=update_status();mark=(state.get('id'),state.get('status'),state.get('phase'))
    previous=st.session_state.get('_update_seen')
    st.session_state['_update_seen']=mark
    if previous is not None and mark!=previous:
        catalog.clear();st.rerun(scope='app')
    updated=last_data_update()
    if updated:st.write(f'Ultimo aggiornamento dei dati: **{updated}**.')
    else:st.write('La data dell’ultimo aggiornamento non è disponibile.')
    active=state.get('status') in ACTIVE
    if active:
        st.info('Aggiornamento automatico in corso. La proposta sarà disponibile al termine dei controlli.')
    if st.session_state.get('data_block_reason') and not active and st.button('Ricontrolla la disponibilità',key='retry_data'):
        catalog.clear();st.rerun(scope='app')


def render_result(result,request):
    capital=request.get('capital') if request.get('mode')=='new' else None
    intro=f"{euros(capital)} · " if capital is not None else 'Conto esistente · '
    profile=result['profile']['name'].capitalize()
    st.markdown(f'<div class="result-banner"><h2>Una proposta da capire, prima di scegliere.</h2><p>{html.escape(intro+profile+" · Calcolata il "+result["as_of"])}</p></div>',unsafe_allow_html=True)
    if result.get('methodology',{}).get('pricing_mode')=='recent_completed_close':
        st.write('Modello aggiornato al '+result['methodology']['model_as_of']+' · Prezzi di chiusura del '+result['methodology']['price_date']+'. Verifica il prezzo effettivo nel broker.')
    if result['decision']=='HOLD':st.info('La proposta è mantenere gli investimenti attuali: il modello non trova un cambiamento che giustifichi i costi.')
    left,right=st.columns([1,1.35],gap='large')
    rows=sorted((r for r in result['portfolio'] if r['weight']>1e-8),key=lambda r:-r['weight'])
    areas=list(dict.fromkeys(human_label(r.get('exposure'),r['label']) for r in rows))
    colors={area:palette()[i%len(palette())] for i,area in enumerate(areas)}
    with left:
        st.subheader('Come si distribuisce il tuo investimento')
        frame=pd.DataFrame([{'Area':human_label(r.get('exposure'),r['label']),'Quota':r['weight'],'Importo':r['amount_eur']} for r in rows])
        if not frame.empty:
            chart=alt.Chart(frame).mark_arc(innerRadius=78,outerRadius=117,cornerRadius=4,padAngle=.035).encode(theta=alt.Theta('Quota:Q'),color=alt.Color('Area:N',scale=alt.Scale(domain=areas,range=[colors[a] for a in areas]),legend=alt.Legend(orient='bottom',title=None,labelLimit=240,columns=1)),tooltip=['Area',alt.Tooltip('Quota:Q',format='.1%'),alt.Tooltip('Importo:Q',format=',.2f')]).properties(height=280+25*frame['Area'].nunique(),background='transparent').configure_view(stroke=None).configure_axis(labelFontSize=16,titleFontSize=16).configure_legend(labelFontSize=16,titleFontSize=16)
            st.altair_chart(chart,width='stretch')
        st.write('Più ETF non significano sempre più diversificazione.')
    with right:
        st.subheader('Dagli importi agli strumenti')
        for index,(row,asset) in enumerate(zip(result_rows(result),rows)):
            share=max(0.,min(100.,float(asset['weight'])*100))
            color=colors[row['Area']]
            st.markdown('<div class="allocation-row" style="--allocation-color:'+color+';--allocation-width:'+f'{share:.6f}'+'%;--entry-delay:'+str(min(index,4)*45)+'ms"><div class="allocation-detail"><div class="allocation-heading"><div><div class="allocation-name">'+html.escape(row['Area'])+'</div><div class="allocation-symbol">'+html.escape(row['Strumento'])+'</div></div><div class="allocation-amount">'+html.escape(row['Importo'])+'<div class="allocation-share">'+html.escape(row['Quota'])+'</div></div></div><div class="allocation-track" aria-hidden="true"><span></span></div></div></div>',unsafe_allow_html=True)
    a,b,c=st.columns(3,gap='medium')
    with a:st.markdown(f'<div class="soft-card"><div class="caption">Importo distribuito nella proposta</div><div class="value">{html.escape(euros(sum(r["amount_eur"] for r in rows),2))}</div><p>Dopo i costi ipotizzati per le operazioni.</p></div>',unsafe_allow_html=True)
    with b:st.markdown(f'<div class="soft-card"><div class="caption">Costi ipotizzati per le operazioni</div><div class="value">{html.escape(euros(result["costs"]["scenario_trading_cost_eur"],2))}</div><p>Una simulazione, non un preventivo del broker.</p></div>',unsafe_allow_html=True)
    with c:
        broker=result.get('broker',{})
        plan=broker.get('plan','standard');venue=broker.get('venue','BROKER_DEFAULT')
        plan='Ordini singoli' if plan=='standard' else plan
        venue='Sede del broker' if venue=='BROKER_DEFAULT' else venue
        st.markdown('<div class="soft-card"><div class="caption">Il tuo broker</div><div class="value">'+html.escape(broker.get('name','Trade Republic'))+'</div><p>'+html.escape(plan)+' · '+html.escape(venue)+'</p></div>',unsafe_allow_html=True)
    scenario=result['costs']['scenario']
    fee_label='Commissione documentata' if scenario.get('official_broker_tariff') else 'Commissione ipotizzata'
    cost_description=scenario.get('fee_description') or euros(scenario['fixed_fee_per_order'])+' per operazione'
    st.write(f"{fee_label}: {cost_description}; spread ipotizzato {str(round(scenario['full_bid_ask_spread_bps']/100,2)).replace('.',',')}%. Verifica il costo complessivo nel conto.")
    if result.get('broker',{}).get('note'):st.write(result['broker']['note'])
    alerts=result.get('similarity',{}).get('alerts',[])
    if alerts:
        st.subheader('Un aspetto da valutare')
        for row in alerts:
            a=row['left'].split('|')[2];b=row['right'].split('|')[2]
            st.warning(f"{a} e {b} condividono almeno il {percent(row['overlap_lower_bound'])} dei titoli nelle composizioni disponibili. Potrebbero aggiungere meno diversificazione di quanto sembri. La scelta resta tua.")
    with st.expander('Scopri gli strumenti della proposta'):
        for row in rows:fund_card(row)
    with st.expander('Cosa comprendono i costi?'):
        st.write('Le operazioni possono avere commissioni e una differenza tra prezzo di acquisto e di vendita. I fondi hanno anche spese proprie, già incorporate nel loro valore: non le sottraiamo una seconda volta dai rendimenti.')
        for row in rows:
            internal=row.get('annual_internal_transaction_percent')
            st.write(f"**{row['ticker']} · {row['name']}** · Gestione e amministrazione: {row['annual_management_administration_percent']}% all’anno."+(f" Transazioni interne stimate nel documento: {internal}%." if internal is not None else ' La stima delle transazioni interne non è disponibile.'))
            st.markdown(f"[Documento ufficiale · {row['kid_date']}]({row['kid_source']})")
        st.write('Le obbligazioni sono prestiti a Stati o aziende: anche il loro valore può diminuire. Per oro, argento, petrolio e rame si usano strumenti finanziari dedicati; non acquisti direttamente la materia prima. Alcuni seguono contratti a termine, perciò il loro rendimento può differire dalla variazione del prezzo della materia prima.')
        st.write('Gli oneri fiscali e gli eventuali costi aggiuntivi mostrati dal broker non sono calcolati qui. Le rate PAC idonee hanno condizioni diverse dagli acquisti singoli; non sono simulate come acquisti immediati gratuiti.')
    strategy_statistics(result,request)
    st.subheader('E adesso?')
    st.write('Prenditi il tempo per valutare la distribuzione e i costi. Se decidi di procedere, cerca gli stessi strumenti nel tuo conto e controlla l’anteprima dell’ordine. Qui non viene effettuato alcun acquisto.')
    st.download_button('Scarica la proposta in PDF',build_pdf(result,request),file_name='io_investo_la_tua_proposta.pdf',mime='application/pdf',key='save_summary',on_click='ignore')
    link(advanced,label='Vedi lo storico delle operazioni simulate',icon=':material/query_stats:')


def fund_card(row,broker=None):
    instrument_details(row,broker)


def home():
    data=load_catalog()
    st.markdown(introduction(),unsafe_allow_html=True)
    st.markdown(benefits(),unsafe_allow_html=True)
    st.markdown('<div class="risk-note"><strong>Capire il rischio è il primo passo.</strong><p>'+RISK_MESSAGE+'</p></div>',unsafe_allow_html=True)
    render_savings_education(ROOT)
    st.markdown('<div class="journey-heading" id="il-tuo-percorso"><div class="kicker">Il tuo percorso, su misura</div><h2>Cominciamo da te.</h2><p>Le tue preferenze, il tuo broker e una proposta da valutare con calma.</p></div>',unsafe_allow_html=True)
    with st.container(border=True,key='planning'):
        saved=st.session_state.get('proposal_request',{})
        starting,broker_column=st.columns([1.15,1],gap='large')
        with starting:mode=st.radio('Da dove parti?',['Inizio da zero','Ho già investimenti'],horizontal=True,index=1 if saved.get('mode')=='existing' else 0,key='journey_mode')
        assets=data['assets'] if data else []
        byid={a['asset_id']:a for a in assets};bylabel={a['exposure']:human_label(a['exposure'],a['label']) for a in assets}
        broker_options=(data or {}).get('brokers') or [{'id':'trade_republic','label':'Trade Republic · ordini singoli','available':True,'note':''}]
        broker_map={b['id']:b for b in broker_options}
        groups={}
        for plan in broker_options:groups.setdefault(plan.get('broker',plan['label'].split(' · ')[0]),[]).append(plan['id'])
        representatives=[ids[0] for ids in groups.values()]
        saved_plan=saved.get('broker_profile','trade_republic')
        representative=next((ids[0] for ids in groups.values() if saved_plan in ids),representatives[0])
        with broker_column:selected_broker=st.selectbox('Quale broker utilizzi?',representatives,index=representatives.index(representative),format_func=lambda x:broker_map[x].get('broker',broker_map[x]['label']),key='broker_profile')
        plans=next(ids for ids in groups.values() if selected_broker in ids)
        with broker_column:broker=st.selectbox('Quale piano hai nel tuo conto?',plans,index=plans.index(saved_plan) if saved_plan in plans else 0,format_func=lambda x:broker_map[x]['plan'],key='selected_plan_'+selected_broker) if len(plans)>1 else selected_broker
        broker_info=broker_map[broker]
        update=broker_info.get('refresh',{})
        if update.get('checked_at'):
            checked=update['checked_at'][:10];following=(update.get('next_check_at') or '')[:10]
            if update['status']=='late':
                st.warning('Il controllo automatico dei broker è in ritardo. Il gestore riceve gli avvisi del servizio cloud; le condizioni già scadute non vengono usate per nuove proposte.')
            elif update['status']=='retry_pending':
                st.warning('L’ultimo controllo di alcune fonti di questo broker non è riuscito. Nuovo tentativo automatico previsto entro il '+following+'. '+('Le condizioni ancora valide restano utilizzabili.' if broker_info.get('available') else 'Le nuove proposte per questo piano sono sospese finché la verifica non riesce. Puoi scegliere un altro broker.'))

        if broker_info.get('tariff') or broker_info.get('note') or update.get('checked_at'):
            with st.expander('Tariffe e verifiche del broker'):
                if broker_info.get('note'):st.write(broker_info['note'])
                if update.get('checked_at'):st.write('Tariffe e disponibilità: controllo automatico del '+checked+'. Prossimo controllo entro il '+following+'.')
                if broker_info.get('tariff'):
                    tariff=broker_info['tariff'];st.markdown('[Tariffa ufficiale]('+tariff['source']+') · Verificata il '+tariff['source_checked_on']+'. Spread e condizioni del conto da confermare.')
        terms_confirmation=st.checkbox('Confermo di possedere questo piano e di rispettare i requisiti della tariffa selezionata',key='confirm_terms_'+broker) if broker_info.get('requires_account_terms_confirmation') else True
        if broker_info.get('account_costs'):
            with st.expander('Costi del conto e condizioni del piano'):
                costs=broker_info['account_costs']
                if 'monthly_eur' in costs:st.write('Canone ordinario del conto: '+euros(float(costs['monthly_eur']))+' al mese, separato dai costi degli ordini simulati.')
                if costs.get('waiver'):st.write('Possibile riduzione del canone: '+costs['waiver']+'. Verifica i requisiti nel conto.')
                replay=broker_info.get('additional_services',{}).get('replay')
                if replay:
                    st.write('Replay: '+', '.join(euros(float(cost))+' per un paniere fino a '+count+' ETF' for count,cost in replay['base_basket_execution_eur'].items())+'. Costi per rata; il PAC programmato non è simulato qui.')
                    st.markdown('[Condizioni Replay]('+replay['source']+')')
                st.write('Il calcolo considera ordini singoli in euro. PAC, altri mercati, cambi valuta e condizioni personali richiedono un’analisi distinta.')
        assets=[a for a in assets if a.get('broker_availability',{}).get(broker,{}).get('status')!='unsupported_product']
        byid={a['asset_id']:a for a in assets};bylabel={a['exposure']:human_label(a['exposure'],a['label']) for a in assets}
        picked=[];account=None;invalid_account=False
        holding_byid={a['asset_id']:a for a in ((data or {}).get('assets') or [])}
        if mode=='Ho già investimenti':
            with st.container(border=True):
                st.write('Inserisci le quantità che possiedi, non il loro valore in euro. Non accederemo al tuo conto.')
                held=st.multiselect('Quali strumenti possiedi?',list(holding_byid),format_func=lambda x:f"{holding_byid[x]['ticker']} · {holding_byid[x]['name']}",default=[k for k in saved.get('account',{}).get('positions',{}) if k in holding_byid],key='held_ids')
                positions={}
                for ident in held:positions[ident]=st.number_input(f"Quantità di {holding_byid[ident]['ticker']}",min_value=0.,value=float(saved.get('account',{}).get('positions',{}).get(ident,1.)),step=.00000001,format='%.8f',key='held_q_'+holding_byid[ident]['isin'])
                cash=st.number_input('Denaro ancora da investire nel conto (€)',min_value=0.,value=float(saved.get('account',{}).get('cash',0.)),step=100.,key='account_cash')
                account={'currency':'EUR','cash':cash,'positions':positions}
                st.write('Se possiedi uno strumento fuori catalogo, occorre valutarlo separatamente: non lo omettiamo dal conto.')
                invalid_account=st.checkbox('Possiedo anche strumenti non presenti in questo elenco',value=any(q>0 and k not in holding_byid for k,q in saved.get('account',{}).get('positions',{}).items()),key='other_holdings')
                if invalid_account:st.info('Questa proposta non può rappresentare il conto completo. Prima va verificata anche quella parte: non generiamo pesi ignorandola.')
        feedback=apply_pending(data,broker)
        if feedback:st.session_state['catalog_selection_feedback']=feedback
        with st.expander('Vuoi scegliere tu le aree o gli strumenti?',expanded=bool(st.session_state.get('custom_areas'))):
            custom=st.toggle('Scelgo i singoli ETF da confrontare',key='custom_areas',**({} if 'custom_areas' in st.session_state else {'value':bool(saved.get('asset_ids'))}))
            selected_ids=st.multiselect('Quali strumenti vuoi considerare?',list(byid),format_func=lambda x:f"{byid[x]['ticker']} · {byid[x]['name']}",default=None if 'selected_etfs_'+broker in st.session_state else [i for i in saved.get('asset_ids',[]) if i in byid],key='selected_etfs_'+broker,placeholder='Cerca per nome o ticker') if custom else []
            if custom:st.write('Ottimizziamo soltanto su questi strumenti. Puoi scegliere più ETF della stessa categoria; alcuni possono ricevere peso zero.')
            if assets:
                with st.expander('Cosa contengono questi strumenti?'):
                    learn=st.selectbox('Conosci uno strumento',list(byid),format_func=lambda x:f"{byid[x]['ticker']} · {byid[x]['name']}",key='learn_etf_'+broker)
                    fund_card(byid[learn],broker)
            upload=st.file_uploader('Hai già un documento KID? Puoi caricarlo qui.',type=['pdf'],max_upload_size=10,key='kid_upload',help='È il documento che riassume caratteristiche, rischi e costi dello strumento.')
            if upload and st.button('Leggi il documento',key='read_kid'):
                try:
                    pdf=upload.getvalue();isin=find_isin(pdf);verification=service().inspect_kid({'isin':isin,'pdf_base64':base64.b64encode(pdf).decode()})
                    st.session_state['kid_result']=verification
                    st.session_state['kid_pdf_sha']=hashlib.sha256(pdf).hexdigest()
                except (ServiceError,ValueError,OSError) as exc:st.error('Non riusciamo a verificare questo documento. Controlla che sia il KID ufficiale e leggibile dello strumento.')
            kid=st.session_state.get('kid_result')
            if kid and upload and st.session_state.get('kid_pdf_sha')==hashlib.sha256(upload.getvalue()).hexdigest():
                if kid['eligible_for_planning'] and kid['asset_id'] in byid:
                    st.success(f"Documento ufficiale riconosciuto: {byid[kid['asset_id']]['name']}.")
                    if st.checkbox('Includi questo strumento tra le mie scelte',key='use_kid'):picked.append(kid['asset_id'])
                else:st.info('Il documento è stato letto, ma richiede una verifica ufficiale prima che lo strumento possa essere usato. Non è stato aggiunto alla proposta.')
            if st.button('Azzera la scelta da documento',key='clear_kid'):
                st.session_state.pop('kid_result',None);st.session_state.pop('use_kid',None);st.rerun()
        selected=list(dict.fromkeys([*(selected_ids if custom else []),*picked]))
        unknown=[i for i in selected if byid[i].get('broker_availability',{}).get(broker,{}).get('status')=='needs_account_confirmation']
        confirmation=st.checkbox('Ho verificato nel mio conto che tutti gli ISIN scelti sono disponibili sulla sede indicata e quotati in euro',key='confirm_availability_'+broker) if unknown else False
        selection_block=bool((custom and not selected) or (unknown and not confirmation))
        automatic_available=any(a.get('broker_availability',{}).get(broker,{}).get('status')=='public_listed' or (broker=='trade_republic' and 'broker_availability' not in a) for a in assets)
        if not custom and not automatic_available:selection_block=True
        if not terms_confirmation:selection_block=True
        with st.form('investment_preferences',border=False):
            l,r=st.columns([1,1],gap='large')
            with l:
                st.markdown('<div class="step-label"><span class="step-number">1</span>Il tuo punto di partenza</div>',unsafe_allow_html=True)
                amount=st.number_input('Quanto vorresti investire? (€)' if mode=='Inizio da zero' else 'Quanto vuoi aggiungere? (€)',min_value=1. if mode=='Inizio da zero' else 0.,value=float(saved.get('capital',10000.)) if mode=='Inizio da zero' else float(saved.get('contribution',100.)),step=100.,key='amount_'+str(mode=='Inizio da zero'))
                horizon=st.number_input('Per quanti anni pensi di investire?',min_value=1,max_value=50,value=int(saved.get('horizon_years',5)),step=1,key='horizon')
            with r:
                st.markdown('<div class="step-label"><span class="step-number">2</span>Il tuo rapporto con il rischio</div>',unsafe_allow_html=True)
                profile=st.radio('Se il valore del tuo investimento cambia…',list(PROFILES),index=list(PROFILES).index(saved.get('profile','bilanciato')),format_func=lambda x:PROFILES[x][0],key='risk_profile',help='È una preferenza iniziale per confrontare le proposte, non una valutazione completa della tua situazione finanziaria.')
            with st.expander('Personalizza i limiti della proposta'):
                cap_percent=st.number_input('Quota massima in un singolo strumento (%)',min_value=1.,max_value=100.,value=float(saved.get('max_weight',1 if saved.get('remove_etf_cap') else .65))*100,step=1.,key='max_weight_percent',help='Per esempio, 40 significa che ogni strumento può pesare al massimo il 40%. A 100 non poni un limite generale; restano i limiti del profilo, dei temi e delle materie prime.')
                if custom and selected and len(selected)*cap_percent<100-1e-8:st.info('Con '+str(len(selected))+' strumenti e questo limite non puoi investire il 100%: scegli più strumenti oppure aumenta il limite.')
            if not data:st.warning('Proposta non disponibile: '+st.session_state.get('data_block_reason','I dati richiedono una verifica.'))
            if invalid_account:st.warning('Proposta non disponibile: il conto contiene strumenti fuori catalogo. Non possiamo ignorarli nel calcolo.')
            if custom and not selected:st.warning('Scegli almeno uno strumento per creare la proposta.')
            if unknown and not confirmation:st.warning('Conferma la disponibilità degli ISIN scelti nel tuo conto prima di continuare.')
            if not custom and not automatic_available:st.warning('Per questo piano scegli i singoli strumenti e confermane sede e quotazione in euro nel tuo conto.')
            if not terms_confirmation:st.warning('Conferma i requisiti del piano nel tuo conto prima di continuare.')
            if not broker_info.get('available',True):st.warning('Questo piano attende la verifica delle tariffe. I tentativi automatici sono attivi; puoi scegliere un altro piano o tornare più tardi. Nessun comando da terminale richiesto.')
            submitted=st.form_submit_button('Crea la mia proposta',type='primary',width='stretch',disabled=not data or invalid_account or selection_block or not broker_info.get('available',True))
        data_controls()
    request={'mode':'new' if mode=='Inizio da zero' else 'existing','profile':profile,'horizon_years':horizon,'max_weight':cap_percent/100}
    if mode=='Inizio da zero':request['capital']=amount
    else:request.update(account=account,contribution=amount)
    request['broker_profile']=broker
    if broker_info.get('requires_account_terms_confirmation'):request['account_terms_confirmed']=terms_confirmation
    if custom or picked:request['asset_ids']=selected
    if unknown and confirmation:request['confirmed_asset_ids']=unknown
    if submitted:
        try:
            with st.spinner('Confrontiamo strumenti, rischi e costi. Può servire qualche istante…'):
                proposal=service().plan(request)
            st.session_state['proposal']=proposal;st.session_state['proposal_request']=request;st.session_state.pop('proposal_error',None)
        except ServiceError as exc:
            st.session_state['proposal_error']=friendly_error(exc.code);st.session_state['proposal_error_code']=exc.code
        except (OSError,ValueError,TypeError,KeyError):st.session_state['proposal_error']='La proposta non è disponibile in questo momento. Nessun acquisto è stato effettuato.'
    if st.session_state.get('proposal_error'):st.error(st.session_state['proposal_error'])
    if st.session_state.get('proposal') and invalid_account:
        st.info('La proposta precedente è nascosta: non include tutti gli strumenti che possiedi.')
    if st.session_state.get('proposal') and not invalid_account:
        old_request=st.session_state['proposal_request']
        if fingerprint(old_request)!=fingerprint(request):st.info('Hai modificato le preferenze. La proposta qui sotto resta quella precedente: premi “Crea la mia proposta” per aggiornarla.')
        render_result(st.session_state['proposal'],old_request)
    feedback=st.session_state.pop('catalog_selection_feedback',None)
    if feedback:st.success(feedback+' Puoi continuare a esplorare il catalogo o tornare al modulo per creare la proposta.')
    query=st.text_input('Cerca nel catalogo',placeholder='Nome, ticker, ISIN o area di investimento',key='catalog_search') if data else ''
    filtered=filter_catalog(data,query)
    if data and query and not filtered.get('assets'):st.info('Nessuno strumento corrisponde alla ricerca. Prova con un nome, un ticker o un ISIN diverso.')
    spotlight=catalog_spotlight(filtered,selected)
    if spotlight:
        open_asset=render_catalog_carousel(spotlight)
        catalog_rows={a['asset_id']:a for a in data['assets']}
        if isinstance(open_asset,str) and open_asset in catalog_rows:instrument_dialog(catalog_rows[open_asset],broker,selected)
    link(method,label='Scopri il metodo e le fonti',icon=':material/lightbulb:')
    footer()


def strategy_statistics(proposal,request=None):
    """Historical context beside the allocation it describes."""
    try:
        with st.spinner('Prepariamo lo storico della tua strategia, mantenendo le scelte della proposta…'):
            report=service().proposal_performance(proposal['id'])
    except (ServiceError,OSError,ValueError,TypeError,KeyError):
        st.info('Non è disponibile uno storico coerente con tutti gli strumenti e i parametri della tua proposta. Non mostriamo al suo posto i risultati di un altro portafoglio.')
        return
    if report.get('status')!='ok' or report.get('proposal_id')!=proposal['id']:
        st.error('Il confronto non corrisponde alla proposta selezionata. Crea nuovamente la proposta e riprova.')
        return
    spec=report['strategy'];c=report['result']
    methods={'rolling_independent':'Finestra mobile · classico','rolling_markov':'Finestra mobile · Markov','expanding_independent':'Campione espansivo · classico','expanding_markov':'Campione espansivo · Markov'}
    method_name=methods[spec['window']+'_'+spec['dynamics']]
    st.subheader('La strategia del tuo percorso')
    st.write(f"**{spec['profile']['name'].capitalize()} · {method_name}**")
    limit='nessun limite generale per ETF' if spec['max_weight']==1 else f"limite generale per ETF {percent(spec['max_weight'])}"
    st.write(f"Simulazione con un capitale iniziale di **{euros(spec['capital'])}**.")
    month_names=('gennaio','febbraio','marzo','aprile','maggio','giugno','luglio','agosto','settembre','ottobre','novembre','dicembre')
    def month_label(value):
        d=date.fromisoformat(value);return f"{month_names[d.month-1]} {d.year}"
    period=f"Lo storico disponibile copre {report['complete_months']} mesi, da {month_label(report['start'])} a {month_label(report['end'])}."
    st.markdown('<div class="history-period-note"><p>'+html.escape(period)+'</p><p class="history-promise"><strong>I rendimenti del passato non sono una garanzia per il futuro.</strong></p></div>',unsafe_allow_html=True)
    a,b=st.columns(2)
    cost,d=st.columns(2)
    a.metric('Variazione nel periodo',percent(c['total_net_return']),help='Variazione nell’intero periodo della simulazione, con il capitale della proposta.')
    b.metric('Oscillazioni annualizzate',percent(c['annualized_volatility_daily']),help='Quanto il valore ha oscillato; non è una perdita massima prevista.')
    cost.metric('Calo massimo osservato',percent(c['maximum_drawdown_daily']),help='La discesa più ampia da un massimo precedente nella simulazione.')
    d.metric('Costi simulati',euros(c['trading_cost'],2))
    frame=pd.DataFrame([{'Data':r['date'],'Valore':r['value']} for r in c['daily']])
    if not frame.empty:
        baseline=float(frame['Valore'].min())
        base=alt.Chart(frame).encode(x=alt.X('Data:T',title=None),y=alt.Y('Valore:Q',title='Valore simulato (€)',scale=alt.Scale(zero=False)),tooltip=[alt.Tooltip('Data:T',title='Data',format='%d/%m/%Y'),alt.Tooltip('Valore:Q',title='Valore simulato (€)',format=',.2f')])
        fill=base.mark_area(color=alt.Gradient(gradient='linear',stops=[alt.GradientStop(color=palette()[0],offset=0),alt.GradientStop(color=active_theme()['paper'],offset=1)],x1=0,x2=0,y1=0,y2=1),opacity=.16).encode(y2=alt.Y2(datum=baseline))
        line=base.mark_line(strokeWidth=3,color=palette()[0])
        chart=alt.layer(fill,line).properties(height=350,background='transparent').configure_view(stroke=None).configure_axis(labelFontSize=16,titleFontSize=16,labelColor=active_theme()['muted'],titleColor=active_theme()['muted'],gridColor=active_theme()['grid'],domain=False,ticks=False,labelPadding=10,titlePadding=15).configure_legend(labelFontSize=16,titleFontSize=16)
        st.altair_chart(chart,width='stretch')
    if (request or {}).get('mode')=='existing':
        st.write('Per il confronto partiamo dall’equivalente del patrimonio attuale, come nuovo investimento storico. Non ricostruiamo versamenti e operazioni personali passati.')
    with st.expander('Quali scelte sono state mantenute?'):
        st.write(f"Orizzonte di investimento: {spec['horizon_years']:g} anni; {limit}.")
        st.write(f"Avversione al rischio del profilo: {spec['profile']['gamma']}.")
        st.write('Strumenti candidati, inclusi quelli che oggi hanno peso zero: '+', '.join(a.split('|')[2] for a in spec['assets'])+'.')
        fee_description=spec.get('fee_description') or euros(spec['fee'])+' per operazione'
        st.write(f"Costi dello stesso scenario: {fee_description} e differenza ipotizzata tra prezzo di acquisto e vendita {str(spec['spread_bps']/100).replace('.',',')}%.")
        st.write('Il limite generale per ETF e i limiti complessivi del profilo sono gli stessi della proposta. Le spese annue del fondo sono già incorporate nei rendimenti.')
        if spec.get('inflation') is not None:st.write('L’ipotesi di inflazione della proposta è usata nel criterio di scelta dei pesi. I risultati storici qui mostrati restano nominali, in euro.')
    with st.expander('Come leggere metodi e numeri'):
        st.write('**Finestra mobile:** usa un numero limitato di mesi recenti. **Campione espansivo:** aggiunge i nuovi dati mantenendo anche quelli iniziali.')
        st.write('**Classico:** stima il contesto economico dai dati disponibili. **Markov:** considera anche la probabilità di passare da un contesto a un altro.')
        st.write('I calcoli vengono aggiornati ogni mese usando informazioni disponibili prima della decisione. L’orizzonte scelto serve al calcolo dei pesi; non allunga artificialmente il periodo storico disponibile.')
    with st.expander('Stime e dettagli della proposta attuale'):
        st.write('Stime annue del modello, separate dai risultati storici e non garantite:')
        st.write(f"Rendimento stimato: {percent(proposal['annual_expected_return'])} · Oscillazioni stimate: {percent(proposal['annual_volatility'])}")
        st.write(f"Dati dei prezzi del {proposal['methodology']['price_date']}. Informazioni per la stima disponibili prima del {proposal['methodology']['information_before']}.")
        st.json(proposal['coverage'],expanded=False)
        st.download_button('Scarica i dettagli della proposta',json.dumps(proposal,indent=2,ensure_ascii=False),file_name='io_investo_proposta_dettagli.json',mime='application/json')
    with st.expander('Limiti del confronto'):
        st.write(f"Sedute effettive: {report['first_execution']} → {report['final_valuation']}. Strumenti considerati: {len(spec['assets'])}.")
        if report['period_shortened']:st.write('Il periodo mostrato è quello coperto da tutti gli strumenti scelti, con uno storico iniziale sufficiente per stimare il modello.')
        if report.get('model_unavailable_months'):
            st.write(f"In {len(report['model_unavailable_months'])} mesi i segnali non erano sufficientemente disponibili: il test usa la regola prudente di mantenimento o ripristino dei limiti del profilo, senza inventare nuove previsioni.")
        st.write('Questi risultati descrivono una simulazione passata, non il rendimento futuro della proposta né la performance reale del tuo conto. I pesi vengono ricalcolati ogni mese: non applichiamo al passato i pesi scelti oggi.')
        st.write('Gli strumenti sono quelli selezionati oggi e restano fissi nel test: la scelta retrospettiva può introdurre distorsioni. Non è un confronto finale indipendente.')
        st.write('Le quotazioni sono gli storici attualmente archiviati, non tutte le loro revisioni storiche. Le composizioni correnti non sono applicate retroattivamente e le condizioni di esecuzione restano ipotetiche.')
    st.download_button('Scarica le statistiche della mia strategia',json.dumps(report,indent=2,ensure_ascii=False),file_name='io_investo_statistiche_strategia.json',mime='application/json')



def advanced():
    st.markdown('<div class="kicker">Le operazioni della strategia</div>',unsafe_allow_html=True)
    st.title('Statistiche avanzate')
    st.write('Lo storico completo delle operazioni simulate per la strategia della tua ultima proposta, con quantità, volumi e costi.')
    link(home,label='Torna al tuo percorso',icon=':material/arrow_back:')
    proposal=st.session_state.get('proposal')
    if not proposal:
        st.info('Prima crea una proposta in “Il tuo percorso”. Lo storico sarà collegato a quella scelta.')
        footer();return
    try:
        with st.spinner('Ricostruiamo le operazioni registrate dalla simulazione…'):
            history=service().proposal_transactions(proposal['id'])
        if history.get('status')!='ok' or history.get('proposal_id')!=proposal['id'] or history.get('simulation') is not True:raise ValueError('Mismatched transaction history')
    except (ServiceError,OSError,ValueError,TypeError,KeyError):
        st.info('Lo storico coerente con questa proposta non è disponibile. Non lo sostituiamo con le operazioni di un altro portafoglio.')
        footer();return
    st.info('Sono operazioni della simulazione storica, non transazioni effettuate sul tuo conto. Nessun ordine è stato inviato al broker.')
    st.write(f"Proposta del {proposal['as_of']} · Profilo {history['profile']} · Periodo simulato {history['start']} → {history['end']}.")
    totals=history['totals'];a,b=st.columns(2)
    c,d=st.columns(2)
    a.metric('Operazioni simulate',str(totals['orders']))
    b.metric('Volume totale scambiato',euros(totals['volume_eur'],2))
    c.metric('Commissioni simulate',euros(totals['commissions_eur'],2))
    d.metric('Costi totali simulati',euros(totals['total_cost_eur'],2))
    st.write(f"Acquisti: {euros(totals['buy_volume_eur'],2)} · Vendite: {euros(totals['sell_volume_eur'],2)} · Spread: {euros(totals['spread_eur'],2)} · Cambio: {euros(totals['fx_eur'],2)}.")
    rows=history['rows'];identity=history['proposal_id']
    with st.container(border=True):
        st.subheader('Esplora le operazioni')
        instruments=sorted({r['asset_id'] for r in rows},key=lambda x:x.split('|')[2])
        chosen=st.multiselect('Strumenti',instruments,format_func=lambda x:x.split('|')[2],placeholder='Tutti gli strumenti',key='ledger_assets_'+identity)
        side=st.selectbox('Operazione',['Tutte','Acquisti','Vendite'],key='ledger_side_'+identity)
        dates=st.date_input('Periodo delle operazioni',value=(date.fromisoformat(history['start']),date.fromisoformat(history['end'])),
            min_value=date.fromisoformat(history['start']),max_value=date.fromisoformat(history['end']),key='ledger_dates_'+identity)
    if len(dates)!=2:
        st.info('Seleziona entrambe le date per vedere le operazioni del periodo.')
        footer();return
    selected=[r for r in rows if (not chosen or r['asset_id'] in chosen) and (side=='Tutte' or r['side']==('BUY' if side=='Acquisti' else 'SELL')) and str(dates[0])<=r['date']<=str(dates[1])]
    st.write(f"**{len(selected)} operazioni visualizzate su {len(rows)}.** I totali in alto si riferiscono all’intero periodo.")
    if selected:
        frame=pd.DataFrame([{'Data':r['date'],'Strumento':r['ticker'],'Operazione':'Acquisto' if r['side']=='BUY' else 'Vendita',
            'Quantità simulate':r['quantity_model_units'],'Prezzo simulato (€)':r['execution_price_eur'],'Controvalore (€)':r['execution_value_eur'],
            'Commissioni (€)':r['commission_eur'],'Spread (€)':r['spread_cost_eur'],'Cambio (€)':r['fx_cost_eur'],
            'Costi totali (€)':r['total_cost_eur'],'Flusso di cassa (€)':r['cash_flow_eur']} for r in selected])
        st.dataframe(frame,hide_index=True,width='stretch',column_config={'Quantità simulate':st.column_config.NumberColumn(format='%.8f'),**{k:st.column_config.NumberColumn(format='%.2f') for k in frame.columns if '(€)' in k}})
        st.write(f"Volume filtrato: {euros(sum(r['execution_value_eur'] for r in selected),2)} · Costi filtrati: {euros(sum(r['total_cost_eur'] for r in selected),2)}.")
    else:st.info('Nessuna operazione corrisponde ai filtri selezionati.')
    with st.expander('Come leggere volumi e costi'):
        st.write('Il volume somma acquisti e vendite: non indica il capitale investito o il rendimento. I costi totali comprendono commissioni, spread e cambio; le spese annue dei fondi sono già nei prezzi.')
        st.write('Le quantità frazionate sono teoriche. Il prezzo include già lo spread, che non viene addebitato due volte.')
    with st.expander('Decisioni mensili, inclusi i mesi senza operazioni'):
        st.dataframe(pd.DataFrame([{'Data':r['date'],'Decisione':'Mantieni' if r['decision']=='HOLD' else 'Ribilancia','Operazioni':r['orders'],
            'Volume (€)':r['volume_eur'],'Costi (€)':r['cost_eur'],'Segnale macro':'Disponibile' if r['model_status']=='ok' else 'Regola prudente per segnale non disponibile'} for r in history['months']]),hide_index=True,width='stretch')
    st.download_button('Scarica operazioni visualizzate (CSV)',export_csv(selected).encode('utf-8-sig'),file_name='io_investo_operazioni.csv',mime='text/csv')
    st.download_button('Scarica storico completo (JSON)',json.dumps(history,indent=2,ensure_ascii=False),file_name='io_investo_storico_simulato.json',mime='application/json')
    footer()


def method():
    st.markdown('<div class="kicker">Il metodo, senza formule</div>',unsafe_allow_html=True)
    st.title('Capire cosa c’è dietro.')
    st.write('Un ETF raccoglie più investimenti in un unico strumento. Per alcune materie prime si usano invece ETC, con caratteristiche diverse.')
    for number,title,text in [('1','Partiamo dalle tue preferenze','Importo, tempo a disposizione e rapporto con le oscillazioni ci aiutano a costruire una proposta da confrontare. Il profilo scelto qui non sostituisce una valutazione completa della tua situazione.'),('2','Confrontiamo strumenti e costi','Usiamo prezzi disponibili, documenti ufficiali e condizioni pubbliche del broker. Controlliamo anche quando fondi diversi contengono molti degli stessi titoli.'),('3','Ti mostriamo una distribuzione','L’analisi considera contesto economico, rischio e costi. Non obbliga a comprare tutti gli strumenti disponibili e può suggerire di mantenere le posizioni attuali.'),('4','La decisione rimane tua','Puoi scegliere altri strumenti del catalogo, modificare le preferenze o prenderti tempo. Non ci colleghiamo al conto per effettuare operazioni.')]:
        with st.container(border=True):st.subheader(number+' · '+title);st.write(text)
    st.subheader('Fonti e limiti del servizio')
    st.write('Non creiamo nuovi risultati con fonti scadute e non trasformiamo dati mancanti in costi pari a zero. La disponibilità nell’elenco pubblico del broker va confermata nel conto, insieme a prezzi, frazioni e costi effettivi.')
    st.write('Le condizioni possono differire tra un acquisto singolo e un piano di accumulo. I costi di gestione del fondo sono già nel suo valore; le imposte non sono calcolate nella proposta.')
    link(home,label='Inizia il tuo percorso',icon=':material/arrow_forward:')
    link(advanced,label='Esplora le statistiche avanzate',icon=':material/query_stats:')
    footer()


def main():
    setup()
    pages={'home':st.Page(home,title='Il tuo percorso',icon=':material/auto_awesome:',default=True,url_path='percorso'),'method':st.Page(method,title='Come funziona',icon=':material/lightbulb:',url_path='metodo'),'advanced':st.Page(advanced,title='Statistiche avanzate',icon=':material/query_stats:',url_path='statistiche')}
    st.session_state['_navigation_pages']=pages
    page=st.navigation(list(pages.values()),position='top')
    page.run()
