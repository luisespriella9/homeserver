"""Explorador de archivos del disco (solo lectura): carpetas, fotos con miniaturas, PDFs y Excel.
 
Uso:  python3 app.py   y abrir  http://IP_DE_LA_PI:5001  desde cualquier aparato de la casa.
Requiere:  pip install flask pillow --break-system-packages
"""
import hashlib
import hmac
import logging
import os
import secrets
import shutil
import sqlite3
import time
import subprocess
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
 
from flask import Flask, Response, abort, render_template_string, request, send_file
from PIL import Image, ImageOps
 
# ------------------------------------------------------------------ configuracion
RAIZ = Path(os.environ.get("EXPLORADOR_RAIZ", "/mnt/disk")).resolve()  # solo se puede ver lo que este aqui dentro
CARPETA_MINIATURAS = Path.home() / ".cache" / "explorador_miniaturas"
TAMANO_MINIATURA = 320          # lado mas largo de la miniatura, en pixeles
FOTOS_POR_PAGINA = 120
PUERTO = 5001
USUARIO = "luis"
MAX_BYTES_POR_ARCHIVO = 1024 ** 3   # 1 GB por archivo subido
ARCHIVO_INDICE = Path(__file__).with_name("indice_archivos.db")   # tamaño y huella de cada archivo (para detectar duplicados)
SEGUNDOS_ENTRE_REVISIONES = 60   # cada cuanto se vuelve a mirar el disco por archivos nuevos (ej. los que llegaron por Samba)
ARCHIVO_LOG = Path(__file__).with_name("explorador.log")  # errores y accesos fallidos (se rota solo a 1 MB x 3)
ARCHIVO_CLAVE = Path(__file__).with_name("clave.txt")  # la contraseña va aqui (una linea); no se sube a git
EXTENSIONES_FOTO = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
EXTENSIONES_VIDEO = {".mp4", ".m4v", ".webm", ".mov"}
try:  # fotos HEIC del iPhone: pip install pillow-heif   (sin esto se muestran como archivo para descargar)
    import pillow_heif
    pillow_heif.register_heif_opener()
    EXTENSIONES_FOTO |= {".heic", ".heif"}
    EXTENSIONES_NO_NAVEGADOR = {".heic", ".heif"}   # los navegadores no las abren: se muestran convertidas a JPG
except ImportError:
    EXTENSIONES_NO_NAVEGADOR = set()
