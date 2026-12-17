const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const rub = (k) => (k / 100).toLocaleString('ru-RU', { maximumFractionDigits: 2 }) + ' ₽';
const signed = (k) => `<span class="${k < 0 ? 'neg' : 'pos'}">${rub(k)}</span>`;
const pct = (v) => (v === null || v === undefined ? '—' : v.toLocaleString('ru-RU') + ' %');
const dt = (iso) => iso.split('-').reverse().join('.');
const share = (part, whole) => (whole ? `<span class="share">${pct(Math.round(part * 1000 / whole) / 10)}</span>` : '');

let data = null;

// cols: [заголовок, функция ячейки, итог (необязательно)]
function table(cols, rows, { footer = false, onClick = null } = {}) {
  const head = `<thead><tr>${cols.map((c) => `<th>${c[0]}</th>`).join('')}</tr></thead>`;
  const body = rows.map((r, i) =>
    `<tr${onClick ? ` class="click" data-i="${i}"` : ''}>${cols.map((c) => `<td>${c[1](r)}</td>`).join('')}</tr>`).join('');
  const foot = footer ? `<tfoot><tr>${cols.map((c) => `<td>${c[2] ? c[2]() : ''}</td>`).join('')}</tr></tfoot>` : '';
  return head + `<tbody>${body || `<tr><td colspan="${cols.length}" class="text">Нет данных за период</td></tr>`}</tbody>` + foot;
}

function render(el, html, rows, onClick) {
  el.innerHTML = html;
  if (onClick) el.querySelectorAll('tr.click').forEach((tr) => (tr.onclick = (e) => {
    if (e.target.tagName !== 'BUTTON') onClick(rows[tr.dataset.i]);
  }));
}

function msg(text, error = false) {
  const el = $('#msg');
  el.textContent = text;
  el.className = error ? 'error' : '';
  el.hidden = !text;
}

async function api(method, url, body) {
  const res = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error);
  return json;
}

async function load() {
  const p = new FormData($('#period'));
  const q = new URLSearchParams([...p].filter(([, v]) => v));
  data = await api('GET', '/api/dashboard?' + q);
  draw();
}

