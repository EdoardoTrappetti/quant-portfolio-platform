"""Base benchmark and petrol/sage preview; appearance never enters financial inputs."""
import html
import re

THEMES = {
    'Base': {
        'description': 'Viola morbido, sfondi caldi e dettagli salvia.',
        'ink': '#382d40', 'muted': '#6b5e70', 'accent': '#7255a5', 'accent2': '#567563',
        'paper': '#fcfaf7', 'soft': '#eee7f5', 'soft2': '#f5f0f7', 'line': '#e4dde5', 'grid': '#ece5ee', 'radius': '26px',
        'palette': ['#7255a5','#6e9184','#b4889b','#6f8eab','#b69a62','#8c7c9a','#59877f','#a1b5a2','#b77f70','#7c8aa4'],
    },
    'Petrolio e salvia': {
        'description': 'Blu petrolio, verde salvia e bianco caldo.',
        'ink': '#173e4b', 'muted': '#526974', 'accent': '#145b70', 'accent2': '#52745e',
        'paper': '#fbfaf6', 'soft': '#e7f0f2', 'soft2': '#eef4f5', 'line': '#d2dfe2', 'grid': '#dfe8ea', 'radius': '26px',
        'palette': ['#145b70','#83a58d','#748fa3','#b6a170','#65857b','#94a7b3','#9b8a6c','#466e77','#b7c3ad','#7c9a92'],
    },
}
DEFAULT_THEME = 'Petrolio e salvia'
RISK_MESSAGE = 'Investire i tuoi risparmi può essere rischioso. Cerchiamo di ridurre quel rischio con scelte più consapevoli, senza poterlo eliminare o garantire risultati.'


def theme_variables(name):
    theme=THEMES.get(name,THEMES[DEFAULT_THEME])
    return ':root {'+';'.join('--'+k+':'+v for k,v in theme.items() if isinstance(v,str) and k!='description')+';}'


# Keep the benchmark CSS unchanged, including small decorative details and motion.
# This map recolors only literal colors; layout, content and animations are shared.
PETROL_COLORS = {
 '382d40':'173e4b','6b5e70':'526974','7255a5':'145b70','567563':'52745e',
 'fcfaf7':'fbfaf6','eee7f5':'e7f0f2','f5f0f7':'eef4f5','e4dde5':'d2dfe2','ece5ee':'dfe8ea',
 'eee5f1':'dfece5','7d60ab':'287489','62458f':'104657','e8dfec':'d7e3dd',
 'f0e5f7':'dcebe5','f6f0f8':'edf3ef','f5f5ee':'f8f6ec','e2d4ef':'d0e4dd',
 'f1edf3':'edf2ec','e0d7e5':'d4e0d7','5a4267':'355c55','baa5ca':'a4c0af',
 '9c87af':'6a9992','a08bae':'759b93','8d799c':'6f948d','65596c':'526974',
 '9bb2a0':'8aa58b','8264a8':'145b70','bca9ce':'acc6bb','b69cc9':'91aa93',
 'd7cbdc':'ccdbd0','b9a7ce':'97b5ac','e1d7e8':'d2e0d8','dcd0e8':'c8dad0',
 'f3edf8':'eaf1ec','fffdfb':'fffdf8','faf8fc':'f5f7ef','f1ede8':'e9f0f1',
 'd5c7e4':'c0d3ca','e5dfd9':'d2dfe2','f1ebf4':'eef4f5',
}


