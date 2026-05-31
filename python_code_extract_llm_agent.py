import os
from pathlib import Path

def consolidar_cs_carpetas(directorio_raiz, carpetas_objetivo, archivo_salida="proyecto_cs.txt"):
    """
    Busca archivos .cs SOLO en las carpetas especificadas (incluyendo subcarpetas).
    """
    directorio_raiz = Path(directorio_raiz).resolve()
    archivos_cs = []
    
    # Buscar solo en las carpetas objetivo
    for carpeta in carpetas_objetivo:
        ruta_carpeta = directorio_raiz / carpeta
        
        if ruta_carpeta.exists() and ruta_carpeta.is_dir():
            # rglob busca recursivamente dentro de esa carpeta
            archivos_en_carpeta = list(ruta_carpeta.rglob("*.cs"))
            archivos_cs.extend(archivos_en_carpeta)
            print(f"  📁 {carpeta}: {len(archivos_en_carpeta)} archivos")
        else:
            print(f"  ⚠️  {carpeta}: no encontrada")
    
    if not archivos_cs:
        print("\n❌ No se encontraron archivos .cs en las carpetas especificadas")
        return
    
    # Ordenar por ruta para que queden organizados
    archivos_cs.sort()
    
    with open(archivo_salida, "w", encoding="utf-8") as salida:
        for i, archivo in enumerate(archivos_cs):
            # Ruta relativa al directorio raíz del proyecto
            ruta_relativa = archivo.relative_to(directorio_raiz)
            
            # Separador entre archivos
            if i > 0:
                salida.write("\n\n#############################\n\n")
            
            # Metadatos del archivo
            salida.write(f"// ARCHIVO: {ruta_relativa}\n")
            salida.write(f"// RUTA COMPLETA: {archivo}\n")
            salida.write("-" * 50 + "\n\n")
            
            # Contenido
            try:
                contenido = archivo.read_text(encoding="utf-8")
                salida.write(contenido)
            except Exception as e:
                salida.write(f"// ERROR AL LEER: {e}\n")
    
    print(f"\n✅ Listo! {len(archivos_cs)} archivos .cs consolidados en: {Path(archivo_salida).resolve()}")

# === USO ===
if __name__ == "__main__":
    # Carpetas que quieres escanear (puedes añadir/quitar)
    carpetas = ["utils", "modulos", "database"]
    
    # "." = directorio donde ejecutas el script (raíz del proyecto)
    consolidar_cs_carpetas(".", carpetas, "mi_proyecto_cs.txt")