function draw() {
  const t = data.totals;
  const cards = [
    ['Прибыль', signed(t.profit), 'profit', 'main'],
    ['Выручка', rub(t.revenue), 'revenue'],
    ['Себестоимость (FIFO)', rub(t.cogs), 'cogs'],
    ['Расходы площадок', rub(t.expenses), 'expenses'],
    ['Маржинальность', pct(t.margin), 'profit'],
    ['В товарных остатках', `${rub(t.stock_value)}<div class="share">${t.stock_qty} шт.</div>`, 'stock'],
  ];
  $('#kpi').innerHTML = cards.map(([l, v, k, cls = '']) =>
    `<div class="card ${cls}" data-k="${k}"><div class="label">${l}</div><div class="value">${v}</div></div>`).join('');
  $('#kpi').querySelectorAll('.card').forEach((c) => (c.onclick = () => explain(c.dataset.k)));

  const maxProfit = Math.max(1, ...data.by_product.map((r) => Math.abs(r.profit)));
  render($('#by-product'), table([
    ['Товар', (r) => esc(r.product), () => 'Итого'],
    ['Продано, шт', (r) => r.qty, () => t.qty],
    ['Выручка', (r) => rub(r.revenue), () => rub(t.revenue)],
    ['Себестоимость', (r) => rub(r.cogs), () => rub(t.cogs)],
    ['Расходы', (r) => rub(r.expenses), () => rub(t.expenses)],
    ['Прибыль', (r) => signed(r.profit) + `<span class="bar" style="width:${Math.abs(r.profit) / maxProfit * 60}px"></span>`, () => signed(t.profit)],
    ['Маржа', (r) => pct(r.margin), () => pct(t.margin)],
  ], data.by_product, { footer: true, onClick: true }), data.by_product, (r) => explain('profit', (s) => s.product === r.product, r.product));

  render($('#by-marketplace'), table([
    ['Площадка', (r) => esc(r.marketplace), () => 'Итого'],
    ['Выручка', (r) => rub(r.revenue), () => rub(t.revenue)],
    ['Комиссия', (r) => `${rub(r.commission)} ${share(r.commission, r.revenue)}`, () => `${rub(t.commission)} ${share(t.commission, t.revenue)}`],
    ['Логистика', (r) => `${rub(r.logistics)} ${share(r.logistics, r.revenue)}`, () => `${rub(t.logistics)} ${share(t.logistics, t.revenue)}`],
    ['Реклама', (r) => `${rub(r.ads)} ${share(r.ads, r.revenue)}`, () => `${rub(t.ads)} ${share(t.ads, t.revenue)}`],
    ['Прибыль', (r) => signed(r.profit), () => signed(t.profit)],
    ['Маржа', (r) => pct(r.margin), () => pct(t.margin)],
  ], data.by_marketplace, { footer: true, onClick: true }), data.by_marketplace, (r) => explain('expenses', (s) => s.marketplace === r.marketplace, r.marketplace));

  render($('#matrix'), table([
    ['Товар', (r) => esc(r.product)],
    ['Площадка', (r) => esc(r.marketplace)],
    ['Шт', (r) => r.qty],
    ['Выручка', (r) => rub(r.revenue)],
    ['Себестоимость', (r) => rub(r.cogs)],
    ['Комиссия', (r) => rub(r.commission)],
    ['Логистика', (r) => rub(r.logistics)],
    ['Реклама', (r) => rub(r.ads)],
    ['Расходы, % выручки', (r) => share(r.expenses, r.revenue)],
    ['Прибыль', (r) => signed(r.profit)],
    ['Маржа', (r) => pct(r.margin)],
  ], data.matrix, { onClick: true }), data.matrix,
  (r) => explain('profit', (s) => s.product === r.product && s.marketplace === r.marketplace, `${r.product}, ${r.marketplace}`));

  $('#stock-date').textContent = data.period.to < '9999' ? `на ${dt(data.period.to)}` : 'на текущий момент';
  render($('#stock'), table([
    ['Товар', (r) => esc(r.product), () => 'Итого'],
    ['Остаток, шт', (r) => r.qty, () => t.stock_qty],
    ['Стоимость по закупке', (r) => rub(r.value), () => rub(t.stock_value)],
    ['Доля', (r) => share(r.value, t.stock_value), () => ''],
  ], data.stock, { footer: true, onClick: true }), data.stock, (r) => explain('stock', (l) => l.product === r.product, r.product));

  render($('#sales'), table([
    ['Дата', (r) => dt(r.date)],
    ['Площадка', (r) => esc(r.marketplace)],
    ['Товар', (r) => esc(r.product)],
    ['Шт', (r) => r.qty],
    ['Цена', (r) => rub(r.unit_price)],
    ['Выручка', (r) => rub(r.revenue)],
    ['Себестоимость', (r) => rub(r.cogs)],
    ['Расходы', (r) => rub(r.expenses)],
    ['Прибыль', (r) => signed(r.profit)],
    ['Источник', (r) => (r.source === 'api' ? 'API' : 'вручную')],
    ['', (r) => `<button class="link" data-del="sales/${r.id}" title="Удалить">✕</button>`],
  ], data.sales, { onClick: true }), data.sales, saleDetail);

  render($('#purchases'), table([
    ['Дата', (r) => dt(r.date)],
    ['Товар', (r) => esc(r.product)],
    ['Количество', (r) => r.qty],
    ['Цена закупки', (r) => rub(r.unit_cost)],
    ['Сумма', (r) => rub(r.qty * r.unit_cost)],
    ['Осталось, шт', (r) => r.remaining],
    ['', (r) => `<button class="link" data-del="purchases/${r.purchase_id}" title="Удалить">✕</button>`],
  ], data.purchases));

  document.querySelectorAll('[data-del]').forEach((b) => (b.onclick = async () => {
    if (!confirm('Удалить операцию? Показатели будут пересчитаны.')) return;
    try { await api('DELETE', '/api/' + b.dataset.del); msg('Операция удалена, показатели пересчитаны'); load(); }
    catch (e) { msg(e.message, true); }
  }));

  $('#products').innerHTML = data.products.map((p) => `<option value="${esc(p)}">`).join('');
}

function openDetail(html) {
  $('#detail-body').innerHTML = html;
  $('#detail').showModal();
}

