(function () {
  "use strict";
  const errorBox = document.getElementById("form-error");

  function targetAfterLogin(defaultPath) {
    const next = new URLSearchParams(window.location.search).get("next");
    if (next && next.startsWith("/") && !next.startsWith("//")) return next;
    return defaultPath;
  }

  function showError(message) {
    if (!errorBox) return;
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  const loginForm = document.getElementById("login-form");
  if (loginForm) {
    loginForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) errorBox.hidden = true;
      const login = document.getElementById("login").value.trim();
      const password = document.getElementById("password").value;
      if (!login || !password) { showError("Введите логин и пароль."); return; }
      const button = loginForm.querySelector("button[type=submit]");
      button.disabled = true;
      try {
        await AR.api("/api/auth/login", { method: "POST", body: { login: login, password: password } });
        window.location.href = targetAfterLogin("/library");
      } catch (error) {
        showError(error.message);
        button.disabled = false;
      }
    });
  }

  const registerForm = document.getElementById("register-form");
  if (registerForm) {
    const groupInput = document.getElementById("group_no");
    const listInput = document.getElementById("list_no");
    const preview = document.getElementById("login-preview");

    function updatePreview() {
      const group = groupInput.value.trim().replace(/\s+/g, "-");
      const list = String(listInput.value || "").trim();
      if (!preview) return;
      if (!group || !list) { preview.textContent = "—"; return; }
      const number = Number(list);
      preview.textContent = group + "-" + (Number.isInteger(number) && number >= 1 && number <= 100 ? String(number).padStart(2, "0") : "??");
    }
    groupInput.addEventListener("input", updatePreview);
    listInput.addEventListener("input", updatePreview);

    registerForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) errorBox.hidden = true;
      const groupNo = groupInput.value.trim();
      const listNo = Number(listInput.value);
      const password = document.getElementById("password").value;
      if (!groupNo) { showError("Укажите номер группы."); return; }
      if (!Number.isInteger(listNo) || listNo < 1 || listNo > 100) { showError("Номер в списке — целое число от 1 до 100."); return; }
      if (password.length < 6) { showError("Пароль должен содержать не менее 6 символов."); return; }
      const button = registerForm.querySelector("button[type=submit]");
      button.disabled = true;
      try {
        await AR.api("/api/auth/register", {
          method: "POST",
          body: { group_no: groupNo, list_no: listNo, password: password }
        });
        window.location.href = targetAfterLogin("/library");
      } catch (error) {
        showError(error.message);
        button.disabled = false;
      }
    });
  }
})();
