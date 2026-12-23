"""Prueba aparte: poemas y relatos en tercera persona contra capturas y fotos.

Uso (desde la carpeta del proyecto):
    .venv\\Scripts\\python pruebas\\evaluar.py              motor rápido
    .venv\\Scripts\\python pruebas\\evaluar.py --sin-qwen   como en un PC sin Qwen: tampoco usa lo que leyó de las imágenes
    .venv\\Scripts\\python pruebas\\evaluar.py --profundo   también con Qwen (LM Studio)
    .venv\\Scripts\\python pruebas\\evaluar.py --fotos      solo lee con Qwen las fotos pendientes (~20 s cada una)

Usa su propia base (pruebas/base) y su propio índice: no toca tus imágenes ni tus correcciones.
"""
import html
import json
import sys
import time
from pathlib import Path

AQUI = Path(__file__).parent
sys.path.insert(0, str(AQUI.parent))
import motor  # noqa: E402

motor.IMAGENES = AQUI / "base"
SIN_QWEN = "--sin-qwen" in sys.argv
APARTE = "_sin_qwen" if SIN_QWEN else ""
motor.INDICE = AQUI / f"indice_prueba{APARTE}.json"
motor.LECTURAS = AQUI / f"fotos_qwen_prueba{APARTE}.json"  # con --sin-qwen no existe
motor.CORRECCIONES = AQUI / "correcciones_prueba.json"  # no existe: sin correcciones manuales

DATOS = json.loads((AQUI / "textos_prueba.json").read_text("utf-8"))
FOTOS = json.loads((AQUI / "fotos_etiquetas.json").read_text("utf-8"))


def validas_imagen(clave):
    if clave in FOTOS:
        return set(FOTOS[clave]["validas"])
    return {clave.split("_")[1]}  # capturas/ejemplo_<emoción>_NN.png


def principal(emocion):
    return max(emocion, key=emocion.get)


def evaluar(m, texto, validas, profundo):
    """Las 3 mejores en general y la mejor foto, con sus aciertos."""
    grupo = m.buscar(texto, len(m.indice), profundo=profundo)[0][0]
    todas = grupo["imagenes"]
    tres = [dict(i, bien=bool(validas_imagen(i["id"]) & validas)) for i in todas[:3]]
    foto = next(dict(i, bien=bool(validas_imagen(i["id"]) & validas)) for i in todas if i["id"].startswith("fotos/"))
    return {"emocion": grupo["emocion"], "detecta": principal(grupo["emocion"]) in validas, "tres": tres, "foto": foto}


def tarjeta(i):
    marca = "bien" if i["bien"] else "mal"
    return (f'<figure class="{marca}"><img src="base/{html.escape(i["id"])}" loading="lazy">'
            f'<figcaption>{"✓" if i["bien"] else "✗"} {html.escape(i["id"].split("/")[-1])} · {round(i["puntos"] * 100)}%</figcaption></figure>')


def main():
    modos = ["rápido"] + (["profundo"] if "--profundo" in sys.argv and not SIN_QWEN else [])
    m = motor.Motor()
    m.cargar()
    m.actualizar()
    if m.estado["errores"]:
        print("No se pudieron leer:", m.estado["errores"])
    if "--fotos" in sys.argv:
        m.leer_fotos()
        print(m.fotos)
        return
    fotos_bien = sum(motor.EMOCIONES[max(range(7), key=m.indice[c]["emocion"].__getitem__)] in e["validas"] for c, e in FOTOS.items())
    print(f"fotos con la emoción bien leída: {fotos_bien}/{len(FOTOS)} · sin leer por Qwen: {len(m.sin_leer())}")
    filas, resumen = [], {}
    for modo in modos:
        cuenta = resumen.setdefault(modo, {"detecta": 0, "primera": 0, "top3": 0, "fotos_en_top3": 0, "foto_bien": 0, "n": 0})
        m.buscar("Texto para calentar.", profundo=modo == "profundo")  # la carga de los modelos no cuenta en el tiempo
        inicio = time.time()
        for t in DATOS["textos"]:
            r = evaluar(m, t["texto"], set(t["validas"]), modo == "profundo")
            cuenta["n"] += 1
            cuenta["detecta"] += r["detecta"]
            cuenta["primera"] += r["tres"][0]["bien"]
            cuenta["top3"] += sum(i["bien"] for i in r["tres"])
            cuenta["fotos_en_top3"] += sum(i["id"].startswith("fotos/") for i in r["tres"])
            cuenta["foto_bien"] += r["foto"]["bien"]
            filas.append((modo, t, r))
            print(f'[{modo}] {t["id"]:15} espera {"/".join(t["validas"]):17} detecta {principal(r["emocion"]):9} '
                  f'| {" ".join("✓" if i["bien"] else "✗" for i in r["tres"])} | mejor foto {"✓" if r["foto"]["bien"] else "✗"} {r["foto"]["id"]}')

        cuenta["segundos"] = (time.time() - inicio) / cuenta["n"]

    # guiones: «Cada frase» frente a «Cada estrofa»
    guiones = []
    for modo in modos:
        for g in DATOS["guiones"]:
            completo = "\n\n".join(e["texto"] for e in g["estrofas"])
            fila = [modo, g["id"]]
            for division in ("partes", "estrofas"):
                grupos = m.buscar(completo, 1, modo=division, profundo=modo == "profundo")[0]
                bien = sum(bool(validas_imagen(f["imagenes"][0]["id"]) & set(next(e for e in g["estrofas"] if f["fragmento"] in e["texto"])["validas"]))
                           for f in grupos)
                fila.append(f"{bien}/{len(grupos)}")
            guiones.append(fila)
            print(f"[guion] {modo} {g['id']}: cada frase {fila[2]} · cada estrofa {fila[3]}")

    for modo, c in resumen.items():
        print(f'\n{modo}: emoción detectada {c["detecta"]}/{c["n"]} · primera imagen bien {c["primera"]}/{c["n"]} · '
              f'top 3 bien {c["top3"]}/{3 * c["n"]} · fotos dentro del top 3 {c["fotos_en_top3"]}/{3 * c["n"]} · '
              f'mejor foto bien {c["foto_bien"]}/{c["n"]} · {c["segundos"]:.1f} s por texto')
    escribir_informe(filas, resumen, guiones)


