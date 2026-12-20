"""Explorador de archivos del disco (solo lectura): carpetas, fotos con miniaturas, PDFs y Excel.
 
Uso:  python3 app.py   y abrir  http://IP_DE_LA_PI:5001  desde cualquier aparato de la casa.
Requiere:  pip install flask pillow --break-system-packages
"""
import hashlib
import os
import threading
from datetime import datetime
from pathlib import Path
 
from flask import Flask, abort, render_template_string, request, send_file
from PIL import Image, ImageOps
 
# ------------------------------------------------------------------ configuracion
RAIZ = Path(os.environ.get("EXPLORADOR_RAIZ", "/mnt/disk")).resolve()  # solo se puede ver lo que este aqui dentro
CARPETA_MINIATURAS = Path.home() / ".cache" / "explorador_miniaturas"
TAMANO_MINIATURA = 320          # lado mas largo de la miniatura, en pixeles
FOTOS_POR_PAGINA = 120
PUERTO = 5001
EXTENSIONES_FOTO = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
EXTENSIONES_VIDEO = {".mp4", ".m4v", ".webm", ".mov"}
NOMBRES_OCULTOS = {"lost+found", "$RECYCLE.BIN", "System Volume Information"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
ICONOS = {".pdf": "📕", ".xlsx": "📗", ".xls": "📗", ".csv": "📗", ".docx": "📘", ".doc": "📘",
          ".txt": "📄", ".zip": "🗜️", ".mp3": "🎵", ".mp4": "🎬", ".mov": "🎬"}
 
app = Flask(__name__)
CANDADO_MINIATURAS = threading.Lock()  # una miniatura a la vez: la Pi se ahoga si decodifica muchas fotos grandes juntas
 
 
# ================================================================== utilidades
def ruta_segura(ruta_relativa: str) -> Path:
    """Convierte una ruta de la URL en una ruta real DENTRO de RAIZ; si se sale (../) da error 404."""
    destino = (RAIZ / ruta_relativa).resolve()
    if destino != RAIZ and RAIZ not in destino.parents:
        abort(404)
    if any(esta_oculto(Path(parte)) for parte in destino.relative_to(RAIZ).parts):
        abort(404)  # tampoco se abren por URL directa los archivos ocultos
    return destino
 
 
def ruta_relativa(ruta: Path) -> str:
    """Ruta de un archivo relativa a RAIZ, con / (la que se usa en las URLs)."""
    return ruta.relative_to(RAIZ).as_posix()
 
 
def esta_oculto(ruta: Path) -> bool:
    """True para archivos que empiezan con punto y carpetas del sistema del disco."""
    return ruta.name.startswith(".") or ruta.name in NOMBRES_OCULTOS
 
 
def es_foto(ruta: Path) -> bool:
    """True si el archivo es una imagen que sabemos mostrar."""
    return ruta.suffix.lower() in EXTENSIONES_FOTO
 
 
def tamano_legible(bytes_: int) -> str:
    """12345678 -> '11.8 MB'."""
    tamano = float(bytes_)
    for unidad in ("B", "KB", "MB", "GB"):
        if tamano < 1024 or unidad == "GB":
            return f"{tamano:.0f} {unidad}" if unidad == "B" else f"{tamano:.1f} {unidad}"
        tamano /= 1024
 
 
def datos_de(ruta: Path) -> dict:
    """Los datos que muestra la pagina de un archivo o carpeta."""
    info = ruta.stat()
    return {"nombre": ruta.name, "ruta": ruta_relativa(ruta), "es_carpeta": ruta.is_dir(),
            "es_foto": es_foto(ruta), "icono": ICONOS.get(ruta.suffix.lower(), "📄"),
            "tamano": tamano_legible(info.st_size), "modificado": datetime.fromtimestamp(info.st_mtime)}
 
 
def crear_miniatura(foto: Path) -> Path:
    """Devuelve la miniatura de una foto; la crea la primera vez y la guarda para las siguientes."""
    clave = hashlib.sha1(f"{foto}|{foto.stat().st_mtime_ns}".encode()).hexdigest()
    miniatura = CARPETA_MINIATURAS / f"{clave}.jpg"
    with CANDADO_MINIATURAS:
        if not miniatura.exists():
            CARPETA_MINIATURAS.mkdir(parents=True, exist_ok=True)
            with Image.open(foto) as imagen:
                imagen.draft("RGB", (TAMANO_MINIATURA * 2, TAMANO_MINIATURA * 2))  # JPEG: decodifica pequeño (mucho mas rapido)
                imagen = ImageOps.exif_transpose(imagen).convert("RGB")  # respeta la rotacion del celular
                imagen.thumbnail((TAMANO_MINIATURA, TAMANO_MINIATURA))
                imagen.save(miniatura, "JPEG", quality=80)
    return miniatura
 
 
def todas_las_fotos() -> list:
    """Todas las fotos del disco (en cualquier carpeta), de la mas nueva a la mas vieja."""
    fotos = []
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = [s for s in subcarpetas if not esta_oculto(Path(s))]
        fotos += [datos_de(Path(carpeta) / a) for a in archivos
                  if not a.startswith(".") and es_foto(Path(a))]
    return sorted(fotos, key=lambda f: f["modificado"], reverse=True)
 
 
# ================================================================== pagina
PLANTILLA = """
<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{{ titulo }}</title>
<style>
 body{font-family:system-ui,sans-serif;margin:0;background:#fafafa;color:#222}
 header{display:flex;gap:20px;padding:12px 20px;background:#fff;border-bottom:1px solid #ddd;position:sticky;top:0;z-index:5}
 header a{text-decoration:none;color:#1a73e8;font-weight:600}
 main{padding:16px 20px;max-width:1300px;margin:auto}
 .ruta{margin-bottom:14px;color:#666} .ruta a{color:#1a73e8;text-decoration:none}
 h2{font-size:15px;color:#555;margin:22px 0 8px;font-weight:600}
 .carpetas{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:8px}
 .carpeta{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px 12px;text-decoration:none;color:#222;
          overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .carpeta:hover{background:#eef3fd}
 .fotos{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px}
 .foto img{width:100%;aspect-ratio:1;object-fit:cover;display:block;background:#e5e5e5;border-radius:4px}
 table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #ddd;border-radius:8px}
 td{padding:8px 12px;border-bottom:1px solid #eee} td.num{color:#777;white-space:nowrap;text-align:right}
 td a{color:#222;text-decoration:none} td a:hover{color:#1a73e8}
 .paginas{margin:20px 0;display:flex;gap:16px}
 #visor{display:none;position:fixed;inset:0;background:rgba(0,0,0,.92);z-index:20;align-items:center;justify-content:center}
 #visor.abierto{display:flex} #visor img{max-width:96vw;max-height:92vh}
 #visor button{position:absolute;background:none;border:0;color:#fff;font-size:42px;cursor:pointer;padding:16px}
 #cerrar{top:0;right:0} #anterior{left:0} #siguiente{right:0}
 #descargar{position:absolute;bottom:14px;color:#fff;font-size:14px}
</style></head><body>
<header><a href="/">📁 Archivos</a><a href="/fotos">🖼️ Fotos</a></header>
<main>
{% macro foto(f) %}<a class="foto" href="/archivo/{{ f.ruta|urlencode }}" title="{{ f.nombre }}"><img loading="lazy" src="/miniatura/{{ f.ruta|urlencode }}" alt=""></a>{% endmacro %}
 
{% if modo == "carpeta" %}
  <div class="ruta"><a href="/">Disco</a>{% for nombre, enlace in migas %} / <a href="/c/{{ enlace|urlencode }}">{{ nombre }}</a>{% endfor %}</div>
  {% if carpetas %}<div class="carpetas">{% for c in carpetas %}<a class="carpeta" href="/c/{{ c.ruta|urlencode }}">📁 {{ c.nombre }}</a>{% endfor %}</div>{% endif %}
  {% if fotos %}<h2>Fotos ({{ fotos|length }})</h2><div class="fotos">{% for f in fotos %}{{ foto(f) }}{% endfor %}</div>{% endif %}
  {% if otros %}<h2>Archivos ({{ otros|length }})</h2><table>{% for a in otros %}
    <tr><td>{{ a.icono }} <a href="/archivo/{{ a.ruta|urlencode }}">{{ a.nombre }}</a></td>
        <td class="num">{{ a.tamano }}</td><td class="num">{{ a.modificado.strftime("%d/%m/%Y") }}</td></tr>{% endfor %}</table>{% endif %}
  {% if not (carpetas or fotos or otros) %}<p>Carpeta vacía.</p>{% endif %}
{% else %}
  <h2>{{ total }} fotos</h2>
  {% for mes, grupo in grupos %}<h2>{{ mes }}</h2><div class="fotos">{% for f in grupo %}{{ foto(f) }}{% endfor %}</div>{% endfor %}
  <div class="paginas">{% if pagina > 1 %}<a href="/fotos?pagina={{ pagina - 1 }}">← Más nuevas</a>{% endif %}
    {% if hay_mas %}<a href="/fotos?pagina={{ pagina + 1 }}">Más viejas →</a>{% endif %}</div>
{% endif %}
</main>
<div id="visor"><button id="cerrar">✕</button><button id="anterior">‹</button><img alt=""><button id="siguiente">›</button>
  <a id="descargar" href="#" download>Descargar original</a></div>
<script>
 const fotos=[...document.querySelectorAll('a.foto')], visor=document.getElementById('visor'), imagen=visor.querySelector('img');
 let actual=-1;
 function mostrar(i){ if(i<0||i>=fotos.length) return; actual=i; imagen.src=fotos[i].href;
   document.getElementById('descargar').href=fotos[i].href+'?descargar=1'; visor.classList.add('abierto'); }
 function cerrar(){ visor.classList.remove('abierto'); imagen.src=''; actual=-1; }
 fotos.forEach((a,i)=>a.addEventListener('click',e=>{e.preventDefault();mostrar(i);}));
 document.getElementById('cerrar').onclick=cerrar;
 document.getElementById('anterior').onclick=()=>mostrar(actual-1);
 document.getElementById('siguiente').onclick=()=>mostrar(actual+1);
 document.addEventListener('keydown',e=>{ if(actual<0) return;
   if(e.key==='Escape') cerrar(); if(e.key==='ArrowRight') mostrar(actual+1); if(e.key==='ArrowLeft') mostrar(actual-1); });
</script></body></html>
"""
 
 
@app.route("/", defaults={"ruta": ""})
@app.route("/c/<path:ruta>")
def ver_carpeta(ruta):
    """Muestra una carpeta: subcarpetas, fotos en cuadricula y el resto de archivos en lista."""
    carpeta = ruta_segura(ruta)
    if not carpeta.is_dir():
        abort(404)
    hijos = sorted((h for h in carpeta.iterdir() if not esta_oculto(h)), key=lambda h: h.name.lower())
    elementos = [datos_de(h) for h in hijos]
    partes = [p for p in ruta.split("/") if p]
    migas = [(p, "/".join(partes[: i + 1])) for i, p in enumerate(partes)]
    return render_template_string(
        PLANTILLA, modo="carpeta", titulo=carpeta.name or "Disco", migas=migas,
        carpetas=[e for e in elementos if e["es_carpeta"]],
        fotos=[e for e in elementos if e["es_foto"]],
        otros=[e for e in elementos if not e["es_carpeta"] and not e["es_foto"]])
 
 
@app.route("/fotos")
def ver_fotos():
    """Todas las fotos del disco juntas, de la mas nueva a la mas vieja, agrupadas por mes."""
    pagina = max(1, request.args.get("pagina", 1, type=int))
    fotos = todas_las_fotos()
    inicio = (pagina - 1) * FOTOS_POR_PAGINA
    pagina_fotos = fotos[inicio: inicio + FOTOS_POR_PAGINA]
    grupos = {}
    for f in pagina_fotos:
        mes = f"{MESES[f['modificado'].month - 1].capitalize()} {f['modificado'].year}"
        grupos.setdefault(mes, []).append(f)
    return render_template_string(
        PLANTILLA, modo="fotos", titulo="Fotos", total=len(fotos), grupos=list(grupos.items()),
        pagina=pagina, hay_mas=inicio + FOTOS_POR_PAGINA < len(fotos))
 
 
@app.route("/archivo/<path:ruta>")
def descargar_archivo(ruta):
    """Abre el archivo en el navegador (PDF, fotos, videos) o lo descarga (Excel, etc.)."""
    archivo = ruta_segura(ruta)
    if not archivo.is_file():
        abort(404)
    return send_file(archivo, as_attachment=bool(request.args.get("descargar")), conditional=True)
 
 
@app.route("/miniatura/<path:ruta>")
def ver_miniatura(ruta):
    """Miniatura de una foto (se crea la primera vez que se pide)."""
    foto = ruta_segura(ruta)
    if not foto.is_file() or not es_foto(foto):
        abort(404)
    try:
        return send_file(crear_miniatura(foto), max_age=86400)
    except OSError:  # imagen danada o formato raro
        abort(404)
 
 
if __name__ == "__main__":
    print(f"Explorador en http://0.0.0.0:{PUERTO}  (raiz: {RAIZ})", flush=True)
    app.run(host="0.0.0.0", port=PUERTO, threaded=True)
 