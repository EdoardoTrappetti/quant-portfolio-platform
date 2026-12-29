"""Soft violet and sage identity: appearance never enters the investment request."""
from collections import Counter
import html
import math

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



def catalog_preview(data):
    """Visualize catalog counts, never example allocations or invented returns."""
    mark='<svg class="preview-compass" viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="18" fill="none" stroke="currentColor" opacity=".3"/><path d="M20 5 24 16 35 20 24 24 20 35 16 24 5 20 16 16Z" fill="currentColor"/></svg>'
    if not data or not data.get('assets'):
        return ('<aside class="catalog-preview catalog-paused"><div class="preview-heading"><span>Il catalogo</span>'+mark+'</div>'
                '<h2>Stiamo verificando i dati.</h2><p>La proposta sarà disponibile al termine dei controlli.</p></aside>')
    counts=Counter()
    for asset in data['assets']:
        exposure=asset.get('exposure','')
        category=('Azioni' if 'equity' in exposure else 'Obbligazioni' if 'bond' in exposure else
                  'Materie prime' if asset.get('product_type')=='ETC' or exposure in ('gold','silver','copper','oil_wti') else 'Altri strumenti')
        counts[category]+=1
    total=sum(counts.values());circumference=2*math.pi*82;offset=0.;arcs=[];legend=[]
    for index,(label,count) in enumerate(counts.items()):
        color=THEMES[DEFAULT_THEME]['palette'][index]
        length=circumference*count/total
        arcs.append(f'<circle cx="120" cy="120" r="82" fill="none" stroke="{color}" stroke-width="22" stroke-dasharray="{max(length-6,0):.4f} {circumference-max(length-6,0):.4f}" stroke-dashoffset="{-offset:.4f}" transform="rotate(-90 120 120)"/>')
        offset+=length
        legend.append(f'<div class="catalog-category"><span class="category-dot" style="background:{color}" aria-hidden="true"></span><span>{html.escape(label)}</span><strong>{count}</strong></div>')
    brokers=list(dict.fromkeys(b.get('broker',b['label'].split(' · ')[0]) for b in data.get('brokers',[])))
    broker_text=(f'<span class="preview-brokers"><strong>{len(brokers)}</strong> broker nel percorso</span>' if brokers else '<span>Condizioni del broker da verificare</span>')
    return ('<aside class="catalog-preview"><div class="preview-heading"><div><span class="preview-eyebrow">Gli strumenti, prima delle scelte</span><h2>Un universo da esplorare.</h2></div>'+mark+'</div>'
            '<div class="catalog-visual"><svg class="catalog-ring" viewBox="0 0 240 240" role="img" aria-label="'+str(total)+' strumenti nel catalogo">'+''.join(arcs)
            +f'<text class="catalog-total" x="120" y="119" text-anchor="middle">{total}</text><text class="catalog-unit" x="120" y="145" text-anchor="middle">strumenti</text></svg>'
            '<div class="catalog-categories">'+''.join(legend)+'</div></div>'
            '<p class="catalog-explanation">Strumenti nel catalogo, non pesi di investimento.</p>'
            '<div class="preview-bottom">'+broker_text+'<span>Documenti ufficiali consultabili</span></div></aside>')


def introduction(data=None):
    """A complete first view with verified scope and a single main action."""
    return ('<section class="hero"><div class="hero-content"><div class="kicker">Il tuo percorso d’investimento</div>'
            '<h1 class="hero-title">Più chiarezza.<br><span class="hero-emphasis">Nelle tue scelte.</span></h1>'
            '<p class="hero-copy">Parti da ciò che conta per te. Confronta strumenti, costi e rischi, '
            'poi costruisci una distribuzione da valutare con il tuo broker.</p>'
            '<div class="hero-actions"><a class="hero-action" href="#il-tuo-percorso" target="_self">Comincia da te</a>'
            '<a class="hero-secondary" href="#cosa-ti-mostriamo" target="_self">Scopri cosa puoi capire</a></div>'
            '<p class="hero-reassurance">La decisione resta tua. Qui non acquisti nulla.</p></div>'
            +catalog_preview(data)+'</section>')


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


def catalog_spotlight(data):
    """A few actual catalog entries; no substitution for a personal proposal."""
    if not data or not data.get('assets'):return ''
    from .presentation import human_label
    chosen=[]
    for exposure in ('developed_equity','eurozone_government_bonds','gold','developed_small_cap_equity'):
        match=next((a for a in data['assets'] if a.get('exposure')==exposure),None)
        if match:chosen.append(match)
    if not chosen:return ''
    cards=[]
    for asset in chosen:
        e=lambda key,default='':html.escape(str(asset.get(key,default)))
        source=asset.get('kid_source')
        document=('<a href="'+html.escape(source,quote=True)+'" target="_blank" rel="noopener noreferrer">Leggi il KID</a>' if source else '')
        cards.append('<article class="instrument-card"><div class="instrument-top"><strong>'+e('ticker')+'</strong><span>'+e('product_type','ETF')+'</span></div><h3>'+html.escape(human_label(asset.get('exposure'),asset.get('label',asset['name'])))+'</h3><p>'+e('name')+'</p>'+document+'</article>')
    return ('<section class="catalog-spotlight"><div class="section-intro"><span class="kicker">Per orientarti</span><h2>Conosci gli strumenti.<br>Prima di sceglierli.</h2><p>Alcuni esempi del catalogo. La proposta dipenderà dalle tue preferenze e dal broker.</p></div>'
            '<div class="instrument-grid">'+''.join(cards)+'</div></section>')
