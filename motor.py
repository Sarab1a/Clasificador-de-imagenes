"""Motor local: lee las imágenes, detecta su emoción y las compara con un texto."""
import gc
import hashlib
import json
import os
import re
import threading
import time
import traceback
from functools import cached_property
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
# se crea cuando ya están todos los modelos; desde entonces el programa no vuelve a usar internet
DESCARGADO = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "texto-a-imagen.listo"
if DESCARGADO.exists():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

import numpy as np
import torch

from formatos import DIRECTOS, EXTENSIONES, ImagenIlegible, abrir, identificar
from profundo import Profundo, RespuestaMala, SinQwen

RAIZ = Path(__file__).parent
IMAGENES = RAIZ / "imagenes"
INDICE = RAIZ / "indice.json"
CORRECCIONES = RAIZ / "correcciones.json"
LECTURAS = RAIZ / "fotos_qwen.json"  # lo que Qwen entendió de cada imagen; costoso, se conserva
VERSION = 10  # subirlo obliga a releer todas las imágenes

PESO_GUIA, TEMPERATURA, FRENO_NEUTRAL = 0.45, 0.05, 0.35
AREA_CAPTURA = 0.025  # con menos superficie de texto es una foto con letreros, no una captura
PESO_QWEN = 0.6  # en el análisis profundo, frente al motor rápido
CAPTURA_LARGA = 2.5  # alto entre ancho; el lector encoge las más alargadas hasta no entenderlas, así que van por trozos
MAX_FRASES = 60  # de un texto muy largo se toman tantas, repartidas por igual
MAX_PARTES = 100  # resultados como mucho al buscar por frases o estrofas

EMOCIONES = ["alegria", "tristeza", "enojo", "angustia", "sorpresa", "asco", "neutral"]
DE_MODELO = {"joy": "alegria", "sadness": "tristeza", "anger": "enojo", "fear": "angustia",
             "surprise": "sorpresa", "disgust": "asco", "others": "neutral"}
