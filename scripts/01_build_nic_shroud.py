# -*- coding: utf-8 -*-
"""
01_build_nic_shroud.py
Генерация 3D-модели "корпуса/кожуха" сетевого адаптера (NIC shroud) в FreeCAD.
Модель строится скриптом и сохраняется в models/generated/.

Запуск:
- внутри FreeCAD Python Console:
  exec(open(".../01_build_nic_shroud.py", encoding="utf-8").read())

- либо batch:
  freecadcmd 01_build_nic_shroud.py
"""

import os
import FreeCAD as App
import Part

PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
OUT_DIR = os.path.join(PROJECT_ROOT, "models", "generated")
os.makedirs(OUT_DIR, exist_ok=True)

# ---- Параметры детали (мм) ----
# Габарит кожуха (условно приближенный к реальному NIC)
L = 170.0   # длина
W = 69.0    # ширина (PCIe)
H = 15.0    # высота кожуха
T = 1.0     # толщина стенки

# Перфорация сверху (упрощённая матрица отверстий)
hole_d = 4.0
hole_pitch_x = 8.0
hole_pitch_y = 8.0
holes_nx = 16
holes_ny = 4
holes_margin_x = 10.0
holes_margin_y = 10.0

doc = App.newDocument("NIC_Shroud")

# 1) Внешний параллелепипед
outer = Part.makeBox(L/1000, W/1000, H/1000)

# 2) Внутренний параллелепипед (полость), оставляем стенки толщиной T со всех сторон,
# включая верхнюю крышку: высота полости = H - 2*T
inner = Part.makeBox((L-2*T)/1000, (W-2*T)/1000, (H-2*T)/1000)
inner.translate(App.Vector(T/1000, T/1000, T/1000))


# 3) Кожух = outer - inner
shroud = outer.cut(inner)

# 4) Перфорация на верхней поверхности: вырезаем цилиндры насквозь верхней стенки (толщина T)
# Отверстия делаем “в крыше”, глубина чуть больше T для гарантированного вычитания.
cyl_h = (T + 0.2) / 1000
for ix in range(holes_nx):
    for iy in range(holes_ny):
        x = (holes_margin_x + ix * hole_pitch_x) / 1000
        y = (holes_margin_y + iy * hole_pitch_y) / 1000
        # Верхняя стенка: отверстия размещаем на верхней поверхности (z=H-T)
        z = (H - T - 0.1) / 1000
        cyl = Part.makeCylinder((hole_d/2)/1000, cyl_h)
        cyl.translate(App.Vector(x, y, z))
        shroud = shroud.cut(cyl)

obj = doc.addObject("Part::Feature", "NIC_Shroud")
obj.Shape = shroud
doc.recompute()

out_path = os.path.join(OUT_DIR, "nic_shroud.FCStd")
doc.saveAs(out_path)

print("OK: saved model to:", out_path)
print("Params (mm): L,W,H,T =", L, W, H, T)
