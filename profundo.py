"""Análisis profundo: pregunta la emoción a Qwen, que corre en LM Studio en este mismo PC."""
import base64
import http.client
import io
import json
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from formatos import abrir

MODELO = "qwen3.5-4b"  # basta con que el nombre del modelo en LM Studio lo contenga
NOMBRE = "texto-a-imagen"
MINUTOS_EN_MEMORIA = 10  # sin uso, LM Studio lo descarga y libera unos 3.4 GB
MAX_LETRAS = 3000  # de un texto más largo lee el principio y el final

INSTRUCCIONES = (
    "Identificas la emoción que transmite un texto en español, aunque no se diga abiertamente: piensa en la "
    "situación y en cómo se siente quien la vive. Emociones: alegria, tristeza, enojo, angustia (miedo, "
    "preocupación, peligro), sorpresa, asco, neutral (solo si es información sin carga emocional). "
    "Responde en JSON con la emoción principal y la secundaria.")

INSTRUCCIONES_FOTO = (
    "Miras una imagen y dices qué ocurre en ella y qué emoción transmite. Fíjate en la situación, los gestos y lo que "
    "les pasa a las personas, no en los colores. Emociones: alegria, tristeza (duelo, pérdida, soledad), enojo (pelea, "
    "protesta, violencia), angustia (miedo, peligro, desastre), sorpresa, asco (suciedad, podredumbre), neutral (sin "
    "carga emocional). Responde en JSON: descripcion (una frase en español de unas 20 palabras: quién aparece, qué "
    "ocurre y dónde), emoción principal y secundaria.")
INSTRUCCIONES_CAPTURA = (
    "Miras la captura de un chat y dices qué emoción transmite. Te doy también el texto leído, porque la imagen puede "
    "verse pequeña. Fíjate en lo que sienten las personas aunque no lo digan abiertamente, en los emoticonos como :( y "
    "en los stickers o fotos. Emociones: alegria, tristeza (duelo, despedida, soledad, añoranza), enojo (reclamo, pelea), "
    "angustia (miedo, preocupación), sorpresa, asco, neutral (solo trámites o información sin carga emocional). Responde "
    "en JSON: pistas (los emoticonos, stickers o fotos que se ven dentro del chat y qué expresan; «ninguna» si no hay), "
    "emocion_pistas (la emoción de esas pistas; neutral si no hay), "
    "descripcion (una frase en tercera persona de unas 20 palabras: qué viven y sienten esas personas), emoción "
    "principal y secundaria.")
LADO_FOTO = 640


class SinQwen(Exception):
    """Qwen no está disponible; el mensaje se muestra al usuario."""


class RespuestaMala(SinQwen):
    """Qwen contestó, pero no se entiende: solo afecta a esa imagen."""


