"""Ventana local: abre http://127.0.0.1:8765 en el navegador. No acepta conexiones de fuera."""
import io
import json
import os
import secrets
import sys
import threading
import traceback
import urllib.request
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from formatos import DIRECTOS, ImagenIlegible, abrir
from motor import IMAGENES, RAIZ, Motor

PUERTO = 8765
DIRECCION = f"http://127.0.0.1:{PUERTO}"
ANFITRIONES = {f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}"}
MAX_CUERPO = 1_000_000
motor = Motor()
trabajo = threading.Lock()  # analizar la base y leer con Qwen, de una en una


def como_jpg(ruta, lado=None):
    """Para formatos que el navegador no muestra, como HEIC o TIFF."""
    salida = io.BytesIO()
    abrir(ruta, lado).save(salida, "JPEG", quality=92)
    return salida.getvalue()


@lru_cache(maxsize=40)
def vista_previa(ruta, _fecha):
    return como_jpg(ruta, 1600)


def preparar():
    try:
        if not motor.cargado:
            motor.cargar()
        motor.actualizar()
    except Exception as e:
        traceback.print_exc()
        motor.estado = {"fase": "error", "hechas": 0, "total": 0, "errores": [str(e)], "ignoradas": []}


def empezar(tarea, estado=None):
    """Lanza una tarea larga si no hay otra en marcha. Devuelve si pudo."""
    if not trabajo.acquire(blocking=False):
        return False
    if estado:
        motor.estado = estado

    def correr():
        try:
            tarea()
        finally:
            trabajo.release()
    threading.Thread(target=correr, daemon=True).start()
    return True


class PeticionMala(ValueError):
    """El mensaje se muestra al usuario."""


