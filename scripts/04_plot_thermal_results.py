# -*- coding: utf-8 -*-
"""
Построение графиков по результатам аналитического теплового расчёта.
"""

import os
import csv
import matplotlib.pyplot as plt

PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
CSV_PATH = os.path.join(PROJECT_ROOT, "results", "tables", "thermal_analytic.csv")
OUT_DIR = os.path.join(PROJECT_ROOT, "results", "figures")
os.makedirs(OUT_DIR, exist_ok=True)

# Чтение данных
data = {}  # h -> list of (P, Tcase)

with open(CSV_PATH, "r", encoding="utf-8") as f:
    reader = csv.DictReader(f, delimiter=";")
    for row in reader:
        h = float(row["h_W_m2K"])
        P = float(row["P_W"])
        T = float(row["T_case_C"])
        data.setdefault(h, []).append((P, T))

# Построение графика
plt.figure()
for h, values in sorted(data.items()):
    values.sort(key=lambda x: x[0])
    P_vals = [v[0] for v in values]
    T_vals = [v[1] for v in values]
    plt.plot(P_vals, T_vals, marker="o", label=f"h = {h} W/(m²·K)")

plt.xlabel("Мощность тепловыделения P, Вт")
plt.ylabel("Температура корпуса T_case, °C")
plt.title("Зависимость температуры корпуса NIC от мощности")
plt.grid(True)
plt.legend()

out_path = os.path.join(OUT_DIR, "Tcase_vs_P.png")
plt.savefig(out_path, dpi=200, bbox_inches="tight")
plt.close()

print("График сохранён:", out_path)
