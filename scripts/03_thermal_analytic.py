# -*- coding: utf-8 -*-
"""
Аналитический тепловой анализ кожуха сетевого адаптера (NIC).

Модель:
P = h * A * (T_case - T_amb)

Результаты сохраняются в CSV для дальнейшего анализа и отчёта.
"""

import os
import csv

# === Пути ===
PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
OUT_DIR = os.path.join(PROJECT_ROOT, "results", "tables")
os.makedirs(OUT_DIR, exist_ok=True)

# === Геометрия кожуха (мм -> м) ===
L = 170.0 / 1000
W = 69.0 / 1000
H = 15.0 / 1000

# Площадь внешней поверхности кожуха (приближение)
A = 2 * (L*W + L*H + W*H)

# === Тепловые параметры ===
T_amb = 25.0  # °C
h_values = [5.0, 8.0, 10.0]  # Вт/(м^2·К)
P_values = [10, 15, 20, 25, 30, 35, 40]  # Вт

# === Выходной файл ===
out_csv = os.path.join(OUT_DIR, "thermal_analytic.csv")

with open(out_csv, "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f, delimiter=";")
    writer.writerow([
        "P_W",
        "h_W_m2K",
        "Area_m2",
        "DeltaT_K",
        "T_case_C"
    ])

    for P in P_values:
        for h in h_values:
            deltaT = P / (h * A)
            T_case = T_amb + deltaT
            writer.writerow([
                P,
                h,
                round(A, 6),
                round(deltaT, 3),
                round(T_case, 2)
            ])

print("=== ANALYTIC THERMAL CALC DONE ===")
print("Area A =", round(A, 6), "m^2")
print("Results saved to:", out_csv)
