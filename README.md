# Texto a Imagen (Beta)

Escribes un texto y el programa elige, de tu carpeta de imágenes, las que mejor encajan con su emoción y su tema. Está pensado para capturas de chats, aunque también admite fotos. Todo ocurre en tu PC: ni los textos ni las imágenes salen de él.

> [!IMPORTANT]
> **Qwen no viene incluido.** El programa funciona sin él, pero para usar **Análisis profundo** y **Leer imágenes con Qwen** tienes que instalar tú LM Studio y descargar el modelo (unos 3,4 GB, gratis). Si pulsas una de esas opciones sin tenerlo, se abre una guía con los pasos. También están más abajo, en [Instalar Qwen](#instalar-qwen-opcional).

## Con Qwen o sin él

| | Sin Qwen | Con Qwen |
|---|---|---|
| Reconoce la emoción del texto | 9 de 24 | **23 de 24** |
| La primera imagen es adecuada | 11 de 24 | **22 de 24** |
| Imágenes adecuadas entre las 3 primeras | 37 de 72 | **64 de 72** |
| Entiende la emoción de una foto | 14 de 24 | **22 de 24** |
| Imagen adecuada para cada estrofa | 3 de 6 | **5 de 6** |
| Tiempo por texto | **0,2 segundos** | entre 6 y 11 segundos |
| Tiempo por imagen nueva | **1 o 2 segundos** | unos 25 más, una sola vez |
| Memoria | **2,2 GB** | 2,2 GB + 3,4 GB mientras se usa |
| Disco | **unos 3,5 GB** | 3,4 GB más, y LM Studio |
| Qué hay que instalar | Solo el programa | También LM Studio y Qwen3.5-4B |

**Sin Qwen** va bien si el texto dice la emoción («estoy furioso»). **Con Qwen** entiende también la que solo se sugiere («guardó su taza y no volvió a usarla»). A los dos les cuesta la ironía.

Los aciertos salen de 24 poemas y relatos cortos en tercera persona, difíciles a propósito, con 40 capturas inventadas y 24 fotos. Puedes repetir la prueba con `pruebas\evaluar.py`. Se midió con la copia de Qwen que recomienda esta guía (`qwen/qwen3.5-4b`, `Q4_K_M`); con otra puede variar un poco. Los tiempos son orientativos y dependen de tu PC.

## Instalar
Hace falta Windows y [Python 3.11](https://www.python.org/downloads/release/python-3119/).

1. Descarga el proyecto y abre una consola en su carpeta.
2. Escribe:

       py -3.11 -m venv .venv
       .venv\Scripts\python -m pip install -r requirements.txt

3. Doble clic en `Iniciar.bat`. La primera vez descarga sus modelos (unos 2 GB); después ya no necesita internet.

## Usar
1. Doble clic en `Iniciar.bat`. Se abre una página en el navegador; tarda unos segundos en cargar.
2. Copia tus imágenes en `imagenes/` (botón **Abrir carpeta de imágenes**) y pulsa **Actualizar base**. Solo se analizan las nuevas.
3. Escribe, abre o arrastra un `.txt` y pulsa **Buscar imágenes** (Ctrl+Enter).
4. Cierra la ventana negra para terminar.

¿Aún no tienes imágenes? Copia en `imagenes/` algunas de `pruebas/base/capturas`, que son chats inventados.

| Control | Para qué sirve |
|---|---|
| Elegir imágenes para | Todo el texto, cada frase, o cada estrofa o párrafo (separa las estrofas con una línea en blanco) |
| Emoción del texto | Fijarla a mano si el programa no acierta |
| Qué importa más | Hacia «Tema» cuenta de qué habla; hacia «Emoción», cómo se siente |
| Análisis profundo | Usa Qwen para las emociones que no se dicen abiertamente |
| Menú bajo cada imagen | Corregir la emoción de esa imagen; se recuerda aunque le cambies el nombre |

Las emociones son alegría, tristeza, enojo, angustia, sorpresa, asco y neutral.

## Instalar Qwen (opcional)
Qwen es una IA gratuita que se ejecuta en tu PC, dentro de LM Studio. Se instala una sola vez.

1. **Instala LM Studio** desde [lmstudio.ai/download](https://lmstudio.ai/download) y ábrelo una vez.
2. **Descarga el modelo.** En LM Studio, abre el buscador de modelos, escribe `qwen3.5-4b`, elige el de [qwen/qwen3.5-4b](https://lmstudio.ai/models/qwen/qwen3.5-4b) y pulsa descargar. Si prefieres la consola: `lms get qwen/qwen3.5-4b`.
3. **Conéctalo.** En el programa, pulsa **Cómo instalar Qwen** y luego **Comprobar conexión**. Verás qué pasos están hechos y cuál falta.

No hay que configurar nada más: el programa arranca LM Studio y carga el modelo cuando lo necesita.

- **Textos:** marca **Análisis profundo**. La primera búsqueda tarda más, porque carga el modelo. **Terminar sin esperar** usa el motor rápido en lo que falte.
- **Imágenes:** pulsa **Leer imágenes con Qwen**. Puedes detenerlo y seguir otro día.
- **Memoria:** el modelo se libera tras 10 minutos sin uso. El servidor de LM Studio queda encendido; para apagarlo: `lms server stop`.
- **Si usas otra copia de Qwen3.5-4B** y no puede ver imágenes, le falta un archivo que empieza por `mmproj`.
- **Es el modelo público**, sin entrenamiento propio. Las instrucciones que recibe están al principio de `profundo.py`; ahí también puedes cambiar `MODELO`.

## Imágenes admitidas
JPG, PNG, HEIC de iPhone, WEBP, AVIF, GIF, TIFF, BMP, JFIF, JPEG 2000, PSD, ICO y otras. Se reconocen por su contenido, así que da igual si la extensión está mal. Valen las subcarpetas y las capturas de desplazamiento muy largas.

No admite RAW de cámara, SVG, PDF, vídeo ni imágenes de más de 178 megapíxeles. Si hay alguna así, o dañada, la ventana dice cuál es.

## Si algo falla
- **«Otro programa está usando el puerto 8765»:** ciérralo, o cambia `PUERTO` en `app.py`.
- **La base no se prepara:** pulsa **Actualizar base** para reintentar. El detalle del error sale en la ventana negra.
- **Elige mal:** prueba con Qwen y ten al menos 8 o 10 imágenes de emociones distintas; con muy pocas saldrán siempre las mismas.
- **Qwen no responde:** abre LM Studio, actualízalo a la última versión y pulsa **Comprobar conexión**. Mientras tanto, el programa sigue con el motor rápido.
- **Un archivo `.danado`:** el programa apartó un archivo de datos ilegible y empezó otro.

## Archivos
| Archivo | Qué es |
|---|---|
| `app.py`, `web/index.html` | La ventana y su servidor local |
| `motor.py` | Lectura del texto de las imágenes, emoción y búsqueda |
| `profundo.py` | Conexión con Qwen |
| `formatos.py` | Abre cualquier formato de imagen |
| `pruebas/` | La prueba de la tabla: `.venv\Scripts\python pruebas\evaluar.py`, con `--sin-qwen` o `--profundo` |

El programa crea otros tres al usarlo:

| Archivo | Qué guarda |
|---|---|
| `indice.json` | El análisis de tus imágenes; se regenera solo |
| `fotos_qwen.json` | Lo que Qwen leyó de tus imágenes. No lo borres o habrá que repetirlo |
| `correcciones.json` | Las emociones que corregiste a mano |

Para mejorar el motor rápido, añade frases típicas a `GUIA`, en `motor.py`, y sube `VERSION` para releer la base.

## Privacidad y seguridad
- El servidor solo atiende a tu PC y rechaza peticiones de otras páginas web abiertas en el navegador.
- `imagenes/`, `textos/` y los tres archivos anteriores pueden contener conversaciones privadas. El `.gitignore` ya los deja fuera de Git; no los compartas.

## Licencias de terceros
- **Modelo de emociones** (`pysentimiento/robertuito-emotion-analysis`): pensado para uso no comercial; revisa su licencia antes de vender algo con él.
- **Qwen3.5-4B:** Apache 2.0.
- **Fotos de `pruebas/base/fotos`:** de Wikimedia Commons, reducidas de tamaño. Autor, licencia y enlace de cada una en `pruebas/fotos_etiquetas.json`.
