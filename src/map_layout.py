"""Mise en page A3 et palette hypsométrique de la planche Ihorombe."""

# Format A3 Paysage en points typographiques (1 pt = 1/72 pouce)
PAGE_W_PT = 1190.55  # 420 mm
PAGE_H_PT = 841.89   # 297 mm
PNG_DPI = 300.0

# Marges et zones de mise en page
MARGIN_PT = 28.0
PANEL_W_PT = 278.0
GAP_PT = 20.0
MAP_X0 = MARGIN_PT + 26.0  # Espace pour labels de latitude à gauche
MAP_Y0 = MARGIN_PT + 18.0  # Espace pour labels de longitude en haut
MAP_W = PAGE_W_PT - MAP_X0 - PANEL_W_PT - GAP_PT - MARGIN_PT
MAP_H = PAGE_H_PT - MAP_Y0 - MARGIN_PT - 18.0
PANEL_X0 = MAP_X0 + MAP_W + GAP_PT
PANEL_Y0 = MARGIN_PT

# Palette hypsométrique (altitude en mètres -> RGB 0..1)
HYPSO_STOPS = [
    (150.0, (0.34, 0.54, 0.35)),   # Vallées basses
    (400.0, (0.50, 0.67, 0.42)),   # Plaines & piémonts
    (650.0, (0.76, 0.78, 0.50)),   # Savane de transition
    (900.0, (0.90, 0.78, 0.52)),   # Plateau de l'Horombe / Isalo
    (1200.0, (0.82, 0.58, 0.36)),  # Escarpements
    (1550.0, (0.66, 0.39, 0.28)),  # Moyenne montagne
    (1950.0, (0.58, 0.44, 0.42)),  # Crêtes élevées
    (2400.0, (0.91, 0.89, 0.87)),  # Hauts sommets
]
