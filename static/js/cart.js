/* GEAR UP MOTORS — cart (localStorage) */
const Cart = (() => {
  const KEY = 'gum_cart_v1';
  const items = () => { try { return JSON.parse(localStorage.getItem(KEY)) || []; }
    catch { return []; } };
  const save = list => { localStorage.setItem(KEY, JSON.stringify(list)); render(); };

  const add = (id, name, price, qty = 1) => {
    const list = items();
    const found = list.find(i => i.id === Number(id));
    if (found) found.qty += qty; else list.push({id: Number(id), name, price: +price, qty});
    save(list);
    toast(`<i class="bi bi-check-circle"></i>${esc(name)} added to cart`);
    const badge = document.getElementById('cartCount');
    if (badge) { badge.classList.add('bump'); setTimeout(() => badge.classList.remove('bump'), 300); }
  };
  const update = (id, qty) => {
    const list = items(); const it = list.find(i => i.id === Number(id)); if (!it) return;
    it.qty = Math.max(1, qty); save(list);
  };
  const remove = id => save(items().filter(i => i.id !== Number(id)));
  const clear = () => save([]);
  const count = () => items().reduce((n, i) => n + i.qty, 0);
  const total = () => items().reduce((n, i) => n + i.price * i.qty, 0);

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
  const fmt = n => '৳' + n.toLocaleString('en-US');
  const toast = html => {
    const t = document.getElementById('toast'); if (!t) return;
    t.innerHTML = html; t.classList.add('show');
    clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.remove('show'), 2400);
  };

  const render = () => {
    const list = items();
    const wrap = document.getElementById('cartItems');
    const drawer = document.getElementById('cartDrawer');
    const badge = document.getElementById('cartCount');
    if (badge) badge.textContent = count();
    if (!wrap || !drawer) return;
    drawer.classList.toggle('has-items', list.length > 0);
    wrap.innerHTML = list.map(i => {
      const id = Number(i.id) || 0;
      const price = Number(i.price) || 0;
      const qty = Math.max(1, Number(i.qty) || 1);
      return `
      <div class="cart-item">
        <div><h4>${esc(i.name)}</h4><span class="ci-price">${fmt(price)}</span>
          <div class="ci-qty">
            <button type="button" data-dec="${id}" aria-label="Decrease quantity">−</button>
            <strong>${qty}</strong>
            <button type="button" data-inc="${id}" aria-label="Increase quantity">+</button>
          </div></div>
        <strong>${fmt(price * qty)}</strong>
        <button class="ci-remove" data-rm="${id}" aria-label="Remove"><i class="bi bi-x-lg"></i></button>
      </div>`;
    }).join('');
    const sub = document.getElementById('cartSubtotal');
    if (sub) sub.textContent = fmt(total());
  };

  // Wire UI
  document.addEventListener('DOMContentLoaded', () => {
    const drawer = document.getElementById('cartDrawer');
    const overlay = document.getElementById('cartOverlay');
    const open = () => {
      if (drawer) { drawer.classList.add('open'); drawer.setAttribute('aria-hidden', 'false'); }
      overlay && overlay.classList.add('open');
    };
    const close = () => {
      if (drawer) { drawer.classList.remove('open'); drawer.setAttribute('aria-hidden', 'true'); }
      overlay && overlay.classList.remove('open');
    };
    document.getElementById('cartOpen')?.addEventListener('click', open);
    document.getElementById('cartClose')?.addEventListener('click', close);
    overlay?.addEventListener('click', close);

    document.addEventListener('click', e => {
      const addBtn = e.target.closest('.js-add');
      const buyBtn = e.target.closest('.js-buy');
      if (addBtn && !addBtn.disabled) {
        e.preventDefault();
        add(addBtn.dataset.id, addBtn.dataset.name, addBtn.dataset.price, +(addBtn.dataset.qty || 1));
      }
      if (buyBtn) {
        e.preventDefault();
        add(buyBtn.dataset.id, buyBtn.dataset.name, buyBtn.dataset.price, +(buyBtn.dataset.qty || 1));
        window.location.href = buyBtn.getAttribute('href');
      }
      if (e.target.closest('[data-inc]')) {
        const it = items().find(i => i.id === +e.target.closest('[data-inc]').dataset.inc);
        it && update(it.id, it.qty + 1);
      }
      if (e.target.closest('[data-dec]')) {
        const it = items().find(i => i.id === +e.target.closest('[data-dec]').dataset.dec);
        it && (it.qty > 1 ? update(it.id, it.qty - 1) : remove(it.id));
      }
      if (e.target.closest('[data-rm]')) remove(e.target.closest('[data-rm]').dataset.rm);
    });
    render();
  });

  return {items, add, update, remove, clear, count, total, toast};
})();