// Keep all content visible when scripts are disabled or reduced motion is on.
(() => {
  if (!window.anime || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const cards = document.querySelectorAll('.metrics .card');
  anime({
    targets: cards.length ? cards : document.querySelectorAll('main > .panel'),
    translateY: [10, 0], opacity: [0.45, 1], duration: 420,
    delay: (_, i) => Math.min(i, 5) * 45, easing: 'easeOutCubic',
    complete: ({animatables}) => animatables.forEach(({target}) => {
      target.style.removeProperty('transform');
      target.style.removeProperty('opacity');
    }),
  });
  anime({targets: '.fly', translateX: [-86, 0], translateY: [52, 0],
    duration: 1200, easing: 'easeOutExpo'});
  anime({targets: '#trail', strokeDashoffset: [98, 0], duration: 1650, easing: 'easeOutQuad'});
})();
