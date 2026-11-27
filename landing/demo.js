'use strict';

const examples = [
  {
    question: '¿Cómo comparo varias estrategias con IA?',
    concept: 'Árbol de pensamientos.',
    answer: 'Pide tres estrategias distintas. Desarrolla cada una y explica por qué eliges una y descartas las demás.',
    channel: 'Canal de ejemplo A',
    topic: 'Árbol de pensamientos',
    time: '07:45',
  },
  {
    question: '¿Qué es un embedding?',
    concept: 'Una representación numérica.',
    answer: 'Los modelos transforman el texto en números para poder procesarlo. Esa representación es un embedding.',
    channel: 'Canal de ejemplo B',
    topic: 'Introducción a los embeddings',
    time: '00:00',
  },
  {
    question: '¿A qué se refiere el fine-tuning?',
    concept: 'Ajustar un modelo preentrenado.',
    answer: 'Se toma un modelo que ya fue entrenado y se adapta a una tarea con datos adicionales.',
    channel: 'Canal de ejemplo C',
    topic: 'Introducción a Fine-Tuning',
    time: '00:43',
  },
];

const byId = (id) => document.getElementById(id);
let activeExample = 0;
byId('next-example').addEventListener('click', () => {
  activeExample = (activeExample + 1) % examples.length;
  const example = examples[activeExample];
  const concept = document.createElement('strong');
  concept.textContent = example.concept;
  byId('demo-question').textContent = example.question;
  byId('demo-answer').replaceChildren(concept, ` ${example.answer}`);
  byId('source-channel').textContent = example.channel;
  byId('source-topic').textContent = example.topic;
  byId('source-time').textContent = example.time;
});

const normalize = (text) => text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase().trim();
const videos = Array.from(byId('demo-videos').children);
byId('demo-search').addEventListener('input', (event) => {
  const query = normalize(event.target.value);
  let count = 0;
  for (const video of videos) {
    video.hidden = !normalize(video.textContent).includes(query);
    if (!video.hidden) count++;
  }
  byId('search-status').textContent = count === 0 ? 'No se encontraron vídeos.'
    : count === 1 ? '1 vídeo de ejemplo.' : `${count} vídeos de ejemplo.`;
});

byId('run-import').addEventListener('click', () => {
  for (const step of byId('demo-steps').children) step.classList.add('is-complete');
  byId('import-status').textContent = 'Simulación completada. La videoteca de ejemplo no ha cambiado.';
});

for (const button of document.querySelectorAll('[data-copy]')) {
  button.addEventListener('click', async () => {
    const code = button.parentElement.querySelector('code');
    const status = button.parentElement.querySelector('[role=status]');
    try {
      await navigator.clipboard.writeText(code.textContent);
      status.textContent = 'Comando copiado.';
      button.textContent = 'Copiado';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = 'Comando seleccionado. Usa el atajo de teclado para copiarlo.';
      button.textContent = 'Seleccionado';
    }
  });
}

// macOS-style motion
(() => {
  const header = document.getElementById('inicio');
  // hysteresis: collapse past 60px, expand only near the very top (avoids flicker when header height changes)
  const onScroll = () => {
    if (!header) return;
    const y = window.scrollY;
    if (y > 60) header.classList.add('scrolled');
    else if (y < 4) header.classList.remove('scrolled');
  };
  window.addEventListener('scroll', onScroll, { passive: true }); onScroll();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches || !('IntersectionObserver' in window)) return;
  document.documentElement.classList.add('motion');
  const targets = document.querySelectorAll('main .band .intro, .marquee, .shots, .stack > div, .comparison, .feature, .feature-copy, .cards3 .mini-card, .flow li, .usage li, .guide-step, .faqs, .notes article, .closing > *, .site-footer .footer-layout');
  targets.forEach((el) => {
    el.classList.add('reveal');
    const sibs = [...el.parentElement.children].filter((n) => n.matches && targets.length && [...targets].includes(n));
    el.style.setProperty('--d', Math.min(sibs.indexOf(el), 5) * 90 + 'ms');
  });
  const io = new IntersectionObserver((entries) => entries.forEach((e) => {
    if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
  }), { threshold: 0.15, rootMargin: '0px 0px -8% 0px' });
  targets.forEach((el) => io.observe(el));
  // safety net: if the observer is throttled (background tab, jump links), reveal by position on scroll
  const sweep = () => targets.forEach((el) => {
    if (!el.classList.contains('in') && el.getBoundingClientRect().top < innerHeight * 0.95) el.classList.add('in');
  });
  window.addEventListener('scroll', sweep, { passive: true });
  window.addEventListener('hashchange', () => setTimeout(sweep, 50));
})();

// screenshot tabs
(() => {
  const tabs = document.querySelectorAll('.shot-tabs [data-shot]');
  const imgs = document.querySelectorAll('.shot-frame img');
  tabs.forEach((t) => t.addEventListener('click', () => {
    tabs.forEach((x) => x.setAttribute('aria-selected', String(x === t)));
    imgs.forEach((im) => im.classList.toggle('is-active', im.dataset.shot === t.dataset.shot));
  }));
})();

// install OS tabs
(() => {
  const tabs = document.querySelectorAll('.os-tabs [data-os]');
  tabs.forEach((t) => t.addEventListener('click', () => {
    tabs.forEach((x) => x.setAttribute('aria-selected', String(x === t)));
    document.querySelectorAll('[data-os-panel]').forEach((p) => {
      p.hidden = p.dataset.osPanel !== t.dataset.os;
      if (!p.hidden) p.querySelectorAll('.reveal').forEach((el) => el.classList.add('in'));
    });
  }));
  if (/Win/.test(navigator.platform || navigator.userAgent)) tabs[1]?.click();
})();
