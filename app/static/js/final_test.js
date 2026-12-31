(function () {
  "use strict";
  const app = document.getElementById("final-app");
  const chapterId = app.dataset.chapterId;
  let state = { run: null, timerId: null, submitted: false, deadlineMs: null };

  function stopTimer() {
    if (state.timerId) window.clearInterval(state.timerId);
    state.timerId = null;
  }

  function formatClock(seconds) {
    const safe = Math.max(0, seconds);
    return String(Math.floor(safe / 60)).padStart(2, "0") + ":" + String(safe % 60).padStart(2, "0");
  }

  function renderBlocked(error) {
    AR.clear(app);
    app.appendChild(AR.el("nav", { class: "breadcrumbs" },
      AR.el("a", { href: "/chapters/" + chapterId, text: "← К главе" })
    ));
    app.appendChild(AR.el("section", { class: "state-card" },
      AR.el("p", { class: "eyebrow", text: "Выходной тест" }),
      AR.el("h2", { text: "Тест пока недоступен" }),
      AR.el("p", { class: "lead", text: error.message }),
      AR.el("a", { class: "btn btn-primary", href: "/chapters/" + chapterId, text: "К главе" })
    ));
  }

  function renderResult(result) {
    stopTimer();
    state.submitted = true;
    AR.clear(app);
    app.appendChild(AR.el("nav", { class: "breadcrumbs" }, AR.el("a", { href: "/chapters/" + chapterId, text: "← К главе" })));
    const passedThreshold = result.correct_ratio >= 0.5;
    app.appendChild(AR.el("section", { class: "state-card result-card" },
      AR.el("p", { class: "eyebrow", text: "Выходной тест · проход №" + result.run_no }),
      AR.el("h1", { text: "Тест завершён" }),
      result.timed_out ? AR.el("div", { class: "alert alert-warning", text: "Время первого прохода (15 минут) истекло. Ответы после окончания времени не учитывались." }) : null,
      AR.el("div", { class: "score-big" },
        AR.el("span", { class: "score-number", text: AR.pct(result.correct_ratio) }),
        AR.el("span", { class: "muted", text: result.correct_count + " из " + result.total_count + " верных ответов" })
      ),
      AR.el("p", { class: "lead", text: "Правильные ответы и подсказки не показываются. Итог сохранён в журнале и аналитике." }),
      AR.el("div", { class: "button-row" },
        AR.el("a", { class: "btn btn-primary", href: "/chapters/" + chapterId + "/analytics", text: "Открыть аналитику" }),
        AR.el("button", { class: "btn btn-secondary", type: "button", text: "Пройти ещё раз", onClick: startRun }),
        AR.el("a", { class: "btn btn-ghost", href: "/chapters/" + chapterId, text: "К главе" })
      ),
      AR.el("p", { class: "muted small", text: "Повторный проход выполняется без таймера: 15 минут действуют только на первом проходе выходного теста по главе." })
    ));
  }

  async function submit(auto) {
    if (state.submitted || !state.run) return;
    state.submitted = true;
    stopTimer();
    const questions = state.run.questions;
    const answers = questions.map(function (question) {
      const input = document.querySelector('input[data-question-id="' + question.question_id + '"]');
      return { question_id: question.question_id, answer: input ? input.value.trim() : "" };
    });
    const status = document.getElementById("final-status");
    if (status) {
      status.hidden = false;
      status.textContent = auto ? "Время вышло — отправляем ответы..." : "Проверяем ответы...";
    }
    document.querySelectorAll("#final-form input, #final-form button").forEach(function (node) { node.disabled = true; });
    try {
      const result = await AR.api("/api/final-runs/" + state.run.run_id + "/submit", { method: "POST", body: { answers: answers } });
      renderResult(result);
    } catch (error) {
      if (error.status === 409 || error.status === 404) {
        try {
          const latest = await AR.api("/api/final-runs/" + state.run.run_id);
          if (latest.result) { renderResult(latest.result); return; }
        } catch (ignored) { /* fall through */ }
      }
      state.submitted = false;
      if (status) {
        status.hidden = false;
        status.textContent = "Ошибка: " + error.message;
        status.className = "alert alert-error";
      }
      document.querySelectorAll("#final-form input").forEach(function (node) { node.disabled = false; });
      const button = document.getElementById("final-submit");
      if (button) button.disabled = false;
    }
  }

  function startTimer(run) {
    stopTimer();
    state.deadlineMs = Date.now() + Math.max(0, run.remaining_seconds || 0) * 1000;
    const timer = document.getElementById("final-timer");
    function tick() {
      const remaining = Math.max(0, Math.ceil((state.deadlineMs - Date.now()) / 1000));
      if (timer) {
        timer.textContent = formatClock(remaining);
        timer.classList.toggle("is-urgent", remaining <= 60);
      }
      if (remaining <= 0) {
        stopTimer();
        submit(true);
      }
    }
    tick();
    if ((run.remaining_seconds || 0) > 0) state.timerId = window.setInterval(tick, 250);
  }

  function renderRun(run) {
    AR.clear(app);
    state.run = run;
    state.submitted = false;
    app.appendChild(AR.el("nav", { class: "breadcrumbs" },
      AR.el("a", { href: "/chapters/" + chapterId, text: "← К главе" }),
      AR.el("span", { text: "/" }),
      AR.el("span", { text: "Выходной тест" })
    ));
    const top = AR.el("header", { class: "page-head final-head" });
    const titleWrap = AR.el("div", {},
      AR.el("p", { class: "eyebrow", text: "Выходной тест · 12 вопросов" }),
      AR.el("h1", { text: "Итоговая проверка главы" }),
      AR.el("p", { class: "lead", text: "Вопросы уже встречались в тестах параграфов. Верно отвеченные сохранены, неверно отвеченные заменены близкими по смыслу. Подсказок и правильных ответов нет." }),
      AR.el("div", { class: "meta-row" },
        AR.el("span", { text: "Проход №" + run.run_no + (run.is_first ? " · первый" : " · повторный") }),
        run.deadline_at ? AR.el("span", { text: "Таймер: 15 минут" }) : AR.el("span", { text: "Без таймера" })
      ),
      run.resumed ? AR.el("div", { class: "alert alert-info", text: "Тест продолжен с сохранённым временем — таймер не сбрасывается." }) : null
    );
    top.appendChild(titleWrap);
    if (run.deadline_at) {
      top.appendChild(AR.el("div", { class: "timer-card" },
        AR.el("span", { class: "timer-label", text: "Осталось времени" }),
        AR.el("strong", { id: "final-timer", class: "timer-value", text: formatClock(run.remaining_seconds || 0) })
      ));
    }
    app.appendChild(top);

    const form = AR.el("form", { id: "final-form", class: "final-form", novalidate: true });
    run.questions.forEach(function (question) {
      form.appendChild(AR.el("label", { class: "question-field final-question" },
        AR.el("span", { class: "question-label" },
          AR.el("span", { class: "question-number", text: question.position }),
          AR.el("span", { text: question.text })
        ),
        AR.el("input", { type: "text", autocomplete: "off", placeholder: "Краткий ответ (можно оставить пустым)", "data-question-id": question.question_id })
      ));
    });
    form.appendChild(AR.el("div", { id: "final-status", class: "alert", hidden: true, role: "status" }));
    form.appendChild(AR.el("div", { class: "final-actions" },
      AR.el("button", { id: "final-submit", class: "btn btn-primary btn-large", type: "submit", text: "Завершить тест и проверить" }),
      AR.el("span", { class: "muted small", text: run.deadline_at ? "По истечении времени ответы отправятся автоматически; сервер проверяет срок." : "Таймер на повторный проход не распространяется." })
    ));
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (window.confirm("Завершить выходной тест и отправить ответы? Изменить ответы после отправки будет нельзя.")) submit(false);
    });
    app.appendChild(form);
    if (run.deadline_at) startTimer(run);
  }

  async function startRun() {
    stopTimer();
    AR.clear(app);
    app.appendChild(AR.el("div", { class: "state-card" }, AR.el("p", { class: "lead", text: "Готовим выходной тест..." })));
    try {
      const run = await AR.api("/api/chapters/" + chapterId + "/final/start", { method: "POST" });
      renderRun(run);
    } catch (error) {
      renderBlocked(error);
    }
  }

  startRun();
})();