class Profundo:
    def __init__(self, emociones):
        self.emociones = emociones
        self.vistos = {}
        self.url = self.modelo = None
        self.abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # nunca por un proxy

    @staticmethod
    def _ruta_lms():
        propio = Path.home() / ".lmstudio" / "bin" / "lms.exe"
        return str(propio) if propio.exists() else shutil.which("lms")

    def _lms(self, *args, espera=180):
        lms = self._ruta_lms()
        if not lms:
            raise SinQwen("No encuentro LM Studio en este PC.")
        # a un archivo y no a una tubería: el servicio que arranca lms la dejaría abierta
        with tempfile.TemporaryFile() as salida:
            try:
                r = subprocess.run([lms, *args], stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.DEVNULL,
                                   timeout=espera, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (subprocess.TimeoutExpired, OSError) as e:
                raise SinQwen("LM Studio no responde.") from e
            salida.seek(0)
            texto = salida.read().decode("utf-8", "replace")
        if r.returncode:
            raise SinQwen(f"LM Studio no pudo completar «{args[0]}».")
        return texto

    def _json(self, *args):
        texto = self._lms(*args, "--json")
        for linea in reversed(texto.splitlines()):
            try:
                return json.loads(linea)
            except ValueError:
                continue
        raise SinQwen("No entiendo la respuesta de LM Studio.")

    def _instalados(self):
        """Copias de Qwen descargadas en LM Studio; primero las que pueden ver imágenes."""
        modelos = [m for m in self._json("ls") if MODELO in m["modelKey"].lower()]
        return sorted(modelos, key=lambda m: not m.get("vision"))

    def revisar(self):
        """Qué pasos de la guía de instalación están hechos ya en este PC."""
        hecho = {"lmstudio": bool(self._ruta_lms()), "modelo": False, "vision": False, "aviso": None}
        if hecho["lmstudio"]:
            try:
                modelos = self._instalados()
                hecho["modelo"] = bool(modelos)
                hecho["vision"] = bool(modelos and modelos[0].get("vision"))
            except SinQwen as e:
                hecho["aviso"] = str(e)
            except (AttributeError, KeyError, TypeError):
                hecho["aviso"] = "No entiendo la respuesta de LM Studio. Actualízalo a la última versión."
        return hecho

    def preparar(self):
        """Arranca el servidor y carga el modelo si hace falta."""
        try:
            estado = self._json("server", "status")
            if not estado.get("running"):
                self._lms("server", "start")
                estado = self._json("server", "status")
            if not estado.get("running"):
                raise SinQwen("No se pudo arrancar el servidor de LM Studio.")
            self.url = f"http://127.0.0.1:{int(estado['port'])}/v1/chat/completions"
            self.modelo = next((m["identifier"] for m in self._json("ps") if MODELO in m["modelKey"].lower()), None)
            instalados = [] if self.modelo else self._instalados()
        except (AttributeError, KeyError, TypeError, ValueError) as e:  # otra versión de LM Studio
            raise SinQwen("No entiendo la respuesta de LM Studio.") from e
        if not self.modelo:
            if not instalados:
                raise SinQwen("Falta descargar Qwen3.5-4B en LM Studio.")
            self._lms("load", instalados[0]["modelKey"], "--identifier", NOMBRE, "--context-length", "4096", "--parallel", "1",
                      "--ttl", str(MINUTOS_EN_MEMORIA * 60), "-y")
            self.modelo = NOMBRE

    def emocion(self, texto):
        if texto in self.vistos:
            return self.vistos[texto]
        corto = texto if len(texto) <= MAX_LETRAS else texto[:MAX_LETRAS // 2] + "\n…\n" + texto[-MAX_LETRAS // 2:]
        d = self._pedir(INSTRUCCIONES, corto, ["principal", "secundaria"])
        if len(self.vistos) >= 2000:
            self.vistos.clear()
        self.vistos[texto] = self.reparto(d)
        return self.vistos[texto]

    def leer_imagen(self, ruta, texto=None):
        """Descripción y emociones de una foto, o de una captura si se da su texto. Tarda unos 25 segundos."""
        jpg = io.BytesIO()
        abrir(ruta, LADO_FOTO).save(jpg, "JPEG", quality=88)
        url = "data:image/jpeg;base64," + base64.b64encode(jpg.getvalue()).decode()
        pregunta = f"Texto de la captura:\n{texto[:MAX_LETRAS]}" if texto else "Describe esta imagen."
        contenido = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": pregunta}]
        campos = ["descripcion", "principal", "secundaria"]
        if texto:
            return self._pedir(INSTRUCCIONES_CAPTURA, contenido, ["pistas", "emocion_pistas"] + campos)
        return self._pedir(INSTRUCCIONES_FOTO, contenido, campos)

    def reparto(self, d):
        """Convierte emoción principal y secundaria en un reparto de probabilidad."""
        v = np.full(len(self.emociones), 0.01)
        pistas = d.get("emocion_pistas", "neutral")
        # un sticker llorando dice más de cómo se siente alguien que sus palabras amables
        pesos = {"principal": 0.75, "secundaria": 0.2} if pistas == "neutral" else {"emocion_pistas": 0.5, "principal": 0.35, "secundaria": 0.1}
        for campo, peso in pesos.items():
            v[self.emociones.index(d[campo])] += peso
        return v / v.sum()

    def _pedir(self, instrucciones, contenido, campos):
        emocion = {"type": "string", "enum": self.emociones}
        libres = {"pistas": {"type": "string", "maxLength": 100}, "descripcion": {"type": "string", "maxLength": 240}}
        esquema = {"type": "object", "properties": {c: libres.get(c, emocion) for c in campos},
                   "required": campos, "additionalProperties": False}
        cuerpo = json.dumps({
            "model": self.modelo, "temperature": 0, "max_tokens": 220, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": instrucciones}, {"role": "user", "content": contenido}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "respuesta", "strict": True, "schema": esquema}},
        }).encode()
        try:
            peticion = urllib.request.Request(self.url, cuerpo, {"Content-Type": "application/json"})
            with self.abridor.open(peticion, timeout=180) as r:
                respuesta = json.load(r)["choices"][0]["message"]["content"]
            d = json.loads(respuesta)
            if any(not isinstance(d[c], str) if c in libres else d[c] not in self.emociones for c in campos):
                raise ValueError("campo no válido")
            return d
        except urllib.error.HTTPError as e:
            if "descripcion" in campos and e.code == 400:
                raise SinQwen("Esta copia de Qwen no puede ver imágenes. Mira «Cómo instalar Qwen».") from e
            raise SinQwen("Qwen dejó de responder.") from e
        except (OSError, http.client.HTTPException) as e:
            raise SinQwen("Qwen dejó de responder.") from e
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise RespuestaMala("Qwen dio una respuesta que no se entiende.") from e
