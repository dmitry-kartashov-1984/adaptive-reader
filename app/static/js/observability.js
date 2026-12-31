(function () {
  "use strict";
  const app = document.getElementById("obs-app");
  const errorBox = document.getElementById("obs-error");
  const refreshButton = document.getElementById("obs-refresh");
  const processButton = document.getElementById("obs-process");
  const el = AR.el;

  function clearError() {
    errorBox.hidden = true;
    AR.clear(errorBox);
  }

  function metricCard(title, value, subtitle, tone) {
    return el("div", { class: "metric-card metric-" + (tone || "neutral") },
      el("div", { class: "metric-title", text: title }),
      el("div", { class: "metric-value", text: value }),
      el("div", { class: "metric-subtitle", text: subtitle || "" })
    );
  }

  function statusBadge(ok, okText, failText) {
    return AR.badge(ok ? (okText || "SLO выполняется") : (failText || "SLO нарушен"), ok ? "success" : "danger");
  }

  function formatRate(value) {
    if (value === null || value === undefined) return "—";
    return (Number(value) * 100).toFixed(3) + "%";
  }

  function formatSeconds(value) {
    if (value === null || value === undefined) return "—";
    return Number(value).toFixed(1) + " с";
  }

  function section(title, children) {
    return el("section", { class: "card obs-section" },
      el("h2", { class: "section-title", text: title }),
      children
    );
  }

  function buildTable(headers, rows) {
    return el("div", { class: "table-wrap" },
      el("table", { class: "data-table" },
        el("thead", null, el("tr", null, headers.map(function (header) {
          return el("th", { text: header });
        }))),
        el("tbody", null, rows)
      )
    );
  }

  function renderSlo(report) {
    const slos = report.slos;
    const cards = el("div", { class: "metric-grid" },
      metricCard("Доступность (28 дн.)", formatRate(slos.availability.sli),
        "цель ≥ " + formatRate(slos.availability.target) + " · 5xx: " + slos.availability.errors_5xx +
        " из " + slos.availability.requests_total,
        slos.availability.met ? "success" : "danger"),
      metricCard("Задержка p99", slos.latency.p99_upper_ms + " мс",
        "цель < " + slos.latency.slo_ms + " мс · доля ≤ порога: " + formatRate(slos.latency.sli),
        slos.latency.met ? "success" : "danger"),
      metricCard("Бюджет ошибок", slos.error_budget.remaining_minutes + " мин",
        "израсходовано " + slos.error_budget.consumed_percent + "% · плохих минут: " +
        slos.error_budget.bad_minutes + " из " + slos.error_budget.budget_minutes_total,
        slos.error_budget.exhausted ? "danger" : "success"),
      metricCard("Доставка уведомлений", formatRate(slos.delivery.sli),
        "успешных: " + slos.delivery.sent + " / " + slos.delivery.attempts_total +
        " · в пределах " + slos.delivery.within_seconds + " с: " + formatRate(slos.delivery.within_rate),
        slos.delivery.met ? "success" : "danger"),
      metricCard("Свежесть очереди", formatSeconds(slos.outbox_freshness.oldest_age_seconds),
        "порог ≤ " + slos.outbox_freshness.max_age_seconds + " с · backlog: " +
        slos.outbox_freshness.backlog + " · DLQ: " + slos.outbox_freshness.dlq,
        slos.outbox_freshness.met ? "success" : "danger"),
      metricCard("Итог по SLO", report.overall_met ? "Норма" : "Есть нарушения",
        "обновлено " + AR.fmtDate(report.generated_at),
        report.overall_met ? "success" : "danger")
    );
    return section("SLI/SLO и бюджет ошибок", [
      cards,
      el("p", { class: "muted", text: "Окно расчёта: " + report.window.days + " дн. с " +
        AR.fmtDate(report.window.started_at) + " по " + AR.fmtDate(report.window.ended_at) }),
      el("div", { class: "slo-status-row" },
        statusBadge(slos.availability.met, "Доступность: ок", "Доступность: нарушена"),
        " ",
        statusBadge(slos.latency.met, "Задержка: ок", "Задержка: нарушена"),
        " ",
        statusBadge(slos.delivery.met, "Доставка: ок", "Доставка: нарушена"),
        " ",
        statusBadge(slos.outbox_freshness.met, "Очередь: ок", "Очередь: отстаёт"),
        " ",
        statusBadge(!slos.error_budget.exhausted, "Бюджет ошибок есть", "Бюджет ошибок исчерпан")
      )
    ]);
  }

  function renderBusiness(report) {
    const b = report.business;
    const funnelRows = report.funnel.map(function (item) {
      return el("tr", null,
        el("td", { text: item.title }),
        el("td", { text: String(item.count) }),
        el("td", { text: formatRate(item.conversion_from_start) })
      );
    });
    const metrics = el("div", { class: "metric-grid" },
      metricCard("Студентов", String(b.students_total), "за окно: " + b.students_registered_window),
      metricCard("Попыток по абзацам", String(b.block_attempts_total),
        "за окно: " + b.block_attempts_window + " · успешность: " + formatRate(b.block_pass_rate)),
      metricCard("Отказов (сдался)", String(b.blocks_given_up_total), "за всё время"),
      metricCard("Выходных тестов", String(b.final_tests_completed_total),
        "за окно: " + b.final_tests_completed_window + " · сдано: " + formatRate(b.final_pass_rate) +
        " · средний балл: " + formatRate(b.final_average_ratio))
    );
    return section("Бизнес-метрики и воронка", [
      metrics,
      buildTable(["Этап воронки", "Пользователей", "Доля от регистраций"], funnelRows)
    ]);
  }

  function renderCacheAndQueue(report, queue) {
    const cache = report.cache;
    const cacheCard = metricCard("Кеш", cache.backend + (cache.degraded ? " (деградация)" : ""),
      "hits: " + cache.hits + " · misses: " + cache.misses + " · hit-rate: " +
      formatRate(cache.hit_rate) + " · ошибок: " + cache.errors,
      cache.degraded ? "danger" : "success");
    const stats = queue.stats;
    const queueCards = el("div", { class: "metric-grid" },
      cacheCard,
      metricCard("Очередь (outbox)", String(stats.backlog),
        "pending: " + stats.pending + " · processing: " + stats.processing + " · DLQ: " + stats.dlq),
      metricCard("Старейшее событие", formatSeconds(stats.oldest_age_seconds),
        "порог ≤ " + stats.max_age_seconds + " с · max попыток: " + stats.max_attempts)
    );
    const eventRows = queue.events.map(function (event) {
      const retryButton = event.state === "dlq"
        ? el("button", {
            class: "btn btn-small",
            type: "button",
            text: "Повторить",
            onclick: function () { retryEvent(event.id); }
          })
        : el("span", { class: "muted", text: "—" });
      const lastError = event.last_error ? el("span", { title: event.last_error, text: event.last_error.slice(0, 60) }) : "—";
      return el("tr", null,
        el("td", { text: String(event.id) }),
        el("td", { text: event.event_type }),
        el("td", null, AR.badge(event.state, event.state === "delivered" ? "success" : (event.state === "dlq" ? "danger" : "neutral"))),
        el("td", { text: event.attempts + " / " + event.max_attempts }),
        el("td", { text: AR.fmtDate(event.created_at) }),
        el("td", { text: event.delivered_at ? AR.fmtDate(event.delivered_at) : "—" }),
        el("td", null, lastError),
        el("td", null, retryButton)
      );
    });
    return section("Кеш, очередь и DLQ", [
      queueCards,
      buildTable(["ID", "Событие", "Статус", "Попытки", "Создано", "Доставлено", "Последняя ошибка", "Действие"], eventRows)
    ]);
  }

  function render(report, queue) {
    AR.clear(app);
    app.appendChild(renderSlo(report));
    app.appendChild(renderBusiness(report));
    app.appendChild(renderCacheAndQueue(report, queue));
  }

  async function load() {
    clearError();
    try {
      const results = await Promise.all([
        AR.api("/api/admin/observability"),
        AR.api("/api/admin/queue?limit=50")
      ]);
      render(results[0], results[1]);
    } catch (error) {
      AR.showError(errorBox, error);
    }
  }

  async function processQueue() {
    clearError();
    try {
      const response = await AR.api("/api/admin/queue/process", { method: "POST" });
      const summary = response.summary;
      const message = el("div", { class: "notice", text:
        "Обработано: захвачено " + summary.claimed + ", доставлено " + summary.delivered +
        ", повторов " + summary.failed + ", в DLQ " + summary.dead_lettered +
        ", дублей " + summary.duplicate + ", восстановлено аренд " + summary.recovered });
      app.parentNode.insertBefore(message, app.nextSibling);
      window.setTimeout(function () { message.remove(); }, 6000);
      await load();
    } catch (error) {
      AR.showError(errorBox, error);
    }
  }

  async function retryEvent(eventId) {
    clearError();
    try {
      await AR.api("/api/admin/queue/" + eventId + "/retry", { method: "POST" });
      await load();
    } catch (error) {
      AR.showError(errorBox, error);
    }
  }

  refreshButton.addEventListener("click", load);
  processButton.addEventListener("click", processQueue);
  document.addEventListener("DOMContentLoaded", load);
})();
