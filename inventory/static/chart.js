const dataElement = document.getElementById("chart-data");
const canvas = document.getElementById("stock-chart");

if (canvas && dataElement && typeof Chart !== "undefined") {
  const { labels, stock, reorderPoint } = JSON.parse(dataElement.textContent);
  const datasets = [{
    label: "Recorded stock",
    data: stock,
    borderColor: "#555bda",
    backgroundColor: "rgba(87, 94, 226, 0.11)",
    borderWidth: 2.5,
    fill: "origin",
    stepped: "before",
    pointRadius: stock.length === 1 ? 4 : 0,
    pointHoverRadius: 4,
    pointBackgroundColor: "#555bda",
    pointBorderColor: "#ffffff",
  }];

  if (reorderPoint !== null) {
    datasets.push({
      label: "Current calculated reorder point",
      data: labels.map(() => reorderPoint),
      borderColor: "#ac6322",
      borderDash: [6, 4],
      borderWidth: 1.7,
      pointRadius: labels.length === 1 ? 3 : 0,
      pointHoverRadius: 4,
      fill: false,
    });
  }

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 11;
  Chart.defaults.color = "#52617a";

  new Chart(canvas, {
    type: "line",
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { intersect: false, mode: "index" },
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            title(points) {
              const { dataIndex, label } = points[0];
              return dataIndex === labels.length - 1 ? `${label} · Current balance` : label;
            },
            label(point) {
              return ` ${point.dataset.label}: ${point.parsed.y.toLocaleString()} units`;
            },
          },
        },
      },
      scales: {
        x: {
          title: { display: true, text: "Date" },
          grid: { display: false },
          border: { color: "#dfe5ee" },
          ticks: { maxTicksLimit: 8, maxRotation: 0 },
        },
        y: {
          title: { display: true, text: "Stock (units)" },
          beginAtZero: true,
          suggestedMax: 1,
          border: { display: false },
          grid: { color: "#e9edf5" },
          ticks: { precision: 0, maxTicksLimit: 6 },
        },
      },
    },
  });
}
