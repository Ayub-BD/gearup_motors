/* GEAR UP MOTORS — public site interactions */
(function () {
  // Navbar scroll state
  const nav = document.getElementById('navWrap');
  const onScroll = () => nav && nav.classList.toggle('scrolled', window.scrollY > 40);
  onScroll();
  window.addEventListener('scroll', onScroll, {passive: true});

  // ----- Mobile nav: open / close -----
  const toggle = document.getElementById('navToggle');
  const links = document.getElementById('navLinks');
  const closeBtn = document.getElementById('navClose');
  const overlay = document.getElementById('navOverlay');

  function openNav() {
    if (!links) return;
    links.classList.add('open');
    if (overlay) overlay.classList.add('open');
    if (toggle) {
      toggle.innerHTML = '<i class="bi bi-x-lg"></i>';
      toggle.setAttribute('aria-expanded', 'true');
    }
    document.body.style.overflow = 'hidden'; // stop page scroll behind drawer
  }
  function closeNav() {
    if (!links) return;
    links.classList.remove('open');
    if (overlay) overlay.classList.remove('open');
    if (toggle) {
      toggle.innerHTML = '<i class="bi bi-list"></i>';
      toggle.setAttribute('aria-expanded', 'false');
    }
    document.body.style.overflow = '';
  }

  if (toggle && links) {
    toggle.addEventListener('click', function () {
      links.classList.contains('open') ? closeNav() : openNav();
    });
    if (closeBtn) closeBtn.addEventListener('click', closeNav);
    if (overlay) overlay.addEventListener('click', closeNav);
    // Close after tapping any link in the drawer
    links.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', closeNav);
    });
    // Close with Escape key
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && links.classList.contains('open')) closeNav();
    });
  }

  // AOS scroll animations
  if (window.AOS) AOS.init({duration: 750, easing: 'ease-out-cubic', once: true, offset: 80});

  // Animated counters
  const animate = el => {
    const target = parseInt(el.dataset.count || '0', 10);
    const dur = 1500, t0 = performance.now();
    const tick = now => {
      const p = Math.min(1, (now - t0) / dur);
      el.textContent = Math.floor(target * (1 - Math.pow(1 - p, 3))).toLocaleString('en-US');
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  const io = new IntersectionObserver(entries => entries.forEach(e => {
    if (e.isIntersecting) { animate(e.target); io.unobserve(e.target); }
  }), {threshold: .4});
  document.querySelectorAll('.count').forEach(el => io.observe(el));
})();