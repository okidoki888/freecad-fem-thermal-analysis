import FreeCAD as App
import Part
import os

# === Пути ===
PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
MODELS_DIR = os.path.join(PROJECT_ROOT, "models", "generated")

os.makedirs(MODELS_DIR, exist_ok=True)

# === Новый документ ===
doc = App.newDocument("Test_Project")

# === Простая геометрия ===
box = Part.makeBox(100, 80, 40)
obj = doc.addObject("Part::Feature", "TestBox")
obj.Shape = box

doc.recompute()

# === Сохранение ===
out_path = os.path.join(MODELS_DIR, "test_model.FCStd")
doc.saveAs(out_path)

print("OK: model created and saved to")
print(out_path)
