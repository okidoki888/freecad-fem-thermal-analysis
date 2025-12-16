#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
render_vtu_pyvista.py
Render VTU file to PNG image via PyVista (headless).

CLI usage:
    python render_vtu_pyvista.py --input <file.vtu> --output <file.png> --h 10 --tmin 300 --tmax 310
"""

import argparse
import sys

try:
    import pyvista as pv
except ImportError:
    print("Error: pyvista not installed. Install with: pip install pyvista")
    sys.exit(1)


def render_vtu_to_png(vtu_path: str, png_path: str, h_value: float, tmin: float, tmax: float):
    """
    Render VTU file to PNG with temperature visualization.
    
    Args:
        vtu_path: Path to input .vtu file
        png_path: Path to output .png file
        h_value: Convection coefficient value (for text overlay)
        tmin: Minimum temperature (for text overlay)
        tmax: Maximum temperature (for text overlay)
    """
    # Load mesh
    mesh = pv.read(vtu_path)
    
    # If mesh is tetra, extract surface for better visualization
    if mesh.n_cells > 0:
        # Check if it's a volume mesh (tetra/hex)
        cell_type = mesh.celltypes[0] if len(mesh.celltypes) > 0 else None
        if cell_type is not None:
            # PyVista cell type constants: 10=tetra, 12=hex
            if cell_type in [10, 12] or "tetra" in str(cell_type).lower() or "hex" in str(cell_type).lower():
                mesh = mesh.extract_surface()
    
    # Create plotter (headless, off-screen)
    plotter = pv.Plotter(off_screen=True, window_size=(1920, 1080))
    
    # Add mesh with temperature scalar
    plotter.add_mesh(
        mesh,
        scalars="Temperature",
        show_edges=False,
        scalar_bar_args={
            "title": "Temperature, K",
            "title_font_size": 20,
            "label_font_size": 16,
            "n_labels": 8,
            "shadow": True,
        }
    )
    
    # Set isometric view and zoom
    plotter.view_isometric()
    plotter.camera.zoom(1.2)
    
    # Add text overlay in top-left corner
    text_lines = [
        f"h={h_value:.1f} W/m²K",
        f"Tmin={tmin:.2f} K",
        f"Tmax={tmax:.2f} K",
    ]
    text = "\n".join(text_lines)
    
    plotter.add_text(
        text,
        position="upper_left",
        font_size=18,
        color="black",
        shadow=True,
    )
    
    # Render and save
    plotter.show(screenshot=png_path)
    plotter.close()


def main():
    parser = argparse.ArgumentParser(description="Render VTU to PNG with temperature visualization")
    parser.add_argument("--input", required=True, help="Input VTU file path")
    parser.add_argument("--output", required=True, help="Output PNG file path")
    parser.add_argument("--h", type=float, required=True, help="Convection coefficient value")
    parser.add_argument("--tmin", type=float, required=True, help="Minimum temperature (K)")
    parser.add_argument("--tmax", type=float, required=True, help="Maximum temperature (K)")
    
    args = parser.parse_args()
    
    try:
        render_vtu_to_png(args.input, args.output, args.h, args.tmin, args.tmax)
        print(f"OK: Rendered {args.input} -> {args.output}")
    except Exception as e:
        print(f"Error rendering VTU: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