# CLIP entiende mejor el inglés; solo se usa en imágenes casi sin texto.
VISUAL = {
    "alegria": ["a happy smiling face", "people laughing and celebrating", "a joyful bright scene"],
    "tristeza": ["a sad crying face with tears", "a lonely person grieving", "a gloomy melancholic scene"],
    "enojo": ["an angry furious face", "people fighting and yelling", "a scene full of rage"],
    "angustia": ["a terrified face screaming in fear", "an anxious worried person", "a scary threatening scene"],
    "sorpresa": ["an astonished face with open mouth", "a person amazed by a surprise"],
    "asco": ["a disgusted nauseated face", "rotten dirty disgusting food"],
    "neutral": ["a neutral expressionless face", "an ordinary everyday object", "a plain calm scene"],
}
# Situaciones típicas de cada emoción. El clasificador solo capta bien la emoción dicha
# abiertamente; estas frases ayudan cuando el texto la sugiere. Se pueden añadir más.
GUIA = {
    "alegria": ["Estoy muy feliz", "Nos reímos toda la tarde juntos", "Conseguí lo que tanto había soñado", "Hoy es un gran día y todo va bien",
                "Celebramos con toda la familia", "Me siento lleno de energía y con ganas de vivir", "Te quiero mucho, gracias por estar conmigo",
                "Cantamos y bailamos hasta el amanecer", "Qué bonito es verte otra vez", "Salió el sol y me siento en paz"],
    "tristeza": ["Estoy muy triste", "Te extraño cada día", "Se fue y no va a volver", "La casa se siente vacía desde que no está",
                 "Lloré toda la noche", "Conservo sus cosas y me duele mirarlas", "Me siento solo y sin ganas de nada", "Perdí a alguien que amaba",
                 "Ya nada es como antes", "Me rompieron el corazón"],
    "enojo": ["Estoy furioso", "Me mentiste y te burlaste de mí", "Estoy harto de que no me respeten", "Esto es una injusticia y una vergüenza",
              "Siempre haces lo que quieres y no te importa nadie", "Me estafaron y nadie responde", "No me vuelvas a hablar", "Qué rabia me da esa gente",
              "Deja de gritarme", "Me traicionó mi propio amigo"],
    "angustia": ["Tengo mucho miedo", "Creo que alguien me sigue en la oscuridad", "No puedo respirar de los nervios", "Me preocupa que algo malo pase",
                 "Oí un ruido extraño y estoy solo", "No me alcanza el dinero y no sé qué hacer", "Espero los resultados del médico y no puedo dormir",
                 "Siento una presión en el pecho", "Pienso todo el tiempo que va a salir mal", "Me persiguen, ayúdame"],
    "sorpresa": ["No me lo puedo creer", "Apareció de repente y me quedé sin palabras", "Jamás imaginé que esto pasaría", "¿En serio? ¿Cómo es posible?",
                 "Descubrí algo totalmente inesperado", "Me quedé con la boca abierta", "Resultó que todo era una fiesta sorpresa"],
    "asco": ["Qué asco", "La comida estaba podrida y llena de moho", "Me dieron ganas de vomitar", "Huele horrible, está todo sucio",
             "Había cucarachas en la cocina", "Es repugnante, no quiero ni tocarlo", "El baño estaba asqueroso"],
    "neutral": ["La reunión es a las diez", "El documento tiene veinte páginas", "Compra pan y leche", "El autobús pasa cada media hora",
                "Te envío la dirección", "La tienda abre de lunes a viernes", "El curso dura tres meses", "Nos vemos en la oficina"],
}
HORA = re.compile(r"^\W*\d{1,2}[:.]\d{2}")
EMOTICONO = re.compile(r"^([:;=xX]['´-]?[()DPpOo/|\\\[\]]+|<3+)$")
TELEFONO = re.compile(r"\+?\d[\d\s()-]{7,}\d")
RUIDO_CHAT = re.compile(
    r"^(\W*\d{1,2}[:.]\d{2}(\s*[ap]\.?\s?m\.?)?\W*|\d{1,3}\s?%?|hoy|ayer|(lunes|martes|miércoles|jueves|viernes|sábado|domingo)"
    r"|\d{1,2} de [a-z]+( de \d{4})?|[a-z]{3,9}\.? \d{1,2}, \d{4}( (at|a las) \d{1,2}:\d{2}.*)?|en línea|escribiendo\W*|visto|leído|entregado|mensaje|reenviado|editado|tú|\w|\W+)$", re.I)


def _unir(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def fragmentar(texto):
    """Parte en frases. Las de una o dos palabras («¡Qué coraje!») van con la anterior."""
    salida = []
    for linea in texto.splitlines():
        nuevas = []
        for frase in re.split(r"(?<=[.!?…])\s+", linea.strip()):
            if nuevas and (len(frase.split()) < 3 or len(nuevas[-1].split()) < 3):
                nuevas[-1] += " " + frase
            elif frase:
                nuevas.append(frase)
        salida += nuevas
    return salida


def en_estrofas(texto):
    """Bloques separados por una línea en blanco. Sin ellas, en prosa, cada línea es un párrafo."""
    bloques = [b.strip() for b in re.split(r"\n\s*\n", texto) if b.strip()]
    if len(bloques) == 1:
        lineas = [x.strip() for x in bloques[0].splitlines() if x.strip()]
        if len(bloques[0].split()) / len(lineas) > 12:
            return lineas
    return bloques


def de_frases(nombre):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer("sentence-transformers/" + nombre, device="cpu")


def repartir(lista, maximo):
    """Hasta `maximo` elementos, tomados a intervalos iguales."""
    return lista if len(lista) <= maximo else [lista[i] for i in np.linspace(0, len(lista) - 1, maximo).astype(int)]


def cargar_json(ruta):
    """El diccionario guardado, o uno vacío. Un archivo dañado se aparta para que no bloquee el programa."""
    try:
        datos = json.loads(ruta.read_text("utf-8"))
        if isinstance(datos, dict):
            return datos
    except FileNotFoundError:
        return {}
    except ValueError:
        pass
    ruta.replace(ruta.with_suffix(".danado"))
    return {}


def guardar_json(ruta, datos):
    """Escribe aparte y sustituye de golpe: un apagón a medias no deja el archivo roto."""
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False), "utf-8")
    for intento in range(10):
        try:
            return temporal.replace(ruta)
        except PermissionError:  # en Windows, el antivirus puede tenerlo abierto un instante
            if intento == 9:
                raise
            time.sleep(0.05)


