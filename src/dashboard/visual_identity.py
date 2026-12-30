"""Soft violet and sage identity: appearance never enters the investment request."""
import html

THEMES = {
    'Viola morbido · salvia': {
        'description': 'Viola morbido, sfondi caldi e dettagli salvia.',
        'ink': '#382d40', 'muted': '#6b5e70', 'accent': '#7255a5', 'accent2': '#567563',
        'paper': '#fcfaf7', 'soft': '#eee7f5', 'soft2': '#f5f0f7', 'line': '#e4dde5', 'radius': '26px',
        'palette': ['#7255a5','#6e9184','#b4889b','#6f8eab','#b69a62','#8c7c9a','#59877f','#a1b5a2','#b77f70','#7c8aa4'],
    },

}
DEFAULT_THEME = next(iter(THEMES))
RISK_MESSAGE = 'Investire i tuoi risparmi può essere rischioso. Cerchiamo di ridurre quel rischio con scelte più consapevoli, senza poterlo eliminare o garantire risultati.'


def theme_variables(name):
    theme=THEMES.get(name,THEMES[DEFAULT_THEME])
    return ':root {'+';'.join('--'+k+':'+v for k,v in theme.items() if isinstance(v,str) and k!='description')+';}'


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
