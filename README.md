# FreeCAD FEM Thermal Analysis Project

Проект для термоанализа методом конечных элементов (FEM) в FreeCAD.

## Описание

Проект содержит скрипты для:
- Построения 3D модели NIC shroud
- Термоанализа методом конечных элементов (CalculiX)
- Sweep по коэффициенту конвекции h
- Экспорта результатов в VTU формат
- Рендеринга визуализаций температуры в PNG

## Структура проекта

```
проектирование/
├── scripts/
│   ├── 01_build_nic_shroud.py          # Построение геометрии
│   ├── 03_thermal_analytic.py          # Аналитические расчеты
│   ├── 04_plot_thermal_results.py      # Построение графиков
│   ├── 05_fem_thermal_calculix_*.py    # FEM расчеты
│   ├── 06_fem_h_sweep_batch.py         # Batch sweep по h
│   ├── export_fem_to_vtu.py            # Экспорт в VTU
│   └── render_vtu_pyvista.py           # Рендеринг PNG
├── models/
│   └── generated/                       # Сгенерированные модели
├── results/
│   ├── tables/                          # Таблицы результатов (CSV)
│   ├── vtu/                             # VTU файлы (сетка + температура)
│   ├── figures/                         # PNG визуализации
│   └── exports/                         # Экспортированные данные
└── report/
    └── report.md                        # Отчет
```

## Требования

- FreeCAD 1.0.2+
- Python 3.11+ (для рендеринга)
- gmsh
- CalculiX (ccx)
- Python пакеты:
  - meshio
  - numpy
  - pyvista
  - vtk

## Установка зависимостей

```bash
# Создание виртуального окружения
python3.11 -m venv venv
source venv/bin/activate

# Установка зависимостей для рендеринга
pip install meshio numpy pyvista vtk

# Установка meshio в FreeCAD Python
/Applications/FreeCAD.app/Contents/Resources/bin/python -m pip install meshio numpy
```

## Использование

### Запуск batch sweep по h

```bash
"/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd" \
scripts/06_fem_h_sweep_batch.py
```

Результаты:
- VTU файлы в `results/vtu/`
- PNG изображения в `results/figures/`
- CSV таблица в `results/tables/h_sweep.csv`

## Результаты

После выполнения sweep создаются файлы для каждого значения h:
- `nic_shroud_h_5.vtu`, `nic_shroud_h_10.vtu`, `nic_shroud_h_20.vtu`
- `nic_shroud_h_5_temperature.png`, `nic_shroud_h_10_temperature.png`, `nic_shroud_h_20_temperature.png`

## Лицензия

MIT



