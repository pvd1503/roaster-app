/* Search Filter Bar — client-side filtering */
function sfbFilter(tableId) {
    var searchEl = document.getElementById('sfbSearch_' + tableId);
    var dateFromEl = document.getElementById('sfbDateFrom_' + tableId);
    var dateToEl = document.getElementById('sfbDateTo_' + tableId);
    var q = (searchEl ? searchEl.value : '').toLowerCase();
    var dateFrom = dateFromEl ? dateFromEl.value : '';
    var dateTo = dateToEl ? dateToEl.value : '';

    var table = document.getElementById(tableId);
    if (!table) return;
    var rows = table.querySelectorAll('tbody tr[data-searchable]');

    for (var i = 0; i < rows.length; i++) {
        var row = rows[i];
        var text = (row.getAttribute('data-searchable') || '').toLowerCase();
        var rowDate = row.getAttribute('data-date') || '';

        var matchText = !q || text.indexOf(q) >= 0;
        var matchFrom = !dateFrom || rowDate >= dateFrom;
        var matchTo = !dateTo || rowDate <= dateTo;

        row.style.display = (matchText && matchFrom && matchTo) ? '' : 'none';
    }
}

function sfbClear(tableId) {
    var searchEl = document.getElementById('sfbSearch_' + tableId);
    var dateFromEl = document.getElementById('sfbDateFrom_' + tableId);
    var dateToEl = document.getElementById('sfbDateTo_' + tableId);
    if (searchEl) searchEl.value = '';
    if (dateFromEl) dateFromEl.value = '';
    if (dateToEl) dateToEl.value = '';
    sfbFilter(tableId);
}