def theme_styles(css,name):
    """Render the preserved Base design or the petrol and sage variant."""
    name=name if name in THEMES else DEFAULT_THEME
    if name!='Base':
        def recolor(match):
            prefix,color,alpha=match.groups()
            return prefix+PETROL_COLORS.get(color.lower(),color)+(alpha or '')
        css=re.sub(r'(#|%23)([a-fA-F0-9]{6})([a-fA-F0-9]{2})?',recolor,css)
        css=re.sub(r'#fff\b','#fffdf9',css,flags=re.I)
        css+='''
        /* A larger petrol surface, balanced by warm white cards and sage accents. */
        .hero {background:linear-gradient(125deg,#123e4e,#1b596b);border-color:#1b596b;}
        .hero-title {color:#fffdf9!important;}
        .hero-title .hero-emphasis {color:#b4d2c4!important;}
        .hero .kicker {color:#b8d0bc;}
        .hero-copy {color:#f0f3ef;}
        .hero-secondary {color:#fffdf9!important;text-decoration-color:#b4d2c4;}
        .hero-reassurance {color:#e0eae5;}
        .hero .hero-action {background:#fffdf9;color:#164b5b!important;}
        .hero .hero-action:hover {background:#e5efea;}
        .st-key-planning {border-top:4px solid var(--accent)!important;}
        .catalog-spotlight {background:#e9f0f1;}
        '''
    return css+native_theme_styles(name)+theme_variables(name)


def native_theme_styles(name):
    """Use semantic controls for both React Aria and older Streamlit widgets."""
    control='#f1ebf4' if name=='Base' else '#eef4f5'
    return """
    [data-testid^="stBaseButton-primary"] {background:var(--accent)!important;border-color:var(--accent)!important;color:#fff!important;}
    [data-testid^="stBaseButton-primary"]:hover:not(:disabled) {filter:brightness(.92);}
    [data-testid^="stBaseButton-primary"]:disabled {opacity:.55;}
    [data-testid="stNumberInputContainer"],
    [data-testid="stSelectbox"] [role="group"],
    [data-testid="stMultiSelect"] [role="group"],
    [data-baseweb="input"],[data-baseweb="base-input"],[data-baseweb="select"]>div {background:CONTROL!important;color:var(--ink)!important;border-color:var(--line)!important;}
    [data-testid="stNumberInputField"],
    [data-testid="stNumberInputStepUp"],[data-testid="stNumberInputStepDown"],
    [data-testid="stSelectbox"] input[role="combobox"],
    [data-testid="stSelectbox"] button,
    [data-testid="stMultiSelect"] input,
    [data-testid="stTextInput"] input,[data-testid="stDateInput"] input {background:CONTROL!important;color:var(--ink)!important;}
    [data-testid="stNumberInputContainer"]:focus-within,
    [data-testid="stSelectbox"] [role="group"]:focus-within {border-color:var(--accent)!important;outline-color:var(--accent)!important;}
    [role="listbox"],[role="option"],[data-baseweb="popover"],[data-baseweb="menu"] {background:var(--paper)!important;color:var(--ink)!important;}
    [role="option"][aria-selected="true"],[role="option"][data-focused="true"],
    [data-baseweb="menu"] [aria-selected="true"],[data-baseweb="tag"] {background:var(--soft)!important;color:var(--ink)!important;}
    [data-testid="stRadioOption"][data-selected="true"]>div>div:first-child,
    [data-baseweb="radio"]:has(input:checked)>div:first-child {background-color:var(--accent)!important;border-color:var(--accent)!important;}
    [data-testid="stPopoverButton"] {color:var(--ink);border-color:var(--line);}
    [data-testid="stPopoverButton"]:hover,[data-testid="stPopoverButton"][aria-expanded="true"] {background:var(--soft)!important;border-color:var(--accent)!important;}
    [data-testid="stRadioCaption"] {opacity:1!important;}
    """.replace('CONTROL',control)



