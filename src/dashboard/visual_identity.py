"""Deep blue identity preview: appearance never enters the investment request."""
THEMES = {
    'Blu profondo · petrolio': {
        'description': 'Blu profondo, sfondi chiari e accenti verde petrolio.',
        'ink': '#193b5a', 'muted': '#506779', 'accent': '#193b5a', 'accent2': '#167d8d',
        'paper': '#f7fafc', 'soft': '#e7f0f6', 'soft2': '#f0f6fa', 'line': '#d4e1ea', 'radius': '26px',
        'palette': ['#193b5a','#167d8d','#527fa3','#5ba69c','#b28b4b','#71849b','#3e6e80','#9cbeb4','#8d755a','#7393b1'],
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


def introduction():
    """One focused entry point; no sample returns or unverified market figures."""
    return ('<section class="hero"><div class="hero-content"><div class="kicker">Il tuo prossimo passo, più consapevole</div>'
            '<h1 class="hero-title">I tuoi risparmi.<br><span class="hero-emphasis">Una direzione<br class="desktop-break"> più chiara.</span></h1>'
            '<p class="hero-copy">Trasforma le tue preferenze in una proposta di investimento. '
            'Scopri come distribuire gli importi, quali strumenti valutare e quanto possono costare.</p>'
            '<a class="hero-action" href="#il-tuo-percorso" target="_self">Costruisci il tuo percorso</a>'
            '<p class="hero-reassurance">Scegli tu. Nessun acquisto automatico.</p></div>'
            +compass()+'</section>')
