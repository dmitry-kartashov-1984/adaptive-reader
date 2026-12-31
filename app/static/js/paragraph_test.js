(function () {
  "use strict";
  const app = document.getElementById("paragraph-app");
  const chapterId = app.dataset.chapterId;
  const paragraphId = app.dataset.paragraphId;
  const position = app.dataset.position;

  function heading(paragraphTitle, threshold) {
    return AR.el("header", { class: "page-head" },
      AR.el("nav", { class: "breadcrumbs" },
        AR.el("a", { href: "/chapters/" + chapterId, text: "← К главе" }),
        AR.el("span", { text: "/" }),
        AR.el("span", { text: "Тест параграфа " + position })
      ),
      AR.el("p", { class: "eyebrow", text: "Поэтапный тест" }),
      AR.el("h1", { text: "Параграф " + position + ". " + paragraphTitle }),
      AR.el("p", { class: "lead", text: "Отвечайте на вопросы по каждому абзацу. Порог — " + AR.pct(threshold) + " верных ответов. Если порог не пройден, абзац вернётся; правильные ответы не показываются. Можно сдаться и перейти дальше." })
    );
  }

  function completionPanel(test, progress) {
    const chapterCompleted = progress && progress.chapter_completed;
    const nextPosition = Number(position) + 1;
    return AR.el("section", { class: "state-card" },
      AR.el("p", { class: "eyebrow", text: "Параграф завершён" }),
      AR.el("h2", { text: "Все абзацы параграфа " + position + " завершены" }),
      AR.el("p", { class: "lead", text: chapterCompleted ? "Оба параграфа завершены. Можно переходить к выходному тесту из 12 вопросов." : "Можно переходить к следующему параграфу." }),
      AR.el("div", { class: "button-row" },
        chapterCompleted
          ? AR.el("a", { class: "btn btn-primary", href: "/chapters/" + chapterId + "/final", text: "К выходному тесту" })
          : null,
        !chapterCompleted && nextPosition <= 2
          ? AR.el("a", { class: "btn btn-primary", href: "/chapters/" + chapterId + "/paragraphs/" + nextPosition, text: "К параграфу " + nextPosition })
          : null,
        AR.el("a", { class: "btn btn-ghost", href: "/chapters/" + chapterId, text: "К главе" }),
        AR.el("a", { class: "btn btn-ghost", href: "/chapters/" + chapterId + "/analytics", text: "Аналитика" })
      )
    );
  }

  function renderBlock(block, threshold) {
    const card = AR.el("article", { class: "test-card", dataset: { blockId: block.id } });
    const iterationBadge = AR.badge("Попытка №" + block.iteration, "info");
    card.appendChild(AR.el("header", { class: "test-card-head" },
      AR.el("div", {},
        AR.el("span", { class: "difficulty-pill", text: "Сложность " + block.difficulty }),
        AR.el("h2", { text: block.title })
      ),
      iterationBadge
    ));
    card.appendChild(AR.el("div", { class: "block-reread" },
      AR.el("p", { class: "block-reread-label", text: "Текст абзаца" }),
      AR.el("p", { class: "reading-text", text: block.text })
    ));

    const form = AR.el("form", { class: "question-list", novalidate: true });
    block.questions.forEach(function (question) {
      form.appendChild(AR.el("label", { class: "question-field" },
        AR.el("span", { class: "question-label" },
          AR.el("span", { class: "question-number", text: question.position }),
          AR.el("span", { text: question.text })
        ),
        AR.el("input", { type: "text", name: "q_" + question.id, autocomplete: "off", placeholder: "Введите краткий ответ", "data-question-id": question.id })
      ));
    });
    const feedback = AR.el("div", { class: "attempt-feedback", hidden: true, role: "status" });
    const submit = AR.el("button", { class: "btn btn-primary", type: "submit", text: "Проверить абзац" });
    const giveUp = AR.el("button", { class: "btn btn-ghost", type: "button", text: "Сдаться и перейти дальше" });
    form.appendChild(AR.el("div", { class: "test-actions" }, submit, giveUp));
    form.appendChild(feedback);
    card.appendChild(form);

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      feedback.hidden = true;
      const inputs = Array.from(form.querySelectorAll("input[data-question-id]"));
      const empty = inputs.filter(function (input) { return !input.value.trim(); });
      if (empty.length) {
        inputs.forEach(function (input) { input.classList.toggle("is-invalid", !input.value.trim()); });
        feedback.className = "attempt-feedback is-fail";
        feedback.textContent = "Ответьте на все вопросы абзаца. Если не знаете ответ, можно сдаться и перейти дальше.";
        feedback.hidden = false;
        return;
      }
      inputs.forEach(function (input) { input.classList.remove("is-invalid"); });
      const answers = inputs.map(function (input) {
        return { question_id: Number(input.dataset.questionId), answer: input.value.trim() };
      });
      submit.disabled = true;
      giveUp.disabled = true;
      try {
        const result = await AR.api("/api/blocks/" + block.id + "/attempts", { method: "POST", body: { answers: answers } });
        if (result.passed) {
          feedback.className = "attempt-feedback is-pass";
          feedback.textContent = "Порог пройден: " + result.correct_count + " из " + result.total_count + " (" + AR.pct(result.correct_ratio) + "). Абзац зачтён.";
          feedback.hidden = false;
          window.setTimeout(load, 650);
        } else {
          feedback.className = "attempt-feedback is-fail";
          feedback.textContent = "Порог не пройден: " + result.correct_count + " из " + result.total_count + " (" + AR.pct(result.correct_ratio) + "). Нужно не менее " + AR.pct(result.threshold) + ". Абзац будет показан снова — правильные ответы не раскрываются.";
          feedback.hidden = false;
          block.iteration = result.iteration + 1;
          iterationBadge.textContent = "Попытка №" + block.iteration;
          inputs.forEach(function (input) { input.value = ""; });
          submit.disabled = false;
          giveUp.disabled = false;
          card.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      } catch (error) {
        feedback.className = "attempt-feedback is-fail";
        feedback.textContent = error.message;
        feedback.hidden = false;
        submit.disabled = false;
        giveUp.disabled = false;
      }
    });

    giveUp.addEventListener("click", async function () {
      if (!window.confirm("Сдаться и завершить этот абзац как непройденный? Переход к следующему абзацу или параграфу станет доступен.")) return;
      submit.disabled = true;
      giveUp.disabled = true;
      feedback.className = "attempt-feedback";
      feedback.textContent = "Сохраняем...";
      feedback.hidden = false;
      try {
        await AR.api("/api/blocks/" + block.id + "/give-up", { method: "POST" });
        window.setTimeout(load, 250);
      } catch (error) {
        feedback.className = "attempt-feedback is-fail";
        feedback.textContent = error.message;
        giveUp.disabled = false;
        submit.disabled = false;
      }
    });
    return card;
  }

  async function load() {
    try {
      const progress = await AR.api("/api/chapters/" + chapterId + "/progress");
      let test;
      try {
        test = await AR.api("/api/paragraphs/" + paragraphId + "/test");
      } catch (error) {
        AR.clear(app);
        app.appendChild(heading(progress.paragraphs[Number(position) - 1] ? progress.paragraphs[Number(position) - 1].title : "", progress.threshold));
        app.appendChild(AR.el("div", { class: "alert alert-error" },
          AR.el("strong", { text: "Тест недоступен. " }), document.createTextNode(error.message),
          AR.el("div", { class: "alert-action" }, AR.el("a", { class: "btn btn-secondary btn-small", href: "/chapters/" + chapterId, text: "К главе" }))
        ));
        return;
      }
      AR.clear(app);
      app.appendChild(heading(test.paragraph_title, progress.threshold));
      const paragraphProgress = progress.paragraphs.find(function (item) { return item.paragraph_id === Number(paragraphId); });
      if (paragraphProgress) {
        const chips = AR.el("div", { class: "status-chips" }, AR.el("span", { class: "muted", text: "Абзацы параграфа:" }));
        paragraphProgress.blocks.forEach(function (block) {
          const tone = block.status === "passed" ? "success" : block.status === "gave_up" ? "warning" : block.status === "in_progress" ? "info" : "neutral";
          chips.appendChild(AR.badge("№" + block.position + " · " + AR.statusLabel(block.status) + (block.attempts_count ? " · попыток " + block.attempts_count : ""), tone));
        });
        app.appendChild(chips);
      }
      if (test.completed) {
        app.appendChild(completionPanel(test, progress));
        return;
      }
      const list = AR.el("div", { class: "test-list" });
      test.blocks.forEach(function (block) { list.appendChild(renderBlock(block, progress.threshold)); });
      app.appendChild(list);
    } catch (error) {
      AR.clear(app);
      const box = AR.el("div", { class: "alert alert-error" });
      AR.showError(box, error);
      app.appendChild(box);
    }
  }

  load();
})();
