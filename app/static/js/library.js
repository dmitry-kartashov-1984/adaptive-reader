(function () {
  "use strict";
  const root = document.getElementById("library-root");
  const pagination = document.getElementById("library-pagination");
  const pageSize = 9;
  let currentPage = 1;

  function renderCard(chapter) {
    return AR.el("article", { class: "chapter-card" },
      AR.el("div", { class: "chapter-card-top" },
        AR.el("span", { class: "chapter-index", text: "Глава " + String(chapter.id).padStart(2, "0") }),
        chapter.is_published ? null : AR.badge("черновик", "warning")
      ),
      AR.el("h2", { class: "chapter-card-title" },
        AR.el("a", { href: "/chapters/" + chapter.id, text: chapter.title })
      ),
      AR.el("p", { class: "chapter-card-description", text: chapter.description || "Описание главы пока не заполнено." }),
      AR.el("div", { class: "meta-row" },
        AR.el("span", { text: chapter.paragraph_count + " параграфа" }),
        AR.el("span", { text: chapter.block_count + " абзацев" }),
        AR.el("span", { text: chapter.question_count + " вопросов" })
      ),
      AR.el("a", { class: "btn btn-primary btn-small", href: "/chapters/" + chapter.id, text: "Открыть главу" })
    );
  }

  async function load(page) {
    currentPage = page || 1;
    try {
      const data = await AR.api("/api/chapters?page=" + currentPage + "&size=" + pageSize);
      AR.clear(root);
      if (!data.items.length) {
        root.appendChild(AR.el("div", { class: "state-card" },
          AR.el("h2", { text: "Глав пока нет" }),
          AR.el("p", { class: "lead", text: "Администратор ещё не опубликовал ни одной главы. Запустите seed-команду или добавьте главу в разделе «Контент»." })
        ));
        AR.clear(pagination);
        return;
      }
      const grid = AR.el("div", { class: "chapter-grid" });
      data.items.forEach(function (chapter) { grid.appendChild(renderCard(chapter)); });
      root.appendChild(grid);
      AR.clear(pagination);
      if (data.pages > 1) {
        const prev = AR.el("button", { class: "btn btn-ghost btn-small", type: "button", disabled: data.page <= 1, text: "← Назад", onClick: function () { load(data.page - 1); } });
        const next = AR.el("button", { class: "btn btn-ghost btn-small", type: "button", disabled: data.page >= data.pages, text: "Вперёд →", onClick: function () { load(data.page + 1); } });
        pagination.appendChild(prev);
        pagination.appendChild(AR.el("span", { class: "muted", text: "Страница " + data.page + " из " + data.pages }));
        pagination.appendChild(next);
      }
    } catch (error) {
      AR.clear(root);
      const box = AR.el("div", { class: "alert alert-error" });
      AR.showError(box, error);
      root.appendChild(box);
    }
  }

  load(1);
})();
