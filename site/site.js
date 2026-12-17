(function () {
  var root = document.documentElement;
  var button = document.getElementById("theme-toggle");

  function paintLabel() {
    if (!button) return;
    var dark = root.dataset.theme === "dark";
    button.textContent = dark ? "Light" : "Dark";
    button.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  }

  paintLabel();

  if (button) {
    button.addEventListener("click", function () {
      var next = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("boofhead-theme", next); } catch (error) {}
      paintLabel();
    });
  }

  function copyText(text, done) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fallback);
    } else {
      fallback();
    }
    function fallback() {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try { document.execCommand("copy"); done(); } catch (error) {}
      document.body.removeChild(area);
    }
  }

  document.querySelectorAll("[data-copy]").forEach(function (copyButton) {
    copyButton.addEventListener("click", function () {
      var card = copyButton.closest(".code-card");
      var code = card ? card.querySelector("pre code") : null;
      if (!code) return;
      copyText(code.textContent, function () {
        var old = copyButton.textContent;
        copyButton.textContent = "Copied";
        window.setTimeout(function () { copyButton.textContent = old; }, 1600);
      });
    });
  });
})();
