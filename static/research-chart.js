"use strict";
document.querySelectorAll("[data-chart]").forEach((figure) => {
  const points = JSON.parse(figure.querySelector("script").textContent);
  const canvas = figure.querySelector("canvas");
  const output = figure.querySelector("output");
  const context = canvas.getContext("2d");
  if (!context || points.length < 2) return;
  const prices = points.map((point) => point[1]);
  const low = Math.min(...prices),
    high = Math.max(...prices);
  const first = points[0][0],
    span = points.at(-1)[0] - first;
  const axisPadding = 51;
  const plotInset = 3;
  const plotWidth = (width) => Math.max(1, width - axisPadding - 2 * plotInset);
  const timeLabel = (t) => new Date((t + 60) * 1000).toISOString().slice(11, 16) + " UTC";
  figure.querySelector(".chart-axis span:first-child").textContent = timeLabel(first);
  figure.querySelector(".chart-axis span:last-child").textContent = timeLabel(first + span);
  let selected = null;

  function draw() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight;
    if (!w || !h) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 3);
    canvas.width = w * ratio;
    canvas.height = h * ratio;
    context.scale(ratio, ratio);
    const x = (time) => plotInset + ((time - first) / span) * plotWidth(w);
    const y = (price) =>
      high === low ? h / 2 : 5 + ((high - price) / (high - low)) * (h - 12);
    context.strokeStyle = "#34475c";
    context.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const pos = 5 + ((h - 12) * i) / 4;
      context.beginPath();
      context.moveTo(0, pos);
      context.lineTo(w - axisPadding, pos);
      context.stroke();
      if (high !== low || i === 2) {
        context.fillStyle = "#b7c7db";
        context.font = "10px monospace";
        context.fillText((high - (high - low) * i / 4).toFixed(0), w - axisPadding + 5, Math.min(h - 2, Math.max(9, pos + 3)));
      }
    }
    context.beginPath();
    points.forEach(([time, price], i) => {
      if (!i || time - points[i - 1][0] !== 60)
        context.moveTo(x(time), y(price));
      else context.lineTo(x(time), y(price));
    });
    context.strokeStyle = "#8be1c2";
    context.lineWidth = 2;
    context.stroke();
    const [time, price] = points[selected ?? points.length - 1];
    context.fillStyle = "#b1efd8";
    context.beginPath();
    context.arc(x(time), y(price), 3, 0, Math.PI * 2);
    context.fill();
    if (selected !== null) {
      const utc = new Date((time + 60) * 1000).toISOString().slice(11, 16);
      output.textContent = utc + " UTC · $" + price.toFixed(2);
    } else output.textContent = "";
  }

  function selectPoint(event) {
    const fraction =
      (event.clientX - canvas.getBoundingClientRect().left - plotInset) /
      plotWidth(canvas.clientWidth);
    const target = first + Math.max(0, Math.min(1, fraction)) * span;
    selected = points.reduce(
      (best, point, i) =>
        Math.abs(point[0] - target) < Math.abs(points[best][0] - target)
          ? i
          : best,
      0,
    );
    draw();
  }
  canvas.addEventListener("pointermove", selectPoint);
  canvas.addEventListener("pointerdown", selectPoint);
  canvas.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    if (event.key === "Home") selected = 0;
    else if (event.key === "End") selected = points.length - 1;
    else
      selected = Math.max(
        0,
        Math.min(
          points.length - 1,
          (selected ?? points.length - 1) +
            (event.key === "ArrowLeft" ? -1 : 1),
        ),
      );
    draw();
  });
  function clear() {
    selected = null;
    draw();
  }
  canvas.addEventListener("pointerleave", (event) => {
    // Touch pointers leave after lifting a finger; retain a tapped candle.
    if (event.pointerType !== "touch") clear();
  });
  canvas.addEventListener("blur", clear);
  new ResizeObserver(draw).observe(canvas);
  draw();
});
