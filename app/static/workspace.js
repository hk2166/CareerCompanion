// CareerCompanion workspace — Aceternity spotlight + ReUI entrance animations
(() => {
  /* ── Entrance animations ── */
  if (window.anime && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const cards = document.querySelectorAll('.metrics .card');
    anime({
      targets: cards.length ? cards : document.querySelectorAll('main > .panel'),
      translateY: [10, 0], opacity: [0.45, 1], duration: 400,
      delay: (_, i) => Math.min(i, 5) * 50, easing: 'easeOutCubic',
      complete: ({ animatables }) => animatables.forEach(({ target }) => {
        target.style.removeProperty('transform');
        target.style.removeProperty('opacity');
      }),
    });
    // Hero SVG animations
    anime({ targets: '.fly',   translateX: [-86, 0], translateY: [52, 0], duration: 1200, easing: 'easeOutExpo' });
    anime({ targets: '#trail', strokeDashoffset: [98, 0], duration: 1600, easing: 'easeOutQuad' });
  }

  /* ── Aceternity spotlight on metric cards ── */
  document.querySelectorAll('.metrics .card').forEach(card => {
    card.addEventListener('mousemove', e => {
      const r = card.getBoundingClientRect();
      card.style.setProperty('--mx', (e.clientX - r.left) + 'px');
      card.style.setProperty('--my', (e.clientY - r.top)  + 'px');
    });
  });

  /* ── Aceternity spotlight on any .ace-spot elements ── */
  document.querySelectorAll('.ace-spot').forEach(el => {
    el.addEventListener('mousemove', e => {
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', (e.clientX - r.left) + 'px');
      el.style.setProperty('--my', (e.clientY - r.top)  + 'px');
    });
  });
})();