HAY_FFMPEG = shutil.which("ffmpeg") is not None    # miniaturas de videos: sudo apt install ffmpeg
NOMBRES_OCULTOS = {"lost+found", "$RECYCLE.BIN", "System Volume Information"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
ICONOS = {".pdf": "📕", ".xlsx": "📗", ".xls": "📗", ".csv": "📗", ".docx": "📘", ".doc": "📘",
          ".txt": "📄", ".zip": "🗜️", ".mp3": "🎵", ".mp4": "🎬", ".mov": "🎬"}
 
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES_POR_ARCHIVO
 
def configurar_log():
    """Manda los errores de la app (con todo el detalle del fallo) y los avisos a explorador.log."""
    manejador = RotatingFileHandler(ARCHIVO_LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(manejador)
    app.logger.setLevel(logging.INFO)
 
 
configurar_log()
CANDADO_INDICE = threading.Lock()
ULTIMA_REVISION = {"momento": 0.0}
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
 
 
def es_video(ruta: Path) -> bool:
    """True si el archivo es un video."""
    return ruta.suffix.lower() in EXTENSIONES_VIDEO
 
 
def tamano_legible(bytes_: int) -> str:
    """12345678 -> '11.8 MB'."""
    tamano = float(bytes_)
    for unidad in ("B", "KB", "MB", "GB"):
        if tamano < 1024 or unidad == "GB":
            return f"{tamano:.0f} {unidad}" if unidad == "B" else f"{tamano:.1f} {unidad}"
        tamano /= 1024
 
 
def datos_de(ruta: Path):
    """Los datos que muestra la pagina de un archivo o carpeta; None (y un aviso en el log) si no se puede leer.
 
    Pasa con enlaces rotos, archivos que desaparecen o fechas invalidas (comun en discos USB).
    """
    try:
        info = ruta.stat()
        return {"nombre": ruta.name, "ruta": ruta_relativa(ruta), "es_carpeta": ruta.is_dir(),
                "es_foto": es_foto(ruta), "es_video": es_video(ruta),
                "ver_como": "vista" if ruta.suffix.lower() in EXTENSIONES_NO_NAVEGADOR else "archivo", "icono": ICONOS.get(ruta.suffix.lower(), "📄"),
                "tamano": tamano_legible(info.st_size), "modificado": datetime.fromtimestamp(info.st_mtime)}
    except (OSError, ValueError, OverflowError) as error:
        app.logger.warning("No se pudo leer %s: %r", ruta, error)
        return None
 
 
def nombre_libre(carpeta: Path, nombre: str) -> Path:
    """Ruta para guardar 'nombre' en la carpeta sin pisar nada: foto.jpg -> foto (1).jpg si ya existe."""
    destino = carpeta / nombre
    contador = 1
    while destino.exists():
        destino = carpeta / f"{Path(nombre).stem} ({contador}){Path(nombre).suffix}"
        contador += 1
    return destino
 
 
def crear_miniatura(foto: Path, lado: int = TAMANO_MINIATURA) -> Path:
    """Devuelve una copia JPG de la foto con ese lado maximo; la crea la primera vez y la guarda."""
    clave = hashlib.sha1(f"{foto}|{foto.stat().st_mtime_ns}|{lado}".encode()).hexdigest()
    miniatura = CARPETA_MINIATURAS / f"{clave}.jpg"
    with CANDADO_MINIATURAS:
        if not miniatura.exists():
            CARPETA_MINIATURAS.mkdir(parents=True, exist_ok=True)
            with Image.open(foto) as imagen:
                imagen.draft("RGB", (lado * 2, lado * 2))  # JPEG: decodifica pequeño (mucho mas rapido)
                imagen = ImageOps.exif_transpose(imagen).convert("RGB")  # respeta la rotacion del celular
                imagen.thumbnail((lado, lado))
                imagen.save(miniatura, "JPEG", quality=80)
    return miniatura
 
 
def crear_miniatura_video(video: Path) -> Path:
    """Miniatura de un video (un cuadro, con ffmpeg). Falla con OSError si no hay ffmpeg o no se pudo leer."""
    if not HAY_FFMPEG:
        raise OSError("ffmpeg no esta instalado")
    clave = hashlib.sha1(f"{video}|{video.stat().st_mtime_ns}|video".encode()).hexdigest()
    miniatura = CARPETA_MINIATURAS / f"{clave}.jpg"
    with CANDADO_MINIATURAS:
        if not miniatura.exists():
            CARPETA_MINIATURAS.mkdir(parents=True, exist_ok=True)
            for segundo in ("1", "0"):  # si el video dura menos de 1 s, se toma el primer cuadro
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", segundo, "-i", str(video),
                                "-threads", "1", "-an", "-frames:v", "1", "-vf", f"scale={TAMANO_MINIATURA}:-2", str(miniatura)],
                               timeout=60, check=False, capture_output=True)
                if miniatura.exists() and miniatura.stat().st_size > 0:
                    break
                miniatura.unlink(missing_ok=True)
            else:
                raise OSError("ffmpeg no pudo sacar un cuadro")
    return miniatura
 
 
def todas_las_fotos() -> list:
    """Todas las fotos del disco (en cualquier carpeta), de la mas nueva a la mas vieja."""
    fotos = []
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = [s for s in subcarpetas if not esta_oculto(Path(s))]
        fotos += [datos_de(Path(carpeta) / a) for a in archivos
                  if not a.startswith(".") and (es_foto(Path(a)) or es_video(Path(a)))]
    return sorted((f for f in fotos if f), key=lambda f: f["modificado"], reverse=True)
 
 
