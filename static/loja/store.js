'use strict';
const menu = document.querySelector('[data-menu]');
menu?.addEventListener('click', () => {
  const open = menu.getAttribute('aria-expanded') !== 'true';
  menu.setAttribute('aria-expanded', String(open));
  document.querySelector('#menu-principal')?.classList.toggle('is-open', open);
});
document.querySelectorAll('[data-photo]').forEach(button => button.addEventListener('click', () => {
  document.querySelector('#foto-principal').src = button.dataset.photo;
  document.querySelectorAll('[data-photo]').forEach(b => b.classList.remove('selected'));
  button.classList.add('selected');
}));
document.querySelectorAll('[data-newsletter]').forEach(form => form.addEventListener('submit', async event => {
  event.preventDefault();
  const feedback = form.querySelector('.form-feedback');
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    const response = await fetch(form.action, {method: 'POST', body: new FormData(form), headers: {'Accept': 'application/json'}, credentials: 'same-origin'});
    const data = await response.json();
    feedback.textContent = data.mensagem;
    if (data.ok) { form.reset(); rememberInvite(); }
  } catch {
    feedback.textContent = 'Não conseguimos salvar agora. Tente novamente em instantes.';
  } finally { button.disabled = false; }
}));
function rememberInvite() {
  try { localStorage.setItem('hellengace-convite', String(Date.now())); } catch { /* Preferência opcional. */ }
}
const dialog = document.querySelector('[data-newsletter-dialog]');
if (dialog && typeof dialog.showModal === 'function') {
  let last = 0;
  try { last = Number(localStorage.getItem('hellengace-convite') || 0); } catch { /* Armazenamento opcional. */ }
  if (Date.now() - last > 7 * 24 * 60 * 60 * 1000) {
    window.setTimeout(() => { if (!document.hidden) dialog.showModal(); }, 12000);
  }
  dialog.querySelectorAll('[data-close-dialog]').forEach(b => b.addEventListener('click', () => dialog.close()));
  dialog.addEventListener('close', rememberInvite);
  dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
}
const checkout = document.querySelector('[data-checkout]');
if (checkout) {
  const currency = new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'});
  function updateTotal() {
    const selected = checkout.querySelector('input[name="servico"]:checked');
    if (!selected) return;
    const price = [...checkout.querySelectorAll('[data-shipping-price]')].find(el => el.dataset.shippingPrice === selected.value);
    if (!price) return;
    const shipping = Number(price.value);
    document.querySelector('#frete-resumo').textContent = currency.format(shipping);
    document.querySelector('#total-resumo').textContent = currency.format(Number(checkout.dataset.subtotal) + shipping);
  }
  checkout.addEventListener('change', updateTotal);
  updateTotal();
  checkout.addEventListener('submit', () => {
    const button = checkout.querySelector('[data-submit-checkout]');
    button.disabled = true;
    button.textContent = 'Preparando seu pagamento…';
  });
}
