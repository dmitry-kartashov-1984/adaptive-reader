(function () {
  "use strict";
  const app = document.getElementById("chapter-app");
  const chapterId = app.dataset.chapterId;

  function blockStatusBadge(block) {
    const map = {
      not_started: ["Не начат", "neutral"],
      passed: ["Пройден", "success"],
      gave_up: ["Пропущен (сдался)", "warning"],
      in_progress: ["В процессе", "info"]
    };
    const entry = map[block.status] || [block.status, "neutral"];
    return AR.badge(entry[0], entry[1]);
  }

  function renderParagraph(paragraph, chapterId) {
    const blocksWrap = AR.el("div", { class: "reading-blocks" });
    paragraph.blocks.forEach(function (block) {
      const progressBlock = paragraph.blocksProgress ? null : null;
      const textBlock = AR.el("article", { class: "reading-block" },
        AR.el("div", { class: "reading-block-head" },
          AR.el("span", { class: "difficulty-pill", text: "Сложность " + block.difficulty }),
          AR.el("h4", { text: block.title })
        ),
        AR.el("p", { class: "reading-text", text: block.text }),
        AR.el("div", { class: "reading-block-foot" },
          AR.el("span", { class: "muted", text: block.question_count + " вопросов после параграфа" }),
          paragraph.progressBlock ? null : null
        )
      );
      const progressData = paragraph.progressMap ? paragraph.progressMap[block.id] : null;
      if (progressData) {
        const footer = textBlock.querySelector(".reading-block-foot");
        footer.appendChild(blockStatusBadge(progressData));
        if (progressData.attempts_count > 0) {
          footer.appendChild(AR.el("span", { class: "muted", text: "попыток: " + progressData.attempts_count + " · последняя: " + AR.pct(progressData.last_ratio) }));
        }
      }
      blocksWrap.appendChild(textBlock);
    });

    let action;
    if (paragraph.progress.completed) {
      action = AR.el("div", { class: "paragraph-action" },
        AR.badge("Параграф завершён", "success"),
        AR.el("span", { class: "muted", text: "Все абзацы пройдены или пропущены." })
      );
    } else if (paragraph.progress.unlocked) {
      const hasAttempts = paragraph.progress.blocks.some(function (block) { return block.attempts_count > 0; });
      action = AR.el("div", { class: "paragraph-action" },
        AR.el("a", { class: "btn btn-primary", href: "/chapters/" + chapterId + "/paragraphs/" + paragraph.position, text: hasAttempts ? "Продолжить тест параграфа" : "Пройти тест параграфа" }),
        AR.el("span", { class: "muted", text: "Вопросы появятся после прочтения параграфа; правильные ответы не показываются." })
      );
    } else {
      action = AR.el("div", { class: "paragraph-action" },
        AR.el("button", { class: "btn btn-ghost", type: "button", disabled: true, text: "Тест откроется после предыдущего параграфа" })
      );
    }

    return AR.el("section", { class: "reading-paragraph" + (paragraph.progress.unlocked ? "" : " is-locked") },
      AR.el("header", { class: "paragraph-head" },
        AR.el("div", {},
          AR.el("p", { class: "eyebrow", text: "Параграф " + paragraph.position }),
          AR.el("h2", { text: paragraph.title })
        ),
        AR.el("div", { class: "paragraph-head-side" },
          AR.badge(paragraph.progress.completed ? "Завершён" : paragraph.progress.unlocked ? "Доступен" : "Заблокирован", paragraph.progress.completed ? "success" : paragraph.progress.unlocked ? "info" : "neutral")
        )
      ),
      blocksWrap,
      action
    );
  }

  async function load() {
    try {
      const results = await Promise.all([
        AR.api("/api/chapters/" + chapterId),
        AR.api("/api/chapters/" + chapterId + "/progress")
      ]);
      const chapter = results[0];
      const progress = results[1];
      const progressByParagraph = {};
      progress.paragraphs.forEach(function (item) { progressByParagraph[item.paragraph_id] = item; });

      const paragraphCount = chapter.paragraphs.length;
      const blockCount = chapter.paragraphs.reduce(function (sum, paragraph) { return sum + paragraph.blocks.length; }, 0);
      const progressValues = progress.paragraphs.map(function (paragraph) { return paragraph.paragraph_id + ":" + (paragraph.completed ? "1" : "0"); }).join("|");

      const html = [];
      const wrapper = AR.el("div", {});
      wrapper.appendChild(AR.el("nav", { class: "breadcrumbs", "aria-label": "Навигация" },
        AR.el("a", { href: "/library", text: "Библиотека" }),
        AR.el("span", { text: "/" }),
        AR.el("span", { text: chapter.title })
      ));

      wrapper.appendChild(AR.el("header", { class: "chapter-hero" },
        AR.el("div", { class: "chapter-hero-main" },
          AR.el("p", { class: "eyebrow", text: progress.chapter_completed ? "Глава прочитана и пройдена" : "Чтение главы" }),
          AR.el("h1", { text: chapter.title }),
          AR.el("p", { class: "lead", text: chapter.description || "" }),
          AR.el("div", { class: "meta-row" },
            AR.el("span", { text: "Параграфов: " + paragraphCount }),
            AR.el("span", { text: "Абзацев: " + blockCount }),
            AR.el("span", { text: "Порог абзаца: " + AR.pct(progress.threshold) }),
            AR.el("span", { text: "Выходной тест: 12 вопросов" }),
            AR.el("span", { text: "Первый проход: 15 минут" })
          )
        ),
        AR.el("aside", { class: "rule-card" },
          AR.el("h3", { text: "Как проходит обучение" }),
          AR.el("ol", { class: "rule-list" },
            AR.el("li", { text: "Прочитайте параграф: абзацы идут от простого к сложному." }),
            AR.el("li", { text: "Ответьте на вопросы. Если доля верных ниже порога, абзац вернётся — правильные ответы не раскрываются." }),
            AR.el("li", { text: "Можно сдаться и перейти дальше: абзац засчитается как пропущенный." }),
            AR.el("li", { text: "После двух параграфов — выходной тест из 12 вопросов; на первом проходе действует таймер 15 минут." }),
            AR.el("li", { text: "В аналитике текст раскрашивается по итерациям и строятся графики." })
          )
        )
      ));

      wrapper.appendChild(AR.el("div", { class: "chapter-layout" },
        AR.el("div", { class: "chapter-reader" },
          chapter.paragraphs.map(function (paragraph) {
            const progressData = progressByParagraph[paragraph.id] || { paragraph_id: paragraph.id, position: paragraph.position, unlocked: paragraph.position === 1, completed: false, blocks: [] };
            const progressMap = {};
            progressData.blocks.forEach(function (block) { progressMap[block.block_id] = block; });
            return renderParagraph({
              id: paragraph.id,
              position: paragraph.position,
              title: paragraph.title,
              blocks: paragraph.blocks,
              progress: progressData,
              progressMap: progressMap
            }, chapter.id);
          })
        ),
        AR.el("aside", { class: "chapter-side" },
          AR.el("section", { class: "side-card" },
            AR.el("p", { class: "eyebrow", text: "Итог главы" }),
            AR.el("h3", { text: "Выходной тест" }),
            AR.el("p", { class: "muted", text: "12 вопросов, которые встречались в тестах параграфов. Верно отвеченные вопросы сохраняются, неверно отвеченные заменяются наиболее близкими по смыслу — без подсказок." }),
            progress.final_ready
              ? AR.el("a", { class: "btn btn-primary btn-block", href: "/chapters/" + chapter.id + "/final", text: progress.final_runs.length ? "Пройти выходной тест ещё раз" : "Начать выходной тест" })
              : AR.el("div", { class: "locked-note" },
                  AR.el("strong", { text: "Тест пока недоступен. " }),
                  document.createTextNode(progress.final_blocked_reason || "Завершите оба параграфа.")
                ),
            progress.final_runs && progress.final_runs.length ? AR.el("div", { class: "final-mini-list" },
              progress.final_runs.map(function (run) {
                return AR.el("div", { class: "final-mini-row" },
                  AR.el("span", { text: "Проход №" + run.run_no + (run.is_first ? " (первый)" : "") }),
                  AR.el("span", { class: run.status === "completed" ? (run.correct_ratio >= progress.threshold ? "good" : "warn") : "muted", text: run.status === "completed" ? AR.pct(run.correct_ratio) + (run.timed_out ? " · время вышло" : "") : "не завершён" })
                );
              })
            ) : null
          ),
          AR.el("section", { class: "side-card side-card-accent" },
            AR.el("p", { class: "eyebrow", text: "Результаты" }),
            AR.el("h3", { text: "Аналитика обучения" }),
            AR.el("p", { class: "muted", text: "Цветовая карта итераций, таблицы попыток, коэффициент корреляции и графики." }),
            AR.el("a", { class: "btn btn-secondary btn-block", href: "/chapters/" + chapter.id + "/analytics", text: "Открыть аналитику" })
          ),
          AR.el("a", { class: "back-link", href: "/library", text: "← Вернуться в библиотеку" })
        )
      ));
      AR.clear(app);
      app.appendChild(wrapper);
    } catch (error) {
      AR.clear(app);
      const box = AR.el("div", { class: "alert alert-error" });
      AR.showError(box, error);
      app.appendChild(box);
    }
  }

  load();
})();