// Детализация показателя: из каких операций он сложился.
function explain(kind, filter = () => true, title = '') {
  const sales = data.sales.filter(filter);
  const sum = (k) => sales.reduce((a, s) => a + s[k], 0);
  const suffix = title ? ` — ${esc(title)}` : '';
  const base = [['Дата', (s) => dt(s.date)], ['Площадка', (s) => esc(s.marketplace)], ['Товар', (s) => esc(s.product)]];
  let html;
  if (kind === 'revenue') {
    html = `<h2>Выручка${suffix}</h2><div class="formula">Выручка = Σ количество × цена продажи = <b>${rub(sum('revenue'))}</b></div>` +
      `<table>${table([...base, ['Шт × цена', (s) => `${s.qty} × ${rub(s.unit_price)}`], ['Выручка', (s) => rub(s.revenue), () => rub(sum('revenue'))]], sales, { footer: true })}</table>`;
  } else if (kind === 'cogs') {
    const rows = sales.flatMap((s) => s.allocations.map((a) => ({ ...a, sale: s })));
    html = `<h2>Себестоимость по FIFO${suffix}</h2><div class="formula">Каждая продажа списывает самые ранние партии, поступившие не позже даты продажи. Итого <b>${rub(sum('cogs'))}</b></div>` +
      `<table>${table([
        ['Продажа', (a) => `${dt(a.sale.date)} ${esc(a.sale.marketplace)} ${esc(a.sale.product)}`],
        ['Партия от', (a) => dt(a.purchase_date)],
        ['Шт × цена закупки', (a) => `${a.qty} × ${rub(a.unit_cost)}`],
        ['Сумма', (a) => rub(a.cost), () => rub(sum('cogs'))],
      ], rows, { footer: true })}</table>`;
  } else if (kind === 'expenses') {
    html = `<h2>Расходы площадок${suffix}</h2><div class="formula">Расходы = комиссия + логистика + реклама = <b>${rub(sum('expenses'))}</b></div>` +
      `<table>${table([...base,
        ['Комиссия', (s) => rub(s.commission), () => rub(sum('commission'))],
        ['Логистика', (s) => rub(s.logistics), () => rub(sum('logistics'))],
        ['Реклама', (s) => rub(s.ads), () => rub(sum('ads'))],
        ['Итого', (s) => rub(s.expenses), () => rub(sum('expenses'))]], sales, { footer: true })}</table>`;
  } else if (kind === 'profit') {
    const m = pct(sum('revenue') ? Math.round(sum('profit') * 1000 / sum('revenue')) / 10 : null);
    html = `<h2>Прибыль${suffix}</h2><div class="formula">Прибыль = выручка − себестоимость FIFO − расходы площадок = ` +
      `${rub(sum('revenue'))} − ${rub(sum('cogs'))} − ${rub(sum('expenses'))} = <b>${rub(sum('profit'))}</b>; маржинальность = прибыль / выручка = <b>${m}</b></div>` +
      `<table>${table([...base,
        ['Выручка', (s) => rub(s.revenue), () => rub(sum('revenue'))],
        ['Себестоимость', (s) => rub(s.cogs), () => rub(sum('cogs'))],
        ['Расходы', (s) => rub(s.expenses), () => rub(sum('expenses'))],
        ['Прибыль', (s) => signed(s.profit), () => signed(sum('profit'))]], sales, { footer: true, onClick: true })}</table>` +
      '<p class="hint">Нажмите на продажу для полного расчёта.</p>';
    openDetail(html);
    $('#detail-body').querySelectorAll('tr.click').forEach((tr) => (tr.onclick = () => saleDetail(sales[tr.dataset.i])));
    return;
  } else if (kind === 'stock') {
    const lots = data.lots.filter((l) => l.remaining > 0).filter(filter);
    const total = lots.reduce((a, l) => a + l.value, 0);
    html = `<h2>Товарные остатки${suffix}</h2><div class="formula">Стоимость остатка = Σ (поступило − списано по FIFO) × цена закупки партии = <b>${rub(total)}</b></div>` +
      `<table>${table([
        ['Товар', (l) => esc(l.product)],
        ['Партия от', (l) => dt(l.date)],
        ['Поступило', (l) => l.qty],
        ['Осталось', (l) => l.remaining],
        ['Цена закупки', (l) => rub(l.unit_cost)],
        ['Стоимость', (l) => rub(l.value), () => rub(total)]], lots, { footer: true })}</table>`;
  }
  openDetail(html);
}

function saleDetail(s) {
  openDetail(`<h2>Продажа ${dt(s.date)} · ${esc(s.marketplace)} · ${esc(s.product)}</h2>
    <p class="hint">Идентификатор площадки: ${esc(s.external_id)}</p>
    <div class="formula">Выручка: ${s.qty} × ${rub(s.unit_price)} = <b>${rub(s.revenue)}</b></div>
    <h3>Себестоимость по FIFO</h3>
    <table>${table([
      ['Партия от', (a) => dt(a.purchase_date)],
      ['Списано, шт', (a) => a.qty],
      ['Цена закупки', (a) => rub(a.unit_cost)],
      ['Сумма', (a) => rub(a.cost), () => rub(s.cogs)]], s.allocations, { footer: true })}</table>
    <h3 style="margin-top:14px">Расходы площадки</h3>
    <div class="formula">Комиссия ${rub(s.commission)} + логистика ${rub(s.logistics)} + реклама ${rub(s.ads)} = <b>${rub(s.expenses)}</b></div>
    <div class="formula">Прибыль = ${rub(s.revenue)} − ${rub(s.cogs)} − ${rub(s.expenses)} = <b>${signed(s.profit)}</b></div>`);
}

async function submit(form, url) {
  const body = Object.fromEntries(new FormData(form));
  try {
    await api('POST', url, body);
    form.reset();
    msg('Операция добавлена, показатели пересчитаны');
    await load();
  } catch (e) { msg(e.message, true); }
}

$('#period').onsubmit = (e) => { e.preventDefault(); load(); };
$('#all').onclick = () => { $('#period').reset(); load(); };
$('#add-purchase').onsubmit = (e) => { e.preventDefault(); submit(e.target, '/api/purchases'); };
$('#add-sale').onsubmit = (e) => { e.preventDefault(); submit(e.target, '/api/sales'); };
$('#import').onclick = async () => {
  try {
    const r = await api('POST', '/api/import');
    const f = (s) => `получено ${s.received}, новых ${s.inserted}, обновлено ${s.updated}` + (s.unmapped.length ? `, без сопоставления: ${s.unmapped.join(', ')}` : '');
    msg(`Ozon: ${f(r.ozon)}. WB: ${f(r.wb)}.`);
    load();
  } catch (e) { msg(e.message, true); }
};

load().catch((e) => msg(e.message, true));
