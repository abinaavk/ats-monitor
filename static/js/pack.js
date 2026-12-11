/* Packed card grids: each card takes the first free spot in whichever column has room, instead of
   every row being as tall as its tallest card (which leaves a hole under every short card).
   A container opts in with data-pack; its CSS grid keeps defining the columns (so it still adapts to
   the width), this only sets how many 4px rows each card spans and lets the grid fill gaps densely.
   Cards keep their DOM order for keyboard and screen-reader users. */
(() => {
    const ROW = 4;
    const watched = new WeakSet();
    const sizes = new ResizeObserver(entries => {
        const boxes = new Set(entries.map(e => e.target.hasAttribute('data-pack') ? e.target : e.target.parentElement).filter(Boolean));
        boxes.forEach(layout);
    });

    function layout(box) {
        if (!box.isConnected || !box.hasAttribute('data-pack')) return;
        const style = getComputedStyle(box);
        if (style.display !== 'grid') return;
        const gap = parseFloat(box.dataset.packGap || style.columnGap) || 0;
        const single = style.gridTemplateColumns.split(' ').filter(Boolean).length < 2;
        box.classList.toggle('is-packed', !single);
        for (const card of box.children) {
            if (single || card.offsetParent === null) { card.style.gridRowEnd = ''; continue; }
            const h = card.getBoundingClientRect().height;
            card.style.gridRowEnd = 'span ' + Math.max(1, Math.ceil((h + gap) / ROW));
        }
    }

    function watch(box) {
        if (watched.has(box)) return;
        watched.add(box);
        const observe = () => { for (const card of box.children) sizes.observe(card); sizes.observe(box); layout(box); };
        new MutationObserver(observe).observe(box, { childList: true });
        sizes.observe(box);
        observe();
    }

    const scan = () => document.querySelectorAll('[data-pack]').forEach(watch);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan); else scan();
    window.atsPack = { scan, layout };
})();
