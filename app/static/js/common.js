(function () {
  "use strict";

  async function api(url, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    opts.headers = Object.assign({}, opts.headers || {});
    if (opts.body && typeof opts.body !== "string" && !(opts.body instanceof FormData)) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const response = await fetch(url, opts);
    if (response.status === 204) return null;
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      let detail = "Ошибка запроса (" + response.status + ")";
      if (data && data.detail) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
      const err = new Error(detail);
      err.status = response.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function appendChild(parent, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (item) { appendChild(parent, item); });
      return;
    }
    if (child instanceof Node) {
      parent.appendChild(child);
    } else {
      parent.appendChild(document.createTextNode(String(child)));
    }
  }

  function el(tag, attrs) {
    const node = document.createElement(tag);
    const settings = attrs || {};
    Object.keys(settings).forEach(function (key) {
      const value = settings[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (value === true) node.setAttribute(key, "");
      else node.setAttribute(key, value);
    });
    for (let index = 2; index < arguments.length; index += 1) {
      appendChild(node, arguments[index]);
    }
    return node;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function fmtDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleString("ru-RU", {
      day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"
    });
  }

  function pct(value) {
    if (value === null || value === undefined) return "—";
    return Math.round(Number(value) * 100) + "%";
  }

  function statusLabel(status) {
    return {
      not_started: "не начат",
      passed: "пройден",
      gave_up: "пропущен (сдался)",
      in_progress: "в процессе"
    }[status] || status;
  }

  function badge(text, tone) {
    return el("span", { class: "badge badge-" + (tone || "neutral"), text: text });
  }

  function showError(container, error) {
    clear(container);
    container.hidden = false;
    container.appendChild(el("strong", { text: "Не удалось выполнить действие. " }));
    container.appendChild(document.createTextNode(error && error.message ? error.message : String(error)));
  }

  window.AR = {
    api: api, el: el, clear: clear, fmtDate: fmtDate, pct: pct,
    statusLabel: statusLabel, badge: badge, showError: showError
  };

  document.addEventListener("DOMContentLoaded", function () {
    const logout = document.getElementById("logout-btn");
    if (logout) {
      logout.addEventListener("click", async function () {
        try { await api("/api/auth/logout", { method: "POST" }); } catch (error) { /* ignore */ }
        window.location.href = "/login";
      });
    }
  });
})();