def compass():
    # Decorative orientation graphic, never a fabricated portfolio or forecast.
    # Inline vector keeps the cloud release self-contained and avoids remote fonts/assets.
    ticks=''.join(f'<path d="M160 38v{10 if i%6==0 else 5}" transform="rotate({i*7.5} 160 160)"/>' for i in range(48))
    petals=''.join(f'<g transform="rotate({i*45+22.5} 160 160)"><path class="rose-light" d="M160 {63 if i%2==0 else 105}L176 160H160Z"/><path class="rose-dark" d="M160 {63 if i%2==0 else 105}L144 160H160Z"/></g>' for i in range(8))
    return ('<div class="hero-art"><div class="art-heading">Trova la tua direzione.</div>'
            '<div class="compass-stage" aria-hidden="true"><svg class="compass" viewBox="0 0 320 320" xmlns="http://www.w3.org/2000/svg">'
            '<circle class="compass-halo" cx="160" cy="160" r="152"/>'
            '<path class="compass-guide" d="M160 0V320M0 160H320M47 47L273 273M47 273L273 47"/>'
            '<circle class="compass-ring" cx="160" cy="160" r="135"/>'
            '<circle class="compass-ring inner" cx="160" cy="160" r="106"/>'
            '<g class="compass-ticks">'+ticks+'</g><g class="cardinal">'
            '<text x="160" y="25">N</text><text x="298" y="165">E</text><text x="160" y="307">S</text><text x="22" y="165">O</text></g>'
            +petals+'<circle class="compass-hub" cx="160" cy="160" r="9"/>'
            '<circle class="compass-point" cx="279" cy="223" r="5"/>'
            '<circle class="compass-point small" cx="93" cy="43" r="3"/></svg></div>'
            '<div class="art-footer"><span>Rischio</span><span>Costi</span><span>Diversificazione</span></div></div>')



def process_preview():
    """Explain the sequence before showing any personalized investment amounts."""
    mark='<svg class="preview-compass" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="18" fill="none" stroke="currentColor" opacity=".3"/><path d="M20 5 24 16 35 20 24 24 20 35 16 24 5 20 16 16Z" fill="currentColor"/></svg>'
    steps=[('Ci dici cosa cerchi','Importo, tempo a disposizione e rapporto con il rischio.'),
           ('Confrontiamo strumenti e costi','Consideriamo il tuo broker e i dati disponibili.'),
           ('Ricevi una proposta da valutare','Quote, importi e costi, con i dettagli da approfondire.')]
    items=''.join('<li><span class="process-number" aria-hidden="true">'+str(i)+'</span><div><h3>'+title+'</h3><p>'+copy+'</p></div></li>' for i,(title,copy) in enumerate(steps,1))
    return '<aside class="process-preview"><div class="preview-heading"><div><span class="preview-eyebrow">Come funziona</span><h2>Un passo alla volta.</h2></div>'+mark+'</div><ol class="process-steps" role="list">'+items+'</ol><div class="process-reassurance">La proposta si costruisce dopo le tue risposte.</div></aside>'


def introduction():
    """One continuous headline and a plain-language explanation of the process."""
    return ('<section class="hero"><div class="hero-content"><div class="kicker">Il tuo percorso d’investimento</div>'
            '<h1 class="hero-title">Più chiarezza <span class="hero-emphasis">nelle tue scelte</span></h1>'
            '<p class="hero-copy">Parti da ciò che conta per te. Confronta strumenti, costi e rischi, '
            'poi costruisci una distribuzione da valutare con il tuo broker.</p>'
            '<div class="hero-actions"><a class="hero-action" href="#il-tuo-percorso" target="_self">Comincia da te</a>'
            '<a class="hero-secondary" href="#cosa-ti-mostriamo" target="_self">Scopri cosa puoi capire</a></div>'
            '<p class="hero-reassurance">La decisione resta tua. Qui non acquisti nulla.</p></div>'
            +process_preview()+'</section>')


def benefits():
    icons=[
        '<circle cx="24" cy="24" r="16"/><path d="M24 8V24H40M24 24L13 36"/>',
        '<path d="M14 6H34V42L29 38 24 42 19 38 14 42ZM19 15H29M19 23H29M19 31H25"/>',
        '<circle cx="19" cy="24" r="13"/><circle cx="30" cy="24" r="13"/>'
    ]
    items=[('Dove vanno i tuoi risparmi','Quote e importi, strumento per strumento.'),
           ('Quali costi stai valutando','Commissioni e spese del fondo, distinti.'),
           ('Cosa condividono i fondi','Le sovrapposizioni che possono ridurre la diversificazione.')]
    cards=[]
    for icon,(title,copy) in zip(icons,items):
        cards.append('<article class="benefit-card"><span class="benefit-icon" aria-hidden="true"><svg viewBox="0 0 48 48">'+icon+'</svg></span><div><h3>'+title+'</h3><p>'+copy+'</p></div></article>')
    return '<section class="benefit-deck" id="cosa-ti-mostriamo" aria-label="Cosa puoi capire con Io Investo">'+''.join(cards)+'</section>'


