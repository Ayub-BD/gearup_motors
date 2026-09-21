/* GEAR UP MOTORS — manager dashboard */
(function () {
  // Mobile sidebar drawer
  const side = document.getElementById('side');
  const overlay = document.getElementById('sideOverlay');
  document.getElementById('sideToggle')?.addEventListener('click', () => {
    side.classList.add('open'); overlay.classList.add('open');
  });
  overlay?.addEventListener('click', () => {
    side.classList.remove('open'); overlay.classList.remove('open');
  });

  // Animated counters on dashboard cards
  const animate = el => {
    const target = parseInt(el.dataset.count || '0', 10);
    const t0 = performance.now(), dur = 1200;
    const tick = now => {
      const p = Math.min(1, (now - t0) / dur);
      el.textContent = Math.floor(target * (1 - Math.pow(1 - p, 3))).toLocaleString('en-US');
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  document.querySelectorAll('.count').forEach(el => animate(el));

  // Shared revenue chart builder (dashboard home + revenue page)
  window.initRevenueChart = (canvasId, data) => {
    const ctx = document.getElementById(canvasId);
    if (!ctx || !window.Chart) return;
    const red = '#FF1E1E';
    new Chart(ctx, {
      type: 'line',
      data: {labels: data.labels || [], datasets: [
        {label: 'Revenue ৳', data: data.revenue || [], borderColor: red,
         backgroundColor: 'rgba(255,30,30,.09)', fill: true, tension: .42,
         borderWidth: 3, pointRadius: 4, pointBackgroundColor: red},
        {label: 'Orders', data: data.orders || [], borderColor: '#111111',
         backgroundColor: 'transparent', tension: .42, borderWidth: 2,
         borderDash: [6, 5], pointRadius: 3, yAxisID: 'y1'}
      ]},
      options: {
        interaction: {mode: 'index', intersect: false},
        plugins: {legend: {labels: {usePointStyle: true, boxWidth: 8}}},
        scales: {
          y: {beginAtZero: true, grid: {color: '#f0f0f0'},
              ticks: {callback: v => '৳' + v.toLocaleString('en-US')}},
          y1: {beginAtZero: true, position: 'right', grid: {drawOnChartArea: false},
               ticks: {precision: 0}}
        }
      }
    });
  };

  // ---- Offline POS ----
  window.initPOS = (dataElId) => {
    const dataEl = document.getElementById(dataElId);
    if (!dataEl) return;
    const products = JSON.parse(dataEl.textContent);
    let lines = [];
    const fmt = n => '৳' + n.toLocaleString('en-US');
    const grid = document.getElementById('posProducts');
    const linesEl = document.getElementById('posLines');
    const search = document.getElementById('posSearch');

    const renderProducts = (q = '') => {
      const ql = q.toLowerCase();
      grid.innerHTML = products.filter(p =>
        p.name.toLowerCase().includes(ql)).map(p => `
        <button type="button" class="pos-prod" data-add="${p.id}">
          <strong>${p.name}</strong>
          <span>${fmt(p.price)}</span><small>${p.stock} in stock</small>
        </button>`).join('') || '<p class="muted">No products match.</p>';
    };
    const renderLines = () => {
      let subtotal = 0, count = 0;
      linesEl.innerHTML = lines.map(l => {
        subtotal += l.price * l.qty; count += l.qty;
        return `<div class="pos-line">
          <div><strong>${l.name}</strong><span>${fmt(l.price)} × ${l.qty}</span></div>
          <div class="pos-line-right"><strong>${fmt(l.price * l.qty)}</strong>
            <button type="button" data-minus="${l.id}">−</button>
            <button type="button" data-plus="${l.id}">+</button>
            <button type="button" class="danger" data-del="${l.id}"><i class="bi bi-trash"></i></button>
          </div></div>`;
      }).join('') || '<p class="muted">Click products on the left to add them.</p>';
      document.getElementById('posSubtotal').textContent = fmt(subtotal);
      document.getElementById('posTotal').textContent = fmt(subtotal);
      document.getElementById('posCount').textContent = count + (count === 1 ? ' item' : ' items');
      document.getElementById('posItemsInput').value =
        JSON.stringify(lines.map(l => ({id: l.id, qty: l.qty})));
    };
    const addLine = id => {
      const p = products.find(x => x.id === id); if (!p) return;
      const line = lines.find(l => l.id === id);
      if (line) { if (line.qty < p.stock) line.qty++; else alert('No more stock for ' + p.name); }
      else lines.push({id: p.id, name: p.name, price: p.price, qty: 1});
      renderLines();
    };
    grid.addEventListener('click', e => {
      const btn = e.target.closest('[data-add]');
      if (btn) addLine(+btn.dataset.add);
    });
    linesEl.addEventListener('click', e => {
      const plus = e.target.closest('[data-plus]'), minus = e.target.closest('[data-minus]'),
            del = e.target.closest('[data-del]');
      if (plus) addLine(+plus.dataset.plus);
      if (minus) {
        const line = lines.find(l => l.id === +minus.dataset.minus);
        if (line && --line.qty <= 0) lines = lines.filter(l => l !== line);
        renderLines();
      }
      if (del) { lines = lines.filter(l => l.id !== +del.dataset.del); renderLines(); }
    });
    search?.addEventListener('input', () => renderProducts(search.value));
    document.getElementById('posForm')?.addEventListener('submit', () => {
      if (!lines.length) { e.preventDefault(); alert('Add at least one product.'); }
    });
    renderProducts(); renderLines();
  };
})();