@app.before_request
def pedir_clave():
    """Antes de cada pagina pide usuario y contraseña; sin clave.txt no deja entrar a nadie."""
    if not ARCHIVO_CLAVE.is_file():
        return Response(f"Falta crear {ARCHIVO_CLAVE.name} con la contraseña (una linea).", 503)
    clave = ARCHIVO_CLAVE.read_text(encoding="utf-8").strip()
    datos = request.authorization
    if datos and clave and hmac.compare_digest(datos.username.encode(), USUARIO.encode()) \
            and hmac.compare_digest((datos.password or "").encode(), clave.encode()):
        return None
    if datos:
        app.logger.warning("Intento de acceso con clave incorrecta desde %s", request.remote_addr)
    return Response("Necesitas usuario y contraseña.", 401, {"WWW-Authenticate": 'Basic realm="Explorador"'})
 
 
# ================================================================== duplicados
def abrir_indice() -> sqlite3.Connection:
    """Abre (y crea la primera vez) el indice de archivos: ruta, tamano, fecha y huella (huella vacia = aun no calculada)."""
    conexion = sqlite3.connect(ARCHIVO_INDICE, timeout=30)
    conexion.execute("CREATE TABLE IF NOT EXISTS archivos (ruta TEXT PRIMARY KEY, tamano INTEGER, "
                     "modificado INTEGER, huella TEXT)")
    conexion.execute("CREATE INDEX IF NOT EXISTS por_tamano ON archivos (tamano)")
    return conexion
 
 
def calcular_huella(archivo: Path) -> str:
    """Huella SHA-256 del contenido del archivo (leido por pedazos, casi no gasta memoria)."""
    huella = hashlib.sha256()
    with open(archivo, "rb") as f:
        while pedazo := f.read(1024 * 1024):
            huella.update(pedazo)
    return huella.hexdigest()
 
 
def revisar_disco(conexion: sqlite3.Connection):
    """Pone el indice al dia: agrega archivos nuevos o cambiados (sin calcular huellas) y quita los que ya no estan.
 
    Solo lee tamanos y fechas, asi que es rapido. Se hace como mucho una vez por minuto.
    """
    if time.time() - ULTIMA_REVISION["momento"] < SEGUNDOS_ENTRE_REVISIONES:
        return
    en_disco = {}
    for carpeta, subcarpetas, archivos in os.walk(RAIZ):
        subcarpetas[:] = [d for d in subcarpetas if not esta_oculto(Path(d))]
        for nombre in archivos:
            if nombre.startswith("."):
                continue
            ruta = Path(carpeta) / nombre
            try:
                info = ruta.stat()
            except OSError:
                continue
            en_disco[ruta_relativa(ruta)] = (info.st_size, int(info.st_mtime))  # segundos: nanosegundos no caben en SQLite con fechas raras
    conocidos = {r: (t, m) for r, t, m in conexion.execute("SELECT ruta, tamano, modificado FROM archivos")}
    conexion.executemany("DELETE FROM archivos WHERE ruta = ?", [(r,) for r in conocidos if r not in en_disco])
    conexion.executemany("INSERT OR REPLACE INTO archivos (ruta, tamano, modificado, huella) VALUES (?, ?, ?, NULL)",
                         [(r, t, m) for r, (t, m) in en_disco.items() if conocidos.get(r) != (t, m)])
    conexion.commit()
    ULTIMA_REVISION["momento"] = time.time()
 
 
def buscar_duplicado(nuevo: Path):
    """Busca un archivo ya guardado con exactamente el mismo contenido que 'nuevo'.
 
    Devuelve (ruta_del_existente o None, huella_del_nuevo o None). Primero compara solo el tamano:
    si ningun archivo pesa lo mismo no puede haber duplicado y no se calcula ninguna huella.
    """
    tamano = nuevo.stat().st_size
    with abrir_indice() as conexion:
        revisar_disco(conexion)
        candidatos = conexion.execute("SELECT ruta, modificado, huella FROM archivos WHERE tamano = ?", (tamano,)).fetchall()
        if tamano == 0 or not candidatos:
            return None, None
        huella_nueva = calcular_huella(nuevo)
        for ruta, modificado, huella in candidatos:
            existente = RAIZ / ruta
            try:
                if huella is None:
                    huella = calcular_huella(existente)
                    conexion.execute("UPDATE archivos SET huella = ? WHERE ruta = ?", (huella, ruta))
                    conexion.commit()
            except OSError:
                continue
            if huella == huella_nueva:
                return ruta, huella_nueva
    return None, huella_nueva
 
 
