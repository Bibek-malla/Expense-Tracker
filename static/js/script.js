// script.js - small bits of vanilla JavaScript. No libraries needed.

// ---------- 1. Mobile sidebar toggle ----------
const menuButton = document.getElementById("menu-toggle");
const sidebar = document.getElementById("sidebar");
if (menuButton && sidebar) {
  menuButton.addEventListener("click", () => sidebar.classList.toggle("open"));
  // Clicking a link inside the sidebar closes it again.
  sidebar.addEventListener("click", (e) => {
    if (e.target.tagName === "A") sidebar.classList.remove("open");
  });
}

// ---------- 2. Auto-hide flash messages after 4 seconds ----------
document.querySelectorAll(".message").forEach((msg) => {
  setTimeout(() => {
    msg.style.opacity = "0";
    setTimeout(() => msg.remove(), 400);
  }, 4000);
});

// ---------- 3. Filters: submit as soon as a dropdown / date changes ----------
document.querySelectorAll("form[data-autosubmit]").forEach((form) => {
  form.querySelectorAll("select, input[type='date']").forEach((el) => {
    el.addEventListener("change", () => form.submit());
  });
});

// ---------- 4. A tiny bar chart drawn on a <canvas> ----------
function drawBarChart(canvas, labels, values) {
  const ratio = window.devicePixelRatio || 1;   // crisp on high-DPI screens
  const width = canvas.parentElement.clientWidth;
  const height = 260;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";

  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const css = getComputedStyle(document.documentElement);
  const barColor = css.getPropertyValue("--primary").trim() || "#4f46e5";
  const textColor = css.getPropertyValue("--muted").trim() || "#6b7280";

  ctx.font = "12px system-ui, sans-serif";
  ctx.textAlign = "center";

  if (values.length === 0) {
    ctx.fillStyle = textColor;
    ctx.fillText("No data yet", width / 2, height / 2);
    return;
  }

  const padTop = 24, padBottom = 30;
  const maxValue = Math.max(...values);
  const slot = width / values.length;            // horizontal space per bar
  const barWidth = Math.min(52, slot * 0.6);
  const plotHeight = height - padTop - padBottom;

  values.forEach((value, i) => {
    const barHeight = (value / maxValue) * plotHeight;
    const x = slot * i + (slot - barWidth) / 2;
    const y = height - padBottom - barHeight;

    ctx.fillStyle = barColor;
    ctx.fillRect(x, y, barWidth, barHeight);

    ctx.fillStyle = textColor;
    const label = labels[i].length > 9 ? labels[i].slice(0, 8) + "…" : labels[i];
    ctx.fillText(label, x + barWidth / 2, height - 10);
    ctx.fillText(Math.round(value).toLocaleString(), x + barWidth / 2, y - 6);
  });
}

// Find every <canvas data-chart="..."> and draw it using the JSON
// that Django placed in the matching <script id="..."> tag.
function drawAllCharts() {
  document.querySelectorAll("canvas[data-chart]").forEach((canvas) => {
    const dataTag = document.getElementById(canvas.dataset.chart);
    if (!dataTag) return;
    const data = JSON.parse(dataTag.textContent);
    drawBarChart(canvas, data.labels, data.values);
  });
}
drawAllCharts();
window.addEventListener("resize", drawAllCharts);  // redraw when the window size changes