class Motor:
    def __init__(self):
        self.candado = threading.Lock()  # los modelos atienden de uno en uno
        self.cargado = False
        self.indice = {}
        self.tabla = None  # el índice en matrices, para buscar rápido
        self.manual = {}  # emociones corregidas a mano, por huella: siguen a la imagen aunque cambie de nombre
        self.candado_manual = threading.Lock()
        self.profundo = Profundo(EMOCIONES)
        self.turno_profundo = threading.Lock()  # Qwen atiende una búsqueda cada vez
        self.progreso = None
        self.saltar = threading.Event()
        self.parar_fotos = threading.Event()
        self.fotos = {"leyendo": False, "hechas": 0, "total": 0, "aviso": None}
        self.estado = {"fase": "cargando", "hechas": 0, "total": 0, "errores": [], "ignoradas": []}

    # ---------- modelos ----------
    def cargar(self):
        """Prepara los modelos. La primera vez los descarga todos, unos 2 GB."""
        primera = not DESCARGADO.exists()
        if primera:
            self.estado = {**self.estado, "fase": "descargando"}
        try:
            self._cargar_modelos()
            if primera:
                self.prototipos, self.clip_es  # con nombrarlos se descargan
                self.ocr(np.zeros((48, 320, 3), np.uint8), use_det=False, use_cls=False, use_rec=True)  # este, al leer algo
                self.__dict__.pop("clip_es")
                DESCARGADO.touch()
        except Exception as e:
            if primera:
                raise RuntimeError("no pude descargar los modelos; comprueba tu conexión a internet") from e
            if isinstance(e, OSError) and not getattr(e, "winerror", None):
                DESCARGADO.unlink(missing_ok=True)
                raise RuntimeError("faltan archivos de los modelos; cierra el programa y ábrelo de nuevo con internet") from e
            raise
        self.cargado = True

    def _cargar_modelos(self):
        """Los dos que usa toda búsqueda. Los demás se cargan cuando hacen falta."""
        from huggingface_hub.utils import logging as avisos_hub
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        from transformers.utils import logging as avisos

        for registro in (avisos_hub, avisos):  # sin conexión repiten avisos que no importan
            registro.set_verbosity_error()
        if DESCARGADO.exists():
            avisos.disable_progress_bar()
        nombre = "pysentimiento/robertuito-emotion-analysis"
        self.tok = AutoTokenizer.from_pretrained(nombre)
        self.emo = AutoModelForSequenceClassification.from_pretrained(nombre).eval()
        etiquetas = [DE_MODELO[self.emo.config.id2label[i]] for i in range(len(EMOCIONES))]
        self.orden = [etiquetas.index(e) for e in EMOCIONES]
        self.sem = de_frases("paraphrase-multilingual-MiniLM-L12-v2")
        self.guia = [_unir(self.sem.encode(GUIA[e])) for e in EMOCIONES]

    @cached_property
    def clip(self):
        """Entiende fotos."""
        return de_frases("clip-ViT-B-32")

    @cached_property
    def clip_es(self):
        """Compara un texto en español con las fotos que Qwen no ha descrito."""
        return de_frases("clip-ViT-B-32-multilingual-v1")

    @cached_property
    def prototipos(self):
        return _unir([_unir(self.clip.encode(VISUAL[e])).mean(0) for e in EMOCIONES])

    @cached_property
    def ocr(self):
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        return RapidOCR(params={
            "Global.log_level": "error",
            "Rec.lang_type": LangRec.LATIN, "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
        })

    def soltar_lectores(self):
        """Libera casi 1 GB: solo sirven para analizar imágenes nuevas."""
        for nombre in ("clip", "ocr"):
            self.__dict__.pop(nombre, None)
        gc.collect()

    # ---------- análisis ----------
    def emocion_texto(self, texto):
        """Reparto de probabilidad entre emociones, sumando el texto entero y sus partes."""
        partes = repartir(fragmentar(texto), MAX_FRASES) or [texto]
        bloques = [" ".join(partes)] + (partes if len(partes) > 1 else [])
        bloques = [re.sub(r"https?://\S+", "url", re.sub(r"@\w+", "@usuario", b)) for b in bloques]
        pesos = np.array([1.0] + [1.0 / len(partes)] * (len(bloques) - 1))
        probs = np.zeros((len(bloques), len(EMOCIONES)))
        por_largo = sorted(range(len(bloques)), key=lambda i: len(bloques[i]))  # juntar largos y cortos los hace a todos lentos
        for i in range(0, len(bloques), 16):
            lote = por_largo[i:i + 16]
            entrada = self.tok([bloques[j] for j in lote], return_tensors="pt", truncation=True, max_length=128, padding=True)
            with torch.inference_mode():
                probs[lote] = torch.softmax(self.emo(**entrada).logits, -1).numpy()[:, self.orden]
        vectores = _unir(self.sem.encode(bloques))
        cercania = np.stack([np.sort(vectores @ g.T, axis=1)[:, -2:].mean(1) for g in self.guia], 1)
        guia = np.exp((cercania - cercania.max(1, keepdims=True)) / TEMPERATURA)
        guia /= guia.sum(1, keepdims=True)
        probs[:, -1] *= FRENO_NEUTRAL  # el clasificador abusa de «neutral»
        probs /= probs.sum(1, keepdims=True)
        probs = (1 - PESO_GUIA) * probs + PESO_GUIA * guia
        return (probs * pesos[:, None]).sum(0) / pesos.sum()

    def vector(self, texto):
        """Significado del texto. El modelo solo lee unas 100 palabras: si hay más, se promedian por trozos."""
        palabras = texto.split()
        if len(palabras) <= 90:
            return _unir(self.sem.encode(texto))
        trozos = [" ".join(palabras[i:i + 90]) for i in range(0, len(palabras), 90)]
        return _unir(self.sem.encode(repartir(trozos, MAX_FRASES)).mean(0))

    def lineas(self, img):
        """(texto, x, y, alto, superficie) de cada línea. Las capturas muy largas se leen por trozos que se solapan."""
        if min(img.size) < 32:
            return []
        salida, alto_trozo = [], max(int(img.width * 1.7), 1000) if img.height > img.width * CAPTURA_LARGA else img.height
        solape = alto_trozo // 9
        cortes = range(0, max(img.height - solape, 1), alto_trozo - solape) if alto_trozo < img.height else [0]
        for y0 in cortes:
            trozo = img.crop((0, y0, img.width, min(y0 + alto_trozo, img.height)))
            res = self.ocr(np.asarray(trozo)[:, :, ::-1])
            if res.txts is None:
                continue
            # cada línea la aporta un solo trozo: el que la contiene entera
            desde = y0 + solape / 2 if y0 else 0
            hasta = y0 + alto_trozo - solape / 2 if y0 != cortes[-1] else img.height
            for t, s, c in zip(res.txts, res.scores, np.asarray(res.boxes, dtype=np.float32)):
                x, y, alto = float(c[0][0]), float(c[0][1]) + y0, float(c[3][1] - c[0][1])
                if s >= 0.6 and desde <= y + alto / 2 < hasta:
                    salida.append((t.strip(), x, y, alto, float(np.linalg.norm(c[1] - c[0]) * np.linalg.norm(c[3] - c[0]))))
        return salida

    def leer(self, img):
        """Texto de la imagen y qué parte de su superficie ocupa."""
        lineas = self.lineas(img)
        area = sum(s for *_, s in lineas) / (img.width * img.height)
        # la hora de la barra del móvil está arriba a la izquierda; la de un mensaje, a la derecha de su texto
        barra = [y + alto for t, x, y, alto, _ in lineas if HORA.match(t) and y < img.height * 0.06 and x < img.width * 0.2]
        mensajes, previa = [], None
        for t, x, y, alto, _ in lineas:
            if barra and y < max(barra):
                continue
            t = TELEFONO.sub("", t).strip()
            if not t or (RUIDO_CHAT.match(t) and not EMOTICONO.match(t)):
                continue
            # misma burbuja: justo debajo de la línea anterior y alineada con ella
            if previa and 0 < y - previa[1] < 1.5 * max(alto, previa[2]) and abs(x - previa[0]) < alto:
                mensajes[-1] += " " + t
            else:
                mensajes.append(t)
            previa = (x, y, alto)
        return "\n".join(mensajes), area

    def analizar_imagen(self, ruta):
        img = abrir(ruta)
        texto, area = self.leer(img)
        visual = _unir(self.clip.encode(img))
        con_texto = bool(len(re.findall(r"[^\W\d_]{2,}", texto)) >= 3 and area >= AREA_CAPTURA)
        if con_texto:
            emocion = self.emocion_texto(texto)
        else:
            z = self.prototipos @ visual * 100
            emocion = np.exp(z - z.max())
            emocion /= emocion.sum()
        return {"texto": texto, "con_texto": con_texto, "formato": identificar(ruta), "huella": hashlib.sha1(ruta.read_bytes()).hexdigest(),
                "emocion": [round(float(x), 4) for x in emocion],
                "sem": [round(float(x), 5) for x in (self.vector(texto) if con_texto else visual)]}

    # ---------- índice ----------
    def actualizar(self):
        """Analiza solo las imágenes nuevas o modificadas y olvida las borradas."""
        IMAGENES.mkdir(exist_ok=True)
        guardado = cargar_json(INDICE)
        previo = guardado.get("imagenes", {}) if guardado.get("version") == VERSION else {}
        with self.candado_manual:
            self.manual = {h: e for h, e in cargar_json(CORRECCIONES).items() if e in EMOCIONES}
        archivos = sorted(p for p in IMAGENES.rglob("*") if p.is_file() and p.name.lower() not in ("thumbs.db", "desktop.ini"))
        rutas = [p for p in archivos if p.suffix.lower() in EXTENSIONES or identificar(p)]
        admitidas = set(rutas)
        ignoradas = [p.name for p in archivos if p not in admitidas]
        self.estado = {"fase": "analizando", "hechas": 0, "total": len(rutas), "errores": [], "ignoradas": ignoradas}
        nuevo, lecturas = {}, cargar_json(LECTURAS)
        for ruta in rutas:
            clave = ruta.relative_to(IMAGENES).as_posix()
            try:
                info = ruta.stat()
                firma = [info.st_mtime_ns, info.st_size]
                ficha = previo.get(clave)
                if not ficha or ficha.get("firma") != firma:
                    with self.candado:
                        ficha = {"firma": firma, **self.analizar_imagen(ruta)}
                if not ficha.get("leida") and ficha["huella"] in lecturas:
                    ficha = self.con_lectura(ficha, lecturas[ficha["huella"]])
                nuevo[clave] = ficha
            except ImagenIlegible as e:
                self.estado["errores"].append(f"{clave} {e}")
            except Exception as e:  # un fallo con una imagen no debe frenar al resto
                traceback.print_exc()
                self.estado["errores"].append(f"{clave} dio un error interno ({type(e).__name__})")
            self.estado["hechas"] += 1
        guardar_json(INDICE, {"version": VERSION, "imagenes": nuevo})
        self.indice = nuevo
        self.soltar_lectores()
        self.estado["fase"] = "listo"

    # ---------- imágenes con Qwen ----------
    def con_lectura(self, ficha, lectura):
        with self.candado:
            sem = self.vector(lectura["descripcion"])
            if ficha["con_texto"]:  # de una captura cuentan tanto sus palabras como lo que significan
                sem = _unir(sem + self.vector(ficha["texto"]))
        return {**ficha, "leida": True, "descripcion": lectura["descripcion"],
                "emocion": [round(float(x), 4) for x in self.profundo.reparto(lectura)],
                "sem": [round(float(x), 5) for x in sem]}

    def pendientes(self):
        return sum(not f.get("leida") for f in self.indice.values())

    def sin_leer(self):
        """Imágenes que Qwen aún no ha visto; primero las que más dudas dejan al motor rápido."""
        return sorted((c for c, f in self.indice.items() if not f.get("leida")), key=lambda c: max(self.indice[c]["emocion"]))

    def leer_fotos(self):
        """Pide a Qwen que mire cada imagen pendiente. Guarda tras cada una: se puede detener y seguir otro día."""
        pendientes, lecturas, listo, falladas = self.sin_leer(), cargar_json(LECTURAS), False, 0
        self.parar_fotos.clear()
        self.fotos = {"leyendo": True, "hechas": 0, "total": len(pendientes), "aviso": None}
        try:
            for clave in pendientes:
                if self.parar_fotos.is_set():
                    break
                ficha = self.indice[clave]
                if ficha["huella"] not in lecturas:
                    with self.turno_profundo:  # turno por imagen: una búsqueda puede colarse entre dos
                        if not listo:
                            self.profundo.preparar()
                            listo = True
                        try:
                            lecturas[ficha["huella"]] = self.profundo.leer_imagen(IMAGENES / clave, ficha["texto"] if ficha["con_texto"] else None)
                        except (RespuestaMala, ImagenIlegible):
                            falladas += 1
                            continue
                    guardar_json(LECTURAS, lecturas)
                self.indice = {**self.indice, clave: self.con_lectura(ficha, lecturas[ficha["huella"]])}
                self.fotos["hechas"] += 1
                time.sleep(0.2)
            if falladas:
                self.fotos["aviso"] = f"Qwen no entendió {falladas} {'imágenes' if falladas > 1 else 'imagen'}. Puedes intentarlo otra vez."
        except SinQwen as e:
            self.fotos["aviso"] = f"No pude leer más imágenes. {e}"
        except Exception as e:
            traceback.print_exc()
            self.fotos["aviso"] = f"No pude leer más imágenes por un error interno ({type(e).__name__})."
        finally:
            self.fotos["leyendo"] = False
            guardar_json(INDICE, {"version": VERSION, "imagenes": self.indice})

    def corregir(self, clave, emocion):
        """Fija a mano la emoción de una imagen. Devuelve si la imagen y la emoción existen."""
        if clave not in self.indice or emocion not in EMOCIONES:
            return False
        with self.candado_manual:  # dos correcciones a la vez se pisarían al guardar
            self.manual = {**self.manual, self.indice[clave]["huella"]: emocion}
            guardar_json(CORRECCIONES, self.manual)
        return True

    # ---------- búsqueda ----------
    def preguntar_qwen(self, fragmentos):
        """Emociones según Qwen por fragmento, y un aviso si no pudo con todos."""
        if not self.turno_profundo.acquire(timeout=90):
            return {}, "Qwen está ocupado. He usado el motor rápido."
        hechas = {}
        try:
            self.saltar.clear()
            self.progreso = {"fase": "preparando", "hechas": 0, "total": len(fragmentos)}
            if any(f not in self.profundo.vistos for f in fragmentos):
                self.profundo.preparar()
            for i, frag in enumerate(fragmentos):
                if self.saltar.is_set():
                    return hechas, f"Análisis profundo detenido en {i} de {len(fragmentos)}. El resto usa el motor rápido."
                self.progreso = {"fase": "pensando", "hechas": i, "total": len(fragmentos)}
                try:
                    hechas[frag] = self.profundo.emocion(frag)
                except RespuestaMala:
                    continue
            malas = len(fragmentos) - len(hechas)
            return hechas, f"Qwen no entendió {malas} de {len(fragmentos)}; ahí he usado el motor rápido." if malas else None
        except SinQwen as e:
            return hechas, f"{e} He usado el motor rápido" + (" en el resto." if hechas else ".")
        finally:
            self.progreso = None
            self.turno_profundo.release()

    def en_tabla(self):
        """El índice en matrices. Se rehace solo cuando el índice cambia."""
        indice = self.indice
        if self.tabla is None or self.tabla["indice"] is not indice:
            unicas = {}
            for clave, ficha in indice.items():  # una imagen repetida en la carpeta sale una sola vez
                unicas.setdefault(ficha["huella"], clave)
            claves = list(unicas.values())
            fichas = [indice[c] for c in claves]
            palabras = np.array([f["con_texto"] or f.get("leida", False) for f in fichas], dtype=bool)
            self.tabla = {
                "indice": indice, "claves": claves, "palabras": palabras,
                "foto": np.array([not f["con_texto"] for f in fichas], dtype=bool),
                "emocion": np.array([f["emocion"] for f in fichas], dtype=np.float32),
                "sem": np.array([f["sem"] for f, p in zip(fichas, palabras) if p], dtype=np.float32),
                "visual": np.array([f["sem"] for f, p in zip(fichas, palabras) if not p], dtype=np.float32)}
        return self.tabla

    def buscar(self, texto, cantidad=6, modo="todo", peso_emocion=0.7, fija=None, profundo=False):
        """Las mejores imágenes para cada fragmento del texto, y un aviso si algo no salió como se pidió."""
        fragmentos = fragmentar(texto) if modo == "partes" else en_estrofas(texto) if modo == "estrofas" else [texto.strip()]
        tabla, manual, usadas, salida = self.en_tabla(), self.manual, {}, []
        indice, claves, con_palabras, es_foto = tabla["indice"], tabla["claves"], tabla["palabras"], tabla["foto"]
        if not claves:
            return [], None
        avisos = []
        if len(fragmentos) > MAX_PARTES:
            avisos.append(f"El texto tiene {len(fragmentos)} partes; muestro las primeras {MAX_PARTES}.")
            fragmentos = fragmentos[:MAX_PARTES]
        matriz = tabla["emocion"].copy()
        for i, clave in enumerate(claves):
            corregida = manual.get(indice[clave]["huella"])
            if corregida:
                matriz[i] = np.eye(len(EMOCIONES))[EMOCIONES.index(corregida)]
        de_qwen = {}
        if profundo and fija not in EMOCIONES:
            de_qwen, aviso = self.preguntar_qwen(list(dict.fromkeys(fragmentos)))
            avisos += [aviso] if aviso else []
        for frag in fragmentos:
            with self.candado:
                emocion = np.eye(len(EMOCIONES))[EMOCIONES.index(fija)] if fija in EMOCIONES else self.emocion_texto(frag)
                p_tema = np.zeros(len(claves), dtype=np.float32)
                if con_palabras.any():
                    p_tema[con_palabras] = np.clip(tabla["sem"] @ self.vector(frag), 0, 1)
                if not con_palabras.all():
                    p_tema[~con_palabras] = np.clip((tabla["visual"] @ _unir(self.clip_es.encode(frag)) - 0.18) / 0.14, 0, 1) * 0.6
            if frag in de_qwen:
                emocion = PESO_QWEN * de_qwen[frag] + (1 - PESO_QWEN) * emocion
            # 1 = mismo reparto de emociones, 0 = ninguna en común
            p_emocion = np.sqrt(matriz * emocion).sum(1) ** 2
            # el tema puntúa más alto entre textos que contra una foto: se igualan las medias de ambos tipos
            if es_foto.any() and not es_foto.all():
                p_tema[es_foto] += p_tema[~es_foto].mean() - p_tema[es_foto].mean()
            puntos = peso_emocion * p_emocion + (1 - peso_emocion) * p_tema
            # en un guion, repetir imagen resta para que haya variedad
            repetidas = np.zeros(len(claves))
            for i, veces in usadas.items():
                repetidas[i] = 0.25 * veces
            orden = np.argsort(repetidas - puntos, kind="stable")[:cantidad]
            usadas[orden[0]] = usadas.get(orden[0], 0) + 1
            salida.append({
                "fragmento": frag,
                "emocion": dict(zip(EMOCIONES, (round(float(x), 3) for x in emocion))),
                "imagenes": [self.resultado(claves[i], indice[claves[i]], puntos[i], matriz[i]) for i in orden]})
        return salida, " ".join(avisos) or None

    @staticmethod
    def resultado(clave, ficha, puntos, emocion):
        nombre = Path(clave)
        return {"id": clave, "puntos": round(float(puntos), 3), "emocion": EMOCIONES[int(emocion.argmax())],
                "nombre": nombre.name if ficha["formato"] in DIRECTOS else nombre.stem + ".jpg",
                "texto": ficha["texto"] if ficha["con_texto"] else ficha.get("descripcion", "")}
