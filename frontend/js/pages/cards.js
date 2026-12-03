/* 色牢度染厂台 · cards */
(function () {
  DF.bindPage({
    active: 'cards',
    apiBase: '/api/cards',
    preferredKeys: ['id', 'card_no', 'lot_no', 'grade_no', 'status', 'note'],
    formMap: {
      status: () => '草稿色卡',
    },
    rowActions: [
      {
        key: 'seal',
        label: '抬封样',
        run: async (id) => {
          await DF.api('POST', `/api/cards/${id}/seal`, {});
          return '正式封样已入账册';
        },
      },
    ],
    after: async () => {
      const host = document.getElementById('seal-rejects');
      if (!host) return;
      try {
        const data = await DF.api('GET', '/api/cards/seal-rejects');
        const items = data.items || [];
        host.innerHTML = items.length
          ? '<ul>' + items.map((r) =>
              `<li><strong>${DF.esc(r.card_no || '—')}</strong> · ${DF.esc(r.lot_no || '—')} · ${DF.esc(r.reason)} · ${DF.esc(r.actor)}</li>`
            ).join('') + '</ul>'
          : "<p class='muted'>当前无拒因</p>";
      } catch (ex) {
        host.innerHTML = `<p class='muted'>${DF.esc(ex.message || ex)}</p>`;
      }
    },
  });
})();
