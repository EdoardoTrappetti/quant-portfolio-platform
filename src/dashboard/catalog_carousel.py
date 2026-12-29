"""Read-only catalog navigation; never sends selections or trades to Python."""
import streamlit as st

JAVASCRIPT = r"""
export default function(component) {
    const host = document.createElement('div');
    host.className = 'catalog-host';
    // Python constructs this markup from escaped fields and HTTP(S)-only KID links.
    host.innerHTML = component.data.markup;
    component.parentElement.appendChild(host);
    const rail = host.querySelector('.instrument-rail');
    const previous = host.querySelector('.catalog-previous');
    const next = host.querySelector('.catalog-next');
    const position = host.querySelector('.catalog-position');
    const cards = [...host.querySelectorAll('.instrument-card')];
    const abort = new AbortController();
    let frame = 0;
    function update() {
        frame = 0;
        const bounds = rail.getBoundingClientRect();
        const visible = cards.map((card, i) => ({i, r: card.getBoundingClientRect()}))
            .filter(({r}) => r.right > bounds.left + 4 && r.left < bounds.right - 4);
        const text = visible.length ? `${visible[0].i + 1}–${visible.at(-1).i + 1} di ${cards.length}` : `${cards.length} strumenti`;
        if (position.textContent !== text) position.textContent = text;
        previous.disabled = rail.scrollLeft <= 2;
        next.disabled = rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 2;
    }
    function schedule() { if (!frame) frame = requestAnimationFrame(update); }
    function move(direction, edge = false) {
        const behavior = matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth';
        if (edge) rail.scrollTo({left: direction > 0 ? rail.scrollWidth : 0, behavior});
        else rail.scrollBy({left: direction * rail.clientWidth * .85, behavior});
    }
    previous.addEventListener('click', () => move(-1), {signal: abort.signal});
    next.addEventListener('click', () => move(1), {signal: abort.signal});
    rail.addEventListener('scroll', schedule, {passive: true, signal: abort.signal});
    rail.addEventListener('keydown', event => {
        if (event.target !== rail) return;
        if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
            event.preventDefault();
            move(['ArrowRight', 'End'].includes(event.key) ? 1 : -1, ['Home', 'End'].includes(event.key));
        }
    }, {signal: abort.signal});
    const observer = new ResizeObserver(schedule);
    observer.observe(rail);
    schedule();
    return () => {
        abort.abort();
        observer.disconnect();
        cancelAnimationFrame(frame);
        host.remove();
    };
}
"""

_carousel = st.components.v2.component('io_investo_catalog_carousel', js=JAVASCRIPT, isolate_styles=False)


def render(markup):
    """Only pass catalog_spotlight's escaped markup, never raw user HTML."""
    _carousel(data={'markup':markup},key='catalog_carousel',width='stretch',height='content')
