(function () {
  "use strict";
  const app = document.getElementById("analytics-app");
  const chapterId = app.dataset.chapterId;
  const SVG_NS = "http://www.w3.org/2000/svg";

  function svg(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function makeSvg() { return svg("svg", { viewBox: "0 0 660 280", role: "img", class: "chart-svg" }); }
  function emptyChart(container, message) {
    container.appendChild(AR.el("p", { class: "chart-empty", text: message }));
  }
  function formatR(value) { return value === null || value === undefined ? "н/д" : Number(value).toFixed(2); }
  function shortBlock(block) { return "П" + block.paragraph_position + " · А" + block.position; }

  function cumulativeChart(container, points) {
    const valid = points.filter(function (point) { return point.r !== null; });
    if (valid.length < 1) { emptyChart(container, "Пока недостаточно попыток: нужны минимум две попытки с разными результатами."); return; }
    const chart = makeSvg();
    const left = 52, right = 20, top = 20, bottom = 38;
    const width = 660 - left - right, height = 280 - top - bottom;
    const xValues = points.map(function (point) { return point.attempts; });
    const xMin = Math.min.apply(null, xValues), xMax = Math.max.apply(null, xValues);
    function x(value) { return left + (xMax === xMin ? width / 2 : ((value - xMin) / (xMax - xMin)) * width); }
    function y(value) { return top + ((1 - value) / 2) * height; }
    [-1, -0.5, 0, 0.5, 1].forEach(function (value) {
      chart.appendChild(svg("line", { x1: left, x2: left + width, y1: y(value), y2: y(value), class: value === 0 ? "chart-axis" : "chart-grid" }));
      chart.appendChild(svg("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end", class: "chart-label" }, value.toFixed(1)));
    });
    const tickCount = Math.min(6, xMax - xMin + 1);
    for (let i = 0; i < tickCount; i += 1) {
      const value = Math.round(xMin + ((xMax - xMin) * i) / Math.max(1, tickCount - 1));
      chart.appendChild(svg("text", { x: x(value), y: 280 - 14, "text-anchor": "middle", class: "chart-label" }, String(value)));
    }
    chart.appendChild(svg("text", { x: left + width / 2, y: 276, "text-anchor": "middle", class: "chart-axis-title" }, "Количество попыток"));
    let segment = [];
    function flush() {
      if (segment.length > 1) chart.appendChild(svg("polyline", { points: segment.join(" "), class: "chart-line" }));
      segment = [];
    }
    points.forEach(function (point, index) {
      const previous = index > 0 ? points[index - 1] : null;
      if (point.r === null) { flush(); return; }
      if (previous && previous.r !== null && previous.attempts === point.attempts - 1) {
        if (!segment.length) segment.push((x(previous.attempts)) + "," + y(previous.r));
        segment.push(x(point.attempts) + "," + y(point.r));
      } else { flush(); segment.push(x(point.attempts) + "," + y(point.r)); }
    });
    flush();
    points.forEach(function (point) {
      if (point.r === null) return;
      const circle = svg("circle", { cx: x(point.attempts), cy: y(point.r), r: 4.5, class: "chart-dot" });
      circle.appendChild(svg("title", {}, "Попыток: " + point.attempts + ", r = " + formatR(point.r)));
      chart.appendChild(circle);
    });
    container.appendChild(chart);
  }

  function scatterChart(container, points) {
    if (!points.length) { emptyChart(container, "Пока нет завершённых попыток по абзацам."); return; }
    const chart = makeSvg();
    const left = 52, right = 20, top = 20, bottom = 38;
    const width = 660 - left - right, height = 280 - top - bottom;
    const maxAttempts = Math.max.apply(null, points.map(function (point) { return point.attempts; }).concat([2]));
    function x(value) { return left + ((value - 0.5) / (maxAttempts - 0.5)) * width; }
    function y(value) { return top + (1 - value) * height; }
    [0, 0.25, 0.5, 0.75, 1].forEach(function (value) {
      chart.appendChild(svg("line", { x1: left, x2: left + width, y1: y(value), y2: y(value), class: value === 0 ? "chart-axis" : "chart-grid" }));
      chart.appendChild(svg("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end", class: "chart-label" }, Math.round(value * 100) + "%"));
    });
    for (let value = 1; value <= maxAttempts; value += 1) {
      chart.appendChild(svg("text", { x: x(value), y: 280 - 14, "text-anchor": "middle", class: "chart-label" }, String(value)));
    }
    chart.appendChild(svg("text", { x: left + width / 2, y: 276, "text-anchor": "middle", class: "chart-axis-title" }, "Количество попыток абзаца"));
    if (points.length >= 2) {
      const xs = points.map(function (point) { return point.attempts; });
      const ys = points.map(function (point) { return point.last_ratio; });
      const mx = xs.reduce(function (a, b) { return a + b; }, 0) / xs.length;
      const my = ys.reduce(function (a, b) { return a + b; }, 0) / ys.length;
      const denom = xs.reduce(function (sum, value) { return sum + Math.pow(value - mx, 2); }, 0);
      if (denom > 1e-9) {
        const slope = xs.reduce(function (sum, value, index) { return sum + (value - mx) * (ys[index] - my); }, 0) / denom;
        const intercept = my - slope * mx;
        const x1 = 0.5, x2 = maxAttempts;
        const y1 = Math.max(0, Math.min(1, slope * x1 + intercept));
        const y2 = Math.max(0, Math.min(1, slope * x2 + intercept));
        chart.appendChild(svg("line", { x1: x(x1), y1: y(y1), x2: x(x2), y2: y(y2), class: "chart-trend" }));
      }
    }
    points.forEach(function (point) {
      const circle = svg("circle", { cx: x(point.attempts), cy: y(point.last_ratio), r: 6, class: "chart-dot" });
      circle.appendChild(svg("title", {}, shortBlock(point) + " «" + point.title + "»: попыток " + point.attempts + ", итог " + AR.pct(point.last_ratio)));
      chart.appendChild(circle);
    });
    container.appendChild(chart);
  }

  function renderColoring(container, data, selected) {
    AR.clear(container);
    const controls = AR.el("div", { class: "iteration-switch", role: "group", "aria-label": "Выбор итерации" });
    function addButton(value, label) {
      const button = AR.el("button", { type: "button", class: "iteration-btn" + (String(selected) === String(value) ? " is-active" : ""), text: label });
      button.addEventListener("click", function () { renderColoring(container, data, value); });
      controls.appendChild(button);
    }
    addButton("last", "Последняя");
    for (let i = 1; i <= data.max_iterations; i += 1) addButton(i, "Итерация " + i);
    container.appendChild(controls);

    const legend = AR.el("div", { class: "color-legend" },
      AR.el("span", { text: "0% — красный" }),
      AR.el("span", { class: "legend-bar" }),
      AR.el("span", { text: "фиолетовый — 100%" })
    );
    container.appendChild(legend);

    const list = AR.el("div", { class: "colored-blocks" });
    data.blocks.forEach(function (block) {
      let attempt = null;
      if (selected === "last") attempt = block.iterations.length ? block.iterations[block.iterations.length - 1] : null;
      else attempt = block.iterations.find(function (item) { return item.iteration === Number(selected); }) || null;
      const color = attempt ? attempt.color : { background: "hsl(220 12% 93%)", border: "hsl(220 10% 72%)", text: "hsl(220 15% 28%)" };
      const card = AR.el("article", { class: "colored-block" },
        AR.el("div", { class: "colored-block-head" },
          AR.el("span", { class: "colored-block-meta", text: "Параграф " + block.paragraph_position + " · Абзац " + block.position + " · Сложность " + block.difficulty }),
          AR.el("strong", { text: block.title })
        ),
        AR.el("p", { class: "colored-block-text", text: block.text }),
        AR.el("div", { class: "colored-block-score" },
          attempt
            ? "Итерация " + attempt.iteration + ": " + attempt.correct_count + " из " + attempt.total_count + " · " + AR.pct(attempt.correct_ratio) + (attempt.passed ? " · порог пройден" : attempt.gave_up ? " · сдался" : " · порог не пройден")
            : "В выбранной итерации попытки по этому абзацу нет"
        )
      );
      card.style.background = color.background;
      card.style.borderColor = color.border;
      card.style.color = color.text;
      list.appendChild(card);
    });
    container.appendChild(list);
  }

  function table(headers, rows) {
    const head = AR.el("thead", {}, AR.el("tr", {}, headers.map(function (header) { return AR.el("th", { text: header }); })));
    const body = AR.el("tbody", {}, rows.length ? rows.map(function (row) {
      return AR.el("tr", {}, row.map(function (cell) { return AR.el("td", {}, cell); }));
    }) : AR.el("tr", {}, AR.el("td", { colspan: headers.length, class: "muted", text: "Данных пока нет" })));
    return AR.el("div", { class: "table-wrap" }, AR.el("table", { class: "data-table" }, head, body));
  }

  async function load() {
    try {
      const data = await AR.api("/api/chapters/" + chapterId + "/analytics");
      AR.clear(app);
      app.appendChild(AR.el("nav", { class: "breadcrumbs" },
        AR.el("a", { href: "/chapters/" + chapterId, text: "← К главе" })
      ));
      app.appendChild(AR.el("header", { class: "page-head" },
        AR.el("p", { class: "eyebrow", text: "Аналитика обучения" }),
        AR.el("h1", { text: data.chapter_title }),
        AR.el("p", { class: "lead", text: "Цвет фона абзаца показывает долю верных ответов в итерации: от красного (0%) до фиолетового (100%). Коэффициент корреляции связывает итоговую успеваемость по абзацу с числом сделанных попыток." })
      ));

      const r = data.correlation.pearson_r;
      const summary = data.summary;
      const summaryRow = AR.el("div", { class: "stat-grid" },
        AR.el("div", { class: "stat-card stat-card-main" },
          AR.el("span", { class: "stat-label", text: "Коэффициент корреляции r" }),
          AR.el("strong", { class: "stat-value", text: formatR(r) }),
          AR.el("span", { class: "stat-note", text: data.correlation.interpretation })
        ),
        AR.el("div", { class: "stat-card" }, AR.el("span", { class: "stat-label", text: "Всего попыток" }), AR.el("strong", { class: "stat-value", text: String(summary.total_attempts) }), AR.el("span", { class: "stat-note", text: "по абзацам главы" })),
        AR.el("div", { class: "stat-card" }, AR.el("span", { class: "stat-label", text: "Абзацев пройдено" }), AR.el("strong", { class: "stat-value", text: summary.blocks_passed + " / " + summary.blocks_total }), AR.el("span", { class: "stat-note", text: "пропущено: " + summary.blocks_gave_up })),
        AR.el("div", { class: "stat-card" }, AR.el("span", { class: "stat-label", text: "Выходных тестов" }), AR.el("strong", { class: "stat-value", text: String(data.final_runs.length) }), AR.el("span", { class: "stat-note", text: data.final_runs.length ? "лучший: " + AR.pct(Math.max.apply(null, data.final_runs.map(function (run) { return run.correct_ratio || 0; }))) : "ещё не было" }))
      );
      app.appendChild(summaryRow);

      const coloringCard = AR.el("section", { class: "panel" },
        AR.el("h2", { text: "Текст главы в цвете итераций" }),
        AR.el("p", { class: "muted", text: "Переключайте итерации, чтобы увидеть фон каждого абзаца после соответствующей попытки." })
      );
      const coloringRoot = AR.el("div", {});
      coloringCard.appendChild(coloringRoot);
      renderColoring(coloringRoot, data, "last");
      app.appendChild(coloringCard);

      const charts = AR.el("div", { class: "chart-grid" });
      const cumCard = AR.el("section", { class: "panel chart-card" },
        AR.el("h2", { text: "Коэффициент корреляции от числа попыток" }),
        AR.el("p", { class: "muted", text: "Накопленный r Пирсона между номером попытки (1…k) и долей верных ответов в первых k попытках." })
      );
      cumulativeChart(cumCard, data.correlation.cumulative);
      const scatterCard = AR.el("section", { class: "panel chart-card" },
        AR.el("h2", { text: "Успеваемость и упорство по абзацам" }),
        AR.el("p", { class: "muted", text: "Точка — абзац: по X число попыток, по Y итоговая доля верных ответов. Пунктир — линейный тренд; r = " + formatR(r) + "." })
      );
      scatterChart(scatterCard, data.correlation.points);
      charts.appendChild(cumCard);
      charts.appendChild(scatterCard);
      app.appendChild(charts);

      const blockRows = data.blocks.map(function (block) {
        return [
          "П" + block.paragraph_position + " · А" + block.position,
          block.title,
          String(block.difficulty),
          String(block.attempts_count),
          AR.pct(block.first_ratio),
          AR.pct(block.last_ratio),
          AR.pct(block.best_ratio),
          AR.badge(AR.statusLabel(block.status), block.status === "passed" ? "success" : block.status === "gave_up" ? "warning" : "neutral")
        ];
      });
      const attemptRows = data.iterations_flat.map(function (item) {
        const swatch = AR.el("span", { class: "color-swatch" });
        swatch.style.background = item.color.background;
        swatch.style.borderColor = item.color.border;
        return [
          String(item.attempt_no),
          "П" + item.paragraph_position + " · А" + item.block_position + " — " + item.block_title,
          "№" + item.iteration,
          item.correct_count + " / " + item.total_count,
          AR.pct(item.correct_ratio),
          swatch,
          AR.fmtDate(item.completed_at)
        ];
      });
      app.appendChild(AR.el("section", { class: "panel" },
        AR.el("h2", { text: "Итоги по абзацам" }),
        table(["Абзац", "Название", "Сложность", "Попыток", "Первая доля", "Последняя доля", "Лучшая доля", "Статус"], blockRows)
      ));
      app.appendChild(AR.el("section", { class: "panel" },
        AR.el("h2", { text: "Динамика по попыткам" }),
        table(["№", "Абзац", "Итерация", "Верно", "Доля", "Цвет", "Когда"], attemptRows)
      ));
      app.appendChild(AR.el("section", { class: "panel" },
        AR.el("h2", { text: "Выходные тесты" }),
        table(["Проход", "Первый", "Результат", "Доля", "Таймер", "Начат", "Завершён"], data.final_runs.map(function (run) {
          return [
            "№" + run.run_no, run.is_first ? "да" : "нет",
            run.status === "completed" ? run.correct_count + " / " + run.total_count : "не завершён",
            run.status === "completed" ? AR.pct(run.correct_ratio) : "—",
            run.status === "completed" ? (run.timed_out ? "время вышло" : "в срок") : "—",
            AR.fmtDate(run.started_at), AR.fmtDate(run.completed_at)
          ];
        }))
      ));
    } catch (error) {
      AR.clear(app);
      const box = AR.el("div", { class: "alert alert-error" });
      AR.showError(box, error);
      app.appendChild(box);
    }
  }

  load();
})();