def escribir_informe(filas, resumen, guiones):
    partes = ["""<!DOCTYPE html><html lang="es"><meta charset="utf-8"><title>Prueba: poemas y tercera persona</title><style>
body{font:15px/1.5 "Segoe UI",sans-serif;margin:24px;color:#1d2327;background:#f6f6f3}table{border-collapse:collapse;margin-bottom:24px}
td,th{padding:4px 10px;border-bottom:1px solid #d9dcd8;text-align:left}section{background:#fff;border:1px solid #d9dcd8;border-radius:8px;padding:14px;margin-bottom:14px}
pre{white-space:pre-wrap;font:inherit;margin:0 0 6px}.fila{display:flex;gap:10px;flex-wrap:wrap}figure{margin:0;width:200px}
figure img{width:200px;height:150px;object-fit:cover;border-radius:6px;border:3px solid}figure.bien img{border-color:#3d8b3d}figure.mal img{border-color:#c8402f}
figcaption{font-size:12px}.dato{color:#5f6a71;font-size:13px}</style><h1>Poemas y relatos en tercera persona</h1>
<p>Borde verde: imagen adecuada a la emoción esperada. Rojo: no. La última imagen de cada fila es la mejor foto (no captura).</p><table><tr><th>Modo</th><th>Emoción detectada</th><th>Primera imagen</th><th>Top 3</th><th>Fotos en top 3</th><th>Mejor foto</th></tr>"""]
    for modo, c in resumen.items():
        partes.append(f'<tr><td>{modo}</td><td>{c["detecta"]}/{c["n"]}</td><td>{c["primera"]}/{c["n"]}</td><td>{c["top3"]}/{3 * c["n"]}</td>'
                      f'<td>{c["fotos_en_top3"]}/{3 * c["n"]}</td><td>{c["foto_bien"]}/{c["n"]}</td></tr>')
    partes.append("</table><h2>Guiones con varias estrofas</h2><table><tr><th>Modo</th><th>Guion</th><th>Cada frase</th><th>Cada estrofa</th></tr>")
    for fila in guiones:
        partes.append("<tr>" + "".join(f"<td>{x}</td>" for x in fila) + "</tr>")
    partes.append("</table>")
    for modo, t, r in filas:
        emo = ", ".join(f"{k} {round(v * 100)}%" for k, v in sorted(r["emocion"].items(), key=lambda x: -x[1]) if v >= 0.1)
        partes.append(f'<section><pre>{html.escape(t["texto"])}</pre><div class="dato">{modo} · {t["id"]} · espera {"/".join(t["validas"])} · detecta {emo}</div>'
                      f'<div class="fila">{"".join(map(tarjeta, r["tres"]))}{tarjeta(r["foto"])}</div></section>')
    (AQUI / f"resultados{APARTE}.html").write_text("".join(partes), "utf-8")
    print("\nInforme:", AQUI / f"resultados{APARTE}.html")


if __name__ == "__main__":
    main()
