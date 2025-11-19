(function(){
  const ctx = document.getElementById('salesChart');
  if (!ctx || !window.labels) return;
  const data = {
    labels: window.labels,
    datasets: [{
      label: 'Total Sales',
      data: window.salesValues,
      tension: 0.35,
      fill: false,
      borderColor: 'rgba(59,130,246,1)',
      backgroundColor: 'rgba(59,130,246,0.25)',
      pointRadius: 3,
      pointHoverRadius: 5
    }]
  };
  const options = {
    responsive: true,
    plugins: {
      legend: { display: false },
      tooltip: { mode: 'index', intersect: false, callbacks: {
        label: (ctx) => ` $${ctx.parsed.y.toLocaleString()}`
      }}
    },
    interaction: { mode: 'index', intersect: false },
    scales: {
      x: { grid: { color: 'rgba(255,255,255,0.06)' }},
      y: { grid: { color: 'rgba(255,255,255,0.06)' },
           ticks: { callback: (v) => '$' + v.toLocaleString() } }
    }
  };
  new Chart(ctx, { type: 'line', data, options });
})();