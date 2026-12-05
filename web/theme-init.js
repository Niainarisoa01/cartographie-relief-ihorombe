(function () {
  try {
    var saved = localStorage.getItem("ihorombe_theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (e) {
    // Stockage local indisponible : on conserve le thème système
  }
})();
