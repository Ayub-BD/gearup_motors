/* GEAR UP MOTORS - manager dashboard (v6) */
(function () {
  // Safe delete confirmations without inline JS interpolation
  document.addEventListener('submit', e => {
    const confirmForm = e.target.closest('form[data-confirm]');
    if (confirmForm && !window.confirm(confirmForm.dataset.confirm)) {
      e.preventDefault();
      return;
    }
    const waForm = e.target.closest('.js-wa-status-form');
    if (waForm) {
      const sel = waForm.querySelector('select[name="status"]');
      const waStatuses = (waForm.dataset.waStatuses || '').split(',').filter(Boolean);
      if (sel && waStatuses.includes(sel.value)) {
        waForm.setAttribute('target', '_blank');
      } else {
        waForm.removeAttribute('target');
      }
    }
  });

  // Mobile sidebar drawer
  const side = document.getElementById('side');
  const overlay = document.getElementById('sideOverlay');
  const sideToggle = document.getElementById('sideToggle');
  sideToggle?.addEventListener('click', () => {
    side.classList.add('open'); overlay.classList.add('open');
    sideToggle.setAttribute('aria-expanded', 'true');
  });
  overlay?.addEventListener('click', () => {
    side.classList.remove('open'); overlay.classList.remove('open');
    sideToggle?.setAttribute('aria-expanded', 'false');
  });

  // Animated counters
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

  // Revenue chart (dashboard home + revenue page)
  window.initRevenueChart = (canvasId, data) => {
    const ctx = document.getElementById(canvasId);
    if (!ctx || !window.Chart) return;
    const TK = '\u09F3';   // Taka sign, encoding-proof
    new Chart(ctx, {
      type: 'line',
      data: {labels: data.labels || [], datasets: [
        {label: 'Revenue ' + TK, data: data.revenue || [], borderColor: '#FF1E1E',
         backgroundColor: 'rgba(255,30,30,.09)', fill: true, tension: .42,
         borderWidth: 3, pointRadius: 4, pointBackgroundColor: '#FF1E1E'},
        {label: 'Orders', data: data.orders || [], borderColor: '#111111',
         backgroundColor: 'transparent', tension: .42, borderWidth: 2,
         borderDash: [6, 5], pointRadius: 3, yAxisID: 'y1'}
      ]},
      options: {
        interaction: {mode: 'index', intersect: false},
        plugins: {legend: {labels: {usePointStyle: true, boxWidth: 8}}},
        scales: {
          y: {beginAtZero: true, grid: {color: '#f0f0f0'},
              ticks: {callback: v => TK + v.toLocaleString('en-US')}},
          y1: {beginAtZero: true, position: 'right', grid: {drawOnChartArea: false},
               ticks: {precision: 0}}
        }
      }
    });
  };

  // ---- Offline POS (server-rendered grid; JS handles clicks + cart) ----
  window.initPOS = () => {
    const grid = document.getElementById('posProducts');
    const linesEl = document.getElementById('posLines');
    const search = document.getElementById('posSearch');
    if (!grid || !linesEl) return;
    if (grid.dataset.posInit) return;      // double-run guard
    grid.dataset.posInit = '1';

    const TK = '\u09F3';
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
    const fmt = n => TK + Number(n || 0).toLocaleString('en-US');
    let lines = [];

    const updateTotals = () => {
      let subtotal = 0, count = 0, missing = [];
      lines.forEach(l => {
        count += l.qty;
        if (l.price === '' || l.price === null) { missing.push(l.name); return; }
        subtotal += Number(l.price) * l.qty;
      });
      document.getElementById('posSubtotal').textContent = fmt(subtotal);
      document.getElementById('posTotal').textContent = fmt(subtotal);
      document.getElementById('posCount').textContent = count + (count === 1 ? ' item' : ' items');
      document.getElementById('posItemsInput').value =
        JSON.stringify(lines.map(l => ({id: l.id, qty: l.qty, price: l.price})));
      return missing;
    };

    const renderLines = () => {
      linesEl.innerHTML = lines.map(l => {
        const id = Number(l.id) || 0;
        const price = l.price === '' || l.price === null ? '' : Number(l.price);
        return `
        <div class="pos-line">
          <div><strong>${esc(l.name)}</strong></div>
          <div class="pos-line-right">
            <input type="number" min="0" step="1" placeholder="price"
                   class="pos-price" data-id="${id}" value="${esc(price)}"
                   style="width:100px;margin:0;padding:7px 10px;text-align:right;">
            <button type="button" data-minus="${id}" aria-label="Decrease quantity">-</button>
            <button type="button" data-plus="${id}" aria-label="Increase quantity">+</button>
            <button type="button" class="danger" data-del="${id}" aria-label="Remove item">x</button>
          </div>
        </div>`;
      }).join('') ||
        '<p class="muted">Click products on the left to add them, then set each price.</p>';
      updateTotals();
    };

    const addLine = (id, name, stock) => {
      const line = lines.find(l => l.id === id);
      if (line) {
        if (line.qty < stock) line.qty++;
        else alert('No more stock for ' + name);
      } else {
        lines.push({id: id, name: name, qty: 1, price: ''});
      }
      renderLines();
    };

    grid.addEventListener('click', e => {
      const btn = e.target.closest('.pos-prod');
      if (btn) addLine(+btn.dataset.id, btn.dataset.name, +btn.dataset.stock);
    });
    linesEl.addEventListener('click', e => {
      const plus = e.target.closest('[data-plus]'), minus = e.target.closest('[data-minus]'),
            del = e.target.closest('[data-del]');
      if (plus) {
        const line = lines.find(l => l.id === +plus.dataset.plus);
        if (line) addLine(line.id, line.name, 9999);
      }
      if (minus) {
        const line = lines.find(l => l.id === +minus.dataset.minus);
        if (line && --line.qty <= 0) lines = lines.filter(l => l !== line);
        renderLines();
      }
      if (del) { lines = lines.filter(l => l.id !== +del.dataset.del); renderLines(); }
    });
    linesEl.addEventListener('input', e => {
      if (e.target.matches('.pos-price')) {
        const line = lines.find(l => l.id === +e.target.dataset.id);
        if (line) { line.price = e.target.value; updateTotals(); }
      }
    });
    search?.addEventListener('input', () => {
      const q = search.value.toLowerCase();
      grid.querySelectorAll('.pos-prod').forEach(b => {
        b.style.display = b.dataset.name.toLowerCase().includes(q) ? '' : 'none';
      });
    });
    document.getElementById('posForm')?.addEventListener('submit', e => {
      if (!lines.length) { e.preventDefault(); alert('Add at least one product.'); return; }
      const missing = lines.filter(l => l.price === '' || l.price === null);
      if (missing.length) {
        e.preventDefault();
        alert('Set a price for: ' + missing.map(l => l.name).join(', '));
      }
    });
    renderLines();
  };

  window.initPOS();
})();