(function () {
  "use strict";
  const app = document.getElementById("admin-app");
  let chapters = [];
  let selectedId = null;
  let structure = null;

  function field(label, input) {
    return AR.el("label", { class: "field" }, AR.el("span", { text: label }), input);
  }
  function notify(message, isError) {
    const box = AR.el("div", { class: "alert " + (isError ? "alert-error" : "alert-success"), text: message });
    app.insertBefore(box, app.firstChild);
    window.setTimeout(function () { box.remove(); }, 4000);
  }
  async function refresh() {
    const data = await AR.api("/api/chapters?page=1&size=50");
    chapters = data.items;
    if (!chapters.some(function (item) { return item.id === selectedId; })) selectedId = chapters.length ? chapters[0].id : null;
    if (selectedId) structure = await AR.api("/api/admin/chapters/" + selectedId + "/structure");
    else structure = null;
    render();
  }
  async function mutate(action, okMessage) {
    try { await action(); notify(okMessage || "Сохранено", false); await refresh(); }
    catch (error) { notify(error.message, true); }
  }

  function render() {
    AR.clear(app);
    app.appendChild(AR.el("header", { class: "page-head" },
      AR.el("p", { class: "eyebrow", text: "Админ-панель" }),
      AR.el("h1", { text: "Управление главами, вопросами и ключами" }),
      AR.el("p", { class: "lead", text: "Ключи ответов принимаются только при создании или замене и сразу сохраняются в БД в виде PBKDF2-хеша. Открытые ключи и хеши через API не возвращаются." })
    ));
    const layout = AR.el("div", { class: "admin-layout" });
    const sidebar = AR.el("aside", { class: "panel admin-sidebar" },
      AR.el("h2", { text: "Главы" }),
      AR.el("div", { class: "admin-chapter-list" }, chapters.map(function (chapter) {
        return AR.el("button", { type: "button", class: "admin-chapter-btn" + (chapter.id === selectedId ? " is-active" : ""), onClick: function () { selectedId = chapter.id; refresh(); } },
          AR.el("span", { text: chapter.title }),
          AR.badge(chapter.is_published ? "опубликована" : "черновик", chapter.is_published ? "success" : "warning")
        );
      }))
    );
    const newChapterForm = AR.el("form", { class: "form-stack admin-mini-form" },
      AR.el("h3", { text: "Новая глава" }),
      field("Название", AR.el("input", { name: "title", required: true, placeholder: "Название главы" })),
      field("Описание", AR.el("textarea", { name: "description", rows: "2", placeholder: "Краткое описание" })),
      AR.el("button", { class: "btn btn-secondary btn-small", type: "submit", text: "Создать главу" })
    );
    newChapterForm.addEventListener("submit", function (event) {
      event.preventDefault();
      const form = new FormData(newChapterForm);
      mutate(async function () {
        const created = await AR.api("/api/admin/chapters", { method: "POST", body: { title: form.get("title"), description: form.get("description") || "", is_published: true } });
        selectedId = created.id;
      }, "Глава создана");
    });
    sidebar.appendChild(newChapterForm);
    layout.appendChild(sidebar);

    const main = AR.el("div", { class: "admin-main" });
    if (!structure) {
      main.appendChild(AR.el("div", { class: "panel" }, AR.el("p", { class: "muted", text: "Глав пока нет. Создайте первую главу слева." })));
    } else {
      main.appendChild(renderChapterEditor(structure));
      structure.paragraphs.forEach(function (paragraph) { main.appendChild(renderParagraph(paragraph)); });
      if (structure.paragraphs.length < 2) {
        const pform = AR.el("form", { class: "panel form-stack" },
          AR.el("h2", { text: "Добавить параграф " + (structure.paragraphs.length + 1) }),
          field("Название параграфа", AR.el("input", { name: "title", required: true, minlength: "2" })),
          AR.el("button", { class: "btn btn-primary", type: "submit", text: "Добавить параграф" })
        );
        pform.addEventListener("submit", function (event) {
          event.preventDefault();
          mutate(function () { return AR.api("/api/admin/chapters/" + structure.id + "/paragraphs", { method: "POST", body: { title: new FormData(pform).get("title") } }); }, "Параграф добавлен");
        });
        main.appendChild(pform);
      }
    }
    layout.appendChild(main);
    app.appendChild(layout);
  }

  function renderChapterEditor(chapter) {
    const form = AR.el("form", { class: "panel form-stack" },
      AR.el("h2", { text: "Параметры главы" }),
      field("Название", AR.el("input", { name: "title", required: true, value: chapter.title })),
      field("Описание", AR.el("textarea", { name: "description", rows: "2" }, chapter.description || "")),
      AR.el("label", { class: "check-field" }, AR.el("input", { type: "checkbox", name: "is_published", checked: chapter.is_published }), AR.el("span", { text: "Опубликована для студентов" })),
      AR.el("div", { class: "button-row" },
        AR.el("button", { class: "btn btn-secondary btn-small", type: "submit", text: "Сохранить главу" }),
        AR.el("button", { class: "btn btn-danger btn-small", type: "button", text: "Удалить главу", onClick: function () {
          if (!window.confirm("Удалить главу «" + chapter.title + "» вместе со всеми параграфами и вопросами?")) return;
          mutate(function () { return AR.api("/api/admin/chapters/" + chapter.id, { method: "DELETE" }); }, "Глава удалена");
        } })
      )
    );
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      const fd = new FormData(form);
      mutate(function () { return AR.api("/api/admin/chapters/" + chapter.id, { method: "PATCH", body: { title: fd.get("title"), description: fd.get("description") || "", is_published: form.querySelector("[name=is_published]").checked } }); }, "Глава сохранена");
    });
    return form;
  }

  function renderParagraph(paragraph) {
    const wrap = AR.el("section", { class: "panel admin-paragraph" });
    const titleInput = AR.el("input", { value: paragraph.title, "aria-label": "Название параграфа" });
    wrap.appendChild(AR.el("div", { class: "admin-row" },
      AR.el("h2", { text: "Параграф " + paragraph.position }),
      titleInput,
      AR.el("button", { class: "btn btn-secondary btn-small", type: "button", text: "Переименовать", onClick: function () { mutate(function () { return AR.api("/api/admin/paragraphs/" + paragraph.id, { method: "PATCH", body: { title: titleInput.value } }); }, "Параграф сохранён"); } }),
      AR.el("button", { class: "btn btn-danger btn-small", type: "button", text: "Удалить", onClick: function () { if (window.confirm("Удалить параграф и все его абзацы?")) mutate(function () { return AR.api("/api/admin/paragraphs/" + paragraph.id, { method: "DELETE" }); }, "Параграф удалён"); } })
    ));
    paragraph.blocks.forEach(function (block) { wrap.appendChild(renderBlock(block)); });
    const bform = AR.el("form", { class: "form-stack admin-subform" },
      AR.el("h3", { text: "Добавить абзац" }),
      AR.el("div", { class: "field-row" },
        field("Название", AR.el("input", { name: "title", required: true, minlength: "2" })),
        field("Сложность (выше предыдущей)", AR.el("input", { name: "difficulty", type: "number", min: "1", max: "50", placeholder: "авто" }))
      ),
      field("Текст абзаца", AR.el("textarea", { name: "text", rows: "3", required: true, minlength: "10" })),
      AR.el("button", { class: "btn btn-primary btn-small", type: "submit", text: "Добавить абзац" })
    );
    bform.addEventListener("submit", function (event) {
      event.preventDefault();
      const fd = new FormData(bform);
      const body = { title: fd.get("title"), text: fd.get("text") };
      if (fd.get("difficulty")) body.difficulty = Number(fd.get("difficulty"));
      mutate(function () { return AR.api("/api/admin/paragraphs/" + paragraph.id + "/blocks", { method: "POST", body: body }); }, "Абзац добавлен");
    });
    wrap.appendChild(bform);
    return wrap;
  }

  function renderBlock(block) {
    const card = AR.el("article", { class: "admin-block" });
    card.appendChild(AR.el("div", { class: "admin-row" },
      AR.el("div", {}, AR.el("strong", { text: "Абзац " + block.position + " · " + block.title }), " ", AR.badge("сложность " + block.difficulty, "info")),
      AR.el("button", { class: "btn btn-danger btn-small", type: "button", text: "Удалить абзац", onClick: function () { if (window.confirm("Удалить абзац и его вопросы?")) mutate(function () { return AR.api("/api/admin/blocks/" + block.id, { method: "DELETE" }); }, "Абзац удалён"); } })
    ));
    card.appendChild(AR.el("p", { class: "muted small admin-block-text", text: block.text }));
    const list = AR.el("ul", { class: "admin-question-list" });
    block.questions.forEach(function (question) {
      const checkbox = AR.el("input", { type: "checkbox", checked: question.is_final_base, "aria-label": "Базовый вопрос выходного теста" });
      checkbox.addEventListener("change", function () {
        mutate(function () { return AR.api("/api/admin/questions/" + question.id, { method: "PATCH", body: { is_final_base: checkbox.checked } }); }, "Признак базового вопроса обновлён");
      });
      list.appendChild(AR.el("li", {},
        AR.el("span", { class: "question-number", text: question.position }),
        AR.el("span", { class: "admin-question-text", text: question.text }),
        AR.el("span", { class: "admin-question-meta" },
          AR.el("code", { text: question.semantic_group }),
          AR.badge(question.has_key ? "ключ задан" : "нет ключа", question.has_key ? "success" : "warning"),
          AR.el("label", { class: "check-field check-field-inline" }, checkbox, AR.el("span", { text: "базовый" })),
          AR.el("button", { class: "btn btn-ghost btn-tiny", type: "button", text: "Удалить", onClick: function () { if (window.confirm("Удалить вопрос?")) mutate(function () { return AR.api("/api/admin/questions/" + question.id, { method: "DELETE" }); }, "Вопрос удалён"); } })
        )
      ));
    });
    card.appendChild(list);
    const qform = AR.el("form", { class: "form-stack admin-subform" },
      AR.el("h4", { text: "Добавить вопрос и ключ" }),
      field("Текст вопроса", AR.el("textarea", { name: "text", rows: "2", required: true, minlength: "3" })),
      AR.el("div", { class: "field-row" },
        field("Ключ ответа (открыто не хранится)", AR.el("input", { name: "answer_key", required: true, autocomplete: "off", placeholder: "Краткий эталонный ответ" })),
        field("Смысловая группа", AR.el("input", { name: "semantic_group", required: true, pattern: "[0-9A-Za-zА-Яа-яЁё_\\-]{2,80}", placeholder: "например, linear-search" }))
      ),
      AR.el("label", { class: "check-field" }, AR.el("input", { type: "checkbox", name: "is_final_base" }), AR.el("span", { text: "Базовый вопрос для выходного теста (всего в главе должно быть 12)" })),
      AR.el("button", { class: "btn btn-primary btn-small", type: "submit", text: "Добавить вопрос" })
    );
    qform.addEventListener("submit", function (event) {
      event.preventDefault();
      const fd = new FormData(qform);
      mutate(function () {
        return AR.api("/api/admin/blocks/" + block.id + "/questions", { method: "POST", body: { text: fd.get("text"), answer_key: fd.get("answer_key"), semantic_group: fd.get("semantic_group"), is_final_base: qform.querySelector("[name=is_final_base]").checked } });
      }, "Вопрос добавлен, ключ захеширован");
    });
    card.appendChild(qform);
    return card;
  }

  refresh().catch(function (error) {
    AR.clear(app);
    const box = AR.el("div", { class: "alert alert-error" });
    AR.showError(box, error);
    app.appendChild(box);
  });
})();