def catalog_spotlight(data,selected_ids=None):
    """All verified catalog entries, escaped for the read-only horizontal carousel."""
    if not data or not data.get('assets'):return ''
    from urllib.parse import urlsplit
    from .presentation import human_label
    assets=data['assets'];chosen=[];selected=set(selected_ids or [])
    for exposure in ('developed_equity','eurozone_government_bonds','gold','developed_small_cap_equity'):
        match=next((i for i,a in enumerate(assets) if a.get('exposure')==exposure),None)
        if match is not None and match not in chosen:chosen.append(match)
    chosen.extend(i for i in range(len(assets)) if i not in chosen)
    cards=[]
    for i in chosen:
        asset=assets[i];e=lambda key,default='':html.escape(str(asset.get(key,default)),quote=True)
        source=asset.get('kid_source') or ''
        try:valid_source=urlsplit(source).scheme.lower() in ('https','http') and bool(urlsplit(source).netloc)
        except ValueError:valid_source=False
        document=('<a href="'+html.escape(source,quote=True)+'" target="_blank" rel="noopener noreferrer">Leggi il KID</a>' if valid_source else '<span class="instrument-document-note">Documento non disponibile</span>')
        cards.append('<article class="instrument-card'+(' instrument-selected' if asset.get('asset_id') in selected else '')+'" role="listitem" data-asset-id="'+e('asset_id')+'"><div class="instrument-top"><strong>'+e('ticker')+'</strong><span>'+e('product_type','ETF')+'</span></div><h3>'+html.escape(human_label(asset.get('exposure'),asset.get('label',asset['name'])))+'</h3><p>'+e('name')+'</p><div class="instrument-actions"><button type="button" class="instrument-open" aria-label="Scopri '+e('ticker')+'">'+('Nella tua selezione' if asset.get('asset_id') in selected else 'Scopri e scegli')+'</button>'+document+'</div></article>')
    unit='strumento' if len(cards)==1 else 'strumenti'
    intro=(('Uno strumento corrisponde alla ricerca.' if len(cards)==1 else str(len(cards))+' strumenti corrispondono alla ricerca.')+' La disponibilità dipende dal broker.') if data.get('catalog_query') else 'Sfoglia tutti gli ETF e gli ETC del catalogo. La disponibilità dipende dal broker.'
    arrow=lambda path:'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+path+'"/></svg>'
    return ('<section class="catalog-spotlight" aria-labelledby="catalog-title"><div class="section-intro"><span class="kicker">Il catalogo</span><h2 id="catalog-title">Scopri gli strumenti prima di scegliere</h2><p>'+intro+'</p></div>'
        '<div class="catalog-navigation"><p id="catalog-help">Scorri le schede con il dito, il trackpad o le frecce.</p><div class="catalog-controls"><span class="catalog-position" aria-live="polite" aria-atomic="true">'+str(len(cards))+' '+unit+'</span>'
        '<button type="button" class="catalog-previous" aria-label="Strumenti precedenti" aria-controls="catalog-rail">'+arrow('m14 6-6 6 6 6')+'</button><button type="button" class="catalog-next" aria-label="Strumenti successivi" aria-controls="catalog-rail">'+arrow('m10 6 6 6-6 6')+'</button></div></div>'
        '<div id="catalog-rail" class="instrument-rail" role="region" tabindex="0" aria-label="Catalogo di '+str(len(cards))+' '+unit+'" aria-describedby="catalog-help"><div class="instrument-list" role="list">'+''.join(cards)+'</div></div></section>')
