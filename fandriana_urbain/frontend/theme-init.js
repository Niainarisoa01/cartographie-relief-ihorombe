(function () {
  try {
    var saved = localStorage.getItem("fandriana_theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (e) {
    // Ignore storage error
  }
})();