class Ventana(BaseHTTPRequestHandler):
    timeout = 30  # segundos sin recibir nada; una conexión a medias no se queda abierta

    def responder(self, cuerpo, tipo="application/json; charset=utf-8", codigo=200, politica="default-src 'none'"):
        if not isinstance(cuerpo, bytes):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        for nombre, valor in {
            "Content-Type": tipo, "Content-Length": str(len(cuerpo)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin", "Content-Security-Policy": politica,
        }.items():
            self.send_header(nombre, valor)
        self.end_headers()
        self.wfile.write(cuerpo)

    def fallar(self, mensaje, codigo):
        self.responder({"error": mensaje}, codigo=codigo)

    def permitido(self, ruta):
        """Solo esta ventana usa el programa: ni otra dirección ni otra web abierta en el navegador."""
        if self.headers.get("Host") not in ANFITRIONES:
            return False
        return ruta == "/" or self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")

    def do_GET(self):
        url = urlparse(self.path)
        if not self.permitido(url.path):
            return self.fallar("No permitido", 403)
        if url.path == "/":
            return self.pagina()
        if url.path == "/api/estado":
            return self.responder({**motor.estado, "profundo": motor.progreso, "fotos": {**motor.fotos, "pendientes": motor.pendientes()}})
        if url.path == "/img":
            datos = parse_qs(url.query)
            return self.imagen(datos.get("id", [""])[0], "completa" in datos)
        self.fallar("No encontrado", 404)

    def pagina(self):
        clave = secrets.token_urlsafe(16)  # solo se ejecuta el código de la propia página
        cuerpo = (RAIZ / "web" / "index.html").read_text("utf-8").replace("<script>", f'<script nonce="{clave}">')
        self.responder(cuerpo.encode(), "text/html; charset=utf-8", politica=(
            f"default-src 'none'; script-src 'nonce-{clave}'; style-src 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"))

    def imagen(self, clave, completa):
        ficha = motor.indice.get(clave)  # solo imágenes ya indexadas: no sirve para leer otros archivos
        if not ficha:
            return self.fallar("No encontrado", 404)
        ruta = IMAGENES / clave
        try:
            if ficha["formato"] in DIRECTOS:
                cuerpo, tipo = ruta.read_bytes(), DIRECTOS[ficha["formato"]]
            else:
                cuerpo, tipo = como_jpg(ruta) if completa else vista_previa(ruta, ruta.stat().st_mtime_ns), "image/jpeg"
        except (ImagenIlegible, OSError):
            return self.fallar("La imagen ya no está o no se puede abrir", 404)
        self.responder(cuerpo, tipo)

    def leer_datos(self):
        try:
            largo = int(self.headers.get("Content-Length", 0))
            if not 0 <= largo <= MAX_CUERPO:
                raise PeticionMala("El texto es demasiado largo")
            datos = json.loads(self.rfile.read(largo) or b"{}")
        except PeticionMala:
            raise
        except (ValueError, RecursionError) as e:
            raise PeticionMala("Petición no válida") from e
        if not isinstance(datos, dict):
            raise PeticionMala("Petición no válida")
        return datos

    def do_POST(self):
        # exigir JSON obliga al navegador a pedir permiso antes de enviar algo desde otra web, y no lo obtiene
        if not self.permitido(self.path) or self.headers.get("Content-Type") != "application/json":
            return self.fallar("No permitido", 403)
        accion = {"/api/buscar": self.buscar, "/api/corregir": self.corregir, "/api/saltar": self.saltar, "/api/fotos": self.fotos,
                  "/api/actualizar": self.actualizar, "/api/carpeta": self.carpeta, "/api/qwen": self.qwen}.get(self.path)
        if not accion:
            return self.fallar("No encontrado", 404)
        try:
            self.responder(accion(self.leer_datos()) or {"ok": True})
        except (ConnectionError, TimeoutError):
            raise
        except PeticionMala as e:
            self.fallar(str(e), 400)
        except Exception as e:
            traceback.print_exc()
            self.fallar(f"Fallo interno ({type(e).__name__}). El detalle está en la ventana negra.", 500)

    def buscar(self, datos):
        if motor.estado["fase"] != "listo":
            raise PeticionMala("La base aún se está preparando")
        texto = datos.get("texto")
        # un emoji cortado al pegar deja medio carácter, que los modelos no aceptan
        texto = texto.encode("utf-8", "replace").decode().strip() if isinstance(texto, str) else ""
        if not texto:
            raise PeticionMala("Escribe algún texto")
        try:
            cantidad, peso = int(datos.get("cantidad", 6)), float(datos.get("peso_emocion", 0.7))
        except (ValueError, TypeError, OverflowError) as e:
            raise PeticionMala("Petición no válida") from e
        grupos, aviso = motor.buscar(texto, max(1, min(cantidad, 30)), datos.get("modo"), max(0.0, min(peso, 1.0)),
                                     datos.get("emocion"), datos.get("profundo") is True)
        return {"grupos": grupos, "aviso": aviso}

    def corregir(self, datos):
        clave, emocion = datos.get("id"), datos.get("emocion")
        if not isinstance(clave, str) or not motor.corregir(clave, emocion):
            raise PeticionMala("Imagen o emoción desconocida")

    def saltar(self, _):
        motor.saltar.set()

    def fotos(self, datos):
        if datos.get("parar"):
            motor.parar_fotos.set()
        elif motor.estado["fase"] != "listo" or not empezar(motor.leer_fotos):
            raise PeticionMala("Espera a que termine la tarea en curso")

    def actualizar(self, _):
        fase = "analizando" if motor.cargado else "cargando"
        if not empezar(preparar, {"fase": fase, "hechas": 0, "total": 0, "errores": [], "ignoradas": []}):
            raise PeticionMala("Espera a que termine la tarea en curso, o detenla")

    def qwen(self, _):
        return motor.profundo.revisar()

    def carpeta(self, _):
        IMAGENES.mkdir(exist_ok=True)
        os.startfile(IMAGENES)

    def log_message(self, *_):
        pass


class Servidor(ThreadingHTTPServer):
    allow_reuse_address = False  # en Windows permitiría dos copias en el mismo puerto

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):  # el navegador canceló: no es un fallo
            super().handle_error(request, client_address)


def ya_abierto():
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(DIRECCION + "/api/estado", timeout=5) as r:
            return "fase" in json.load(r)
    except (OSError, ValueError):
        return False


def main():
    try:
        servidor = Servidor(("127.0.0.1", PUERTO), Ventana)
    except OSError:
        if not ya_abierto():
            sys.exit(f"Otro programa está usando el puerto {PUERTO}. Ciérralo y vuelve a abrir este.")
        print("Ya estaba abierto; muestro la ventana existente.")
        webbrowser.open(DIRECCION)
        return
    empezar(preparar)
    print(f"Texto a Imagen: {DIRECCION}\nCierra esta ventana negra para terminar.")
    if "--sin-navegador" not in sys.argv:
        webbrowser.open(DIRECCION)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