def registrar_en_indice(archivo: Path, huella=None):
    """Anota un archivo recien guardado en el indice (con su huella si ya se habia calculado)."""
    info = archivo.stat()
    with abrir_indice() as conexion:
        conexion.execute("INSERT OR REPLACE INTO archivos (ruta, tamano, modificado, huella) VALUES (?, ?, ?, ?)",
                         (ruta_relativa(archivo), info.st_size, int(info.st_mtime), huella))
 
 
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
 .foto{position:relative;display:block;background:#333;border-radius:4px}
 .foto.video::after{content:"▶";position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#fff;font-size:30px;text-shadow:0 0 6px #000}
 .foto img{width:100%;aspect-ratio:1;object-fit:cover;display:block;background:#e5e5e5;border-radius:4px}
 table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #ddd;border-radius:8px}
 td{padding:8px 12px;border-bottom:1px solid #eee} td.num{color:#777;white-space:nowrap;text-align:right}
 td a{color:#222;text-decoration:none} td a:hover{color:#1a73e8}
 .subir{margin:0 0 14px;padding:10px 12px;background:#fff;border:1px dashed #aaa;border-radius:8px}
 .subir button{padding:6px 12px;cursor:pointer}
 .paginas{margin:20px 0;display:flex;gap:16px}
 #visor{display:none;position:fixed;inset:0;background:rgba(0,0,0,.92);z-index:20;align-items:center;justify-content:center}
 #visor.abierto{display:flex} #visor img{max-width:96vw;max-height:92vh}
 #visor button{position:absolute;background:none;border:0;color:#fff;font-size:42px;cursor:pointer;padding:16px}
 #cerrar{top:0;right:0} #anterior{left:0} #siguiente{right:0}
 #descargar{position:absolute;bottom:14px;color:#fff;font-size:14px}
</style></head><body>
<header><a href="/">📁 Archivos</a><a href="/fotos">🖼️ Fotos</a></header>
<main>
{% macro foto(f) %}<a class="foto{{ ' video' if f.es_video }}" href="/archivo/{{ f.ruta|urlencode }}" title="{{ f.nombre }}"
  data-grande="/{{ f.ver_como }}/{{ f.ruta|urlencode }}" data-tipo="{{ 'video' if f.es_video else 'foto' }}"><img loading="lazy" src="/miniatura/{{ f.ruta|urlencode }}" alt="" onerror="this.style.visibility='hidden'"></a>{% endmacro %}
 
{% if modo == "carpeta" %}
  <div class="ruta"><a href="/">Disco</a>{% for nombre, enlace in migas %} / <a href="/c/{{ enlace|urlencode }}">{{ nombre }}</a>{% endfor %}</div>
  <div class="subir"><input type="file" id="archivos" multiple> <button id="botonSubir">⬆️ Subir aquí</button> <span id="estado"></span></div>
  {% if carpetas %}<div class="carpetas">{% for c in carpetas %}<a class="carpeta" href="/c/{{ c.ruta|urlencode }}">📁 {{ c.nombre }}</a>{% endfor %}</div>{% endif %}
  {% if fotos %}<h2>Fotos y videos ({{ fotos|length }})</h2><div class="fotos">{% for f in fotos %}{{ foto(f) }}{% endfor %}</div>{% endif %}
  {% if otros %}<h2>Archivos ({{ otros|length }})</h2><table>{% for a in otros %}
    <tr><td>{{ a.icono }} <a href="/archivo/{{ a.ruta|urlencode }}">{{ a.nombre }}</a></td>
        <td class="num">{{ a.tamano }}</td><td class="num">{{ a.modificado.strftime("%d/%m/%Y") }}</td></tr>{% endfor %}</table>{% endif %}
  {% if not (carpetas or fotos or otros) %}<p>Carpeta vacía.</p>{% endif %}
{% else %}
  <h2>{{ total }} fotos y videos</h2>
  {% for mes, grupo in grupos %}<h2>{{ mes }}</h2><div class="fotos">{% for f in grupo %}{{ foto(f) }}{% endfor %}</div>{% endfor %}
  <div class="paginas">{% if pagina > 1 %}<a href="/fotos?pagina={{ pagina - 1 }}">← Más nuevas</a>{% endif %}
    {% if hay_mas %}<a href="/fotos?pagina={{ pagina + 1 }}">Más viejas →</a>{% endif %}</div>
{% endif %}
</main>
<div id="visor"><button id="cerrar">✕</button><button id="anterior">‹</button><img alt=""><video controls playsinline style="display:none;max-width:96vw;max-height:92vh"></video><div id="mensajeVideo" style="display:none;position:absolute;top:70px;color:#fff;background:#0008;padding:8px 14px;border-radius:8px;max-width:90vw"></div><button id="siguiente">›</button>
  <a id="descargar" href="#" download>Descargar original</a></div>
<script>
 const fotos=[...document.querySelectorAll('a.foto')], visor=document.getElementById('visor'), imagen=visor.querySelector('img'), video=visor.querySelector('video');
 let actual=-1;
 function mostrar(i){ if(i<0||i>=fotos.length) return; actual=i; const a=fotos[i], esVideo=a.dataset.tipo==='video';
   video.pause(); video.removeAttribute('src'); imagen.removeAttribute('src');
   imagen.style.display=esVideo?'none':'block'; video.style.display=esVideo?'block':'none';
   mensajeVideo.style.display='none'; video.dataset.convertido='';
   if(esVideo){ video.src=a.dataset.grande; } else { imagen.src=a.dataset.grande; }
   document.getElementById('descargar').href=a.href+'?descargar=1'; visor.classList.add('abierto'); }
 const mensajeVideo=document.getElementById('mensajeVideo');
 // Si el navegador no puede reproducir el video (ej. HEVC del iPhone) solo se avisa; convertirlos ahogaba la Pi
 video.addEventListener('error',()=>{
   if(actual<0||!video.getAttribute('src')) return;
   mensajeVideo.style.display='block';
   mensajeVideo.textContent='Este video no se puede ver en el navegador por ahora. Usa "Descargar original".'; });
 function cerrar(){ mensajeVideo.style.display='none'; video.pause(); video.removeAttribute('src'); visor.classList.remove('abierto'); imagen.removeAttribute('src'); actual=-1; }
 fotos.forEach((a,i)=>a.addEventListener('click',e=>{e.preventDefault();mostrar(i);}));
 document.getElementById('cerrar').onclick=cerrar;
 document.getElementById('anterior').onclick=()=>mostrar(actual-1);
 document.getElementById('siguiente').onclick=()=>mostrar(actual+1);
 document.addEventListener('keydown',e=>{ if(actual<0) return;
   if(e.key==='Escape') cerrar(); if(e.key==='ArrowRight') mostrar(actual+1); if(e.key==='ArrowLeft') mostrar(actual-1); });
 
 const botonSubir=document.getElementById('botonSubir');
 if(botonSubir){ botonSubir.onclick=async()=>{
   const lista=[...document.getElementById('archivos').files], estado=document.getElementById('estado');
   if(!lista.length){ estado.textContent='Elige archivos primero.'; return; }
   botonSubir.disabled=true; const omitidas=[];
   for(let i=0;i<lista.length;i++){
     try{ await new Promise((ok,fallo)=>{
       const pedido=new XMLHttpRequest(); pedido.open('POST','/subir/'+encodeURI({{ (ruta or '')|tojson }}));
       pedido.upload.onprogress=e=>{ if(e.lengthComputable) estado.textContent=`Subiendo ${i+1}/${lista.length}: ${Math.round(e.loaded*100/e.total)}%`; };
       pedido.onload=()=>{ if(pedido.status!==200) return fallo(new Error(`${lista[i].name}: error ${pedido.status}`));
         try{ const r=JSON.parse(pedido.responseText); if(r.duplicado) omitidas.push(`${lista[i].name} (ya estaba en ${r.duplicado})`); }catch(e){}
         ok(); };
       pedido.onerror=()=>fallo(new Error(`${lista[i].name}: sin conexion`));
       const datos=new FormData(); datos.append('archivo',lista[i]); pedido.send(datos);
     }); }catch(error){ estado.textContent='Fallo: '+error.message; botonSubir.disabled=false; return; }
   }
   if(!omitidas.length){ location.reload(); return; }
   estado.textContent=`Subidos ${lista.length-omitidas.length}. Omitidos por duplicado (${omitidas.length}): ${omitidas.join('; ')} `;
   const recargar=document.createElement('a'); recargar.href=location.href; recargar.textContent='[Recargar]'; estado.appendChild(recargar);
   botonSubir.disabled=false; }; }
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
    elementos = [d for d in (datos_de(h) for h in hijos) if d]
    partes = [p for p in ruta.split("/") if p]
    migas = [(p, "/".join(partes[: i + 1])) for i, p in enumerate(partes)]
    return render_template_string(
        PLANTILLA, modo="carpeta", titulo=carpeta.name or "Disco", migas=migas, ruta=ruta,
        carpetas=[e for e in elementos if e["es_carpeta"]],
        fotos=[e for e in elementos if e["es_foto"] or e["es_video"]],
        otros=[e for e in elementos if not e["es_carpeta"] and not e["es_foto"] and not e["es_video"]])
 
 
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
 
 
@app.route("/subir/", defaults={"ruta": ""}, methods=["POST"])
@app.route("/subir/<path:ruta>", methods=["POST"])
def subir_archivo(ruta):
    """Guarda UN archivo subido en la carpeta indicada (la pagina los manda de uno en uno). Nunca pisa uno existente."""
    carpeta = ruta_segura(ruta)
    if not carpeta.is_dir():
        abort(404)
    origen = request.headers.get("Origin")  # evita que otra pagina abierta en tu navegador suba cosas sin que lo sepas
    if origen and origen.split("://", 1)[-1] != request.host:
        abort(403)
    archivo = request.files.get("archivo")
    nombre = Path((archivo.filename if archivo else "").replace("\\", "/")).name
    if not nombre or esta_oculto(Path(nombre)):
        abort(400)
    temporal = carpeta / f".subiendo-{secrets.token_hex(6)}"  # oculto: no sale en listas ni en el indice
    with CANDADO_INDICE:  # de uno en uno, para que dos subidas iguales no pasen juntas
        try:
            archivo.save(temporal)
            existente, huella = buscar_duplicado(temporal)
            if existente:
                temporal.unlink()
                app.logger.info("Subida omitida: %s ya existe como %s", nombre, existente)
                return {"ok": True, "duplicado": existente, "nombre": nombre}
            destino = nombre_libre(carpeta, nombre)
            temporal.replace(destino)
            registrar_en_indice(destino, huella)
        except BaseException:
            temporal.unlink(missing_ok=True)
            raise
    return {"ok": True, "nombre": destino.name}
 
 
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
    if not foto.is_file() or not (es_foto(foto) or es_video(foto)):
        abort(404)
    try:
        miniatura = crear_miniatura_video(foto) if es_video(foto) else crear_miniatura(foto)
        return send_file(miniatura, max_age=86400)
    except (OSError, ValueError, subprocess.SubprocessError) as error:  # imagen danada o formato raro
        app.logger.warning("No se pudo crear la miniatura de %s: %r", foto, error)
        abort(404)
 
 
@app.route("/vista/<path:ruta>")
def ver_foto_grande(ruta):
    """Version JPG grande (2000 px) de una foto que el navegador no abre directo, como HEIC del iPhone."""
    foto = ruta_segura(ruta)
    if not foto.is_file() or not es_foto(foto):
        abort(404)
    try:
        return send_file(crear_miniatura(foto, lado=2000), max_age=86400)
    except (OSError, ValueError) as error:
        app.logger.warning("No se pudo convertir %s: %r", foto, error)
        abort(404)
 
 
if __name__ == "__main__":
    print(f"Explorador en http://0.0.0.0:{PUERTO}  (raiz: {RAIZ})", flush=True)
    app.run(host="0.0.0.0", port=PUERTO, threaded=True)
 