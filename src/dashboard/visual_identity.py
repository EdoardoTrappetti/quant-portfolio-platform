"""Final purple identity: appearance never enters the investment request."""
THEMES = {
    'Viola · creativo': {
        'description': 'Energico e vicino: viola, lavanda e forme morbide.',
        'ink': '#271b3d', 'muted': '#63556f', 'accent': '#7122df', 'accent2': '#9852df',
        'paper': '#fbf9fe', 'soft': '#eee4ff', 'soft2': '#f7f1ff', 'line': '#dfd4ec', 'radius': '26px',
        'palette': ['#7122df','#b66af5','#e7a8f5','#d27058','#7096cf','#318b80','#a39be6','#c9a044','#8e5bce','#83b58c'],
    },

}
DEFAULT_THEME = next(iter(THEMES))
RISK_MESSAGE = 'Investire i tuoi risparmi può essere rischioso. Cerchiamo di ridurre quel rischio con scelte più consapevoli, senza poterlo eliminare o garantire risultati.'


def theme_variables(name):
    theme=THEMES.get(name,THEMES[DEFAULT_THEME])
    return ':root {'+';'.join('--'+k+':'+v for k,v in theme.items() if isinstance(v,str) and k!='description')+';}'


def compass():
    # Native vector: crisp at mobile/desktop sizes, no remote assets or tracking.
    ticks=''.join(f'<path d="M160 37v6" transform="rotate({i*15} 160 160)"/>' for i in range(24))
    petals=''.join(f'<g transform="rotate({i*45} 160 160)"><path class="rose-light" d="M160 {66 if i%2==0 else 92}L177 160H160Z"/><path class="rose-dark" d="M160 {66 if i%2==0 else 92}L143 160H160Z"/></g>' for i in range(8))
    return '<div class="hero-art" aria-hidden="true"><svg class="compass" viewBox="0 0 320 320" xmlns="http://www.w3.org/2000/svg"><circle class="compass-ring" cx="160" cy="160" r="133"/><circle class="compass-ring inner" cx="160" cy="160" r="113"/><g class="compass-ticks">'+ticks+'</g><g class="cardinal"><text x="160" y="23">N</text><text x="303" y="165">E</text><text x="160" y="311">S</text><text x="17" y="165">O</text></g>'+petals+'<circle class="compass-hub" cx="160" cy="160" r="9"/></svg><span class="compass-caption">Trova la tua direzione.</span></div>'
