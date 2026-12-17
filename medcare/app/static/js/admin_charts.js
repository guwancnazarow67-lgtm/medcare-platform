// Dashboard grafiklari (Chart.js)
const D = window.ADMIN_DATA, colors = ['#1d6fe8', '#2ec4a6', '#f5a524', '#e5484d', '#8b5cf6', '#64748b'];
new Chart(document.getElementById('chDays'), { type: 'line', data: { labels: D.days, datasets: [{ label: 'Qabullar', data: D.counts, borderColor: '#1d6fe8', backgroundColor: 'rgba(29,111,232,.15)', fill: true, tension: .35 }] }, options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } } });
new Chart(document.getElementById('chStatus'), { type: 'doughnut', data: { labels: D.status_labels, datasets: [{ data: D.status_counts, backgroundColor: colors }] } });
new Chart(document.getElementById('chSpec'), { type: 'bar', data: { labels: D.spec_labels, datasets: [{ label: 'Qabullar', data: D.spec_counts, backgroundColor: '#2ec4a6' }] }, options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, ticks: { precision: 0 } } } } });
