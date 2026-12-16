from datetime import date, datetime
import os
import re
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types

TZ_MEXICO = ZoneInfo("America/Mexico_City")
MODELO_DEFAULT = "gemini-3.5-flash-lite"

_MESES_ES = {
    "enero": 1, "ene": 1,
    "febrero": 2, "feb": 2,
    "marzo": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "mayo": 5, "may": 5,
    "junio": 6, "jun": 6,
    "julio": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "sep": 9, "set": 9,
    "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11,
    "diciembre": 12, "dic": 12,
}


def crear_cliente_genai() -> genai.Client:
    """Usa GEMINI_API_KEY si existe (pruebas en Colab / GitHub Actions) o Vertex AI en Cloud Run."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        return genai.Client(api_key=api_key)

    project_id = os.environ["GCP_PROJECT"]
    location = os.environ.get("GCP_REGION", "us-central1")
    return genai.Client(vertexai=True, project=project_id, location=location)


def _ahora_mexico() -> datetime:
    return datetime.now(TZ_MEXICO)


def _resolver_fecha_candidata(dia: int, mes: int, anio: int | None, referencia: date) -> date | None:
    if mes < 1 or mes > 12 or dia < 1 or dia > 31:
        return None
    if anio is not None:
        if anio < 100:
            anio += 2000
        try:
            return date(anio, mes, dia)
        except ValueError:
            return None

    # Sin año explícito: elige entre año anterior, actual o siguiente el más cercano a `referencia`
    # (evita que "30 de noviembre" evaluado en diciembre salte a noviembre del próximo año).
    candidatos: list[date] = []
    for candidato_anio in (referencia.year - 1, referencia.year, referencia.year + 1):
        try:
            candidatos.append(date(candidato_anio, mes, dia))
        except ValueError:
            continue
    if not candidatos:
        return None
    return min(candidatos, key=lambda d: abs((d - referencia).days))


def extraer_fechas_limite(texto: str, fecha_referencia: date) -> list[date]:
    """
    Extrae fechas explícitas en un bloque o línea de texto.
    Soporta expresiones relativas ('hoy', 'mañana'), formatos numéricos (dd/mm, dd/mm/aaaa)
    y listas/rangos de días en español ('16, 17 y 18 de diciembre', '7 al 9 de diciembre', '30 Nov').
    Devuelve fechas únicas ordenadas.
    """
    if not texto:
        return []

    fechas: list[date] = []
    t_lower = texto.lower()

    # Palabras clave relativas
    if re.search(
        r"\b(entrega|vence|vencimiento|l[ií]mite|fecha|para)\b[^\n]{0,35}\bhoy\b|\bhoy\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b",
        t_lower,
    ):
        fechas.append(fecha_referencia)
    if re.search(
        r"\b(entrega|vence|vencimiento|l[ií]mite|fecha|para)\b[^\n]{0,35}\bma[ñn]ana\b|\bma[ñn]ana\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b|🔴\s*ma[ñn]ana",
        t_lower,
    ):
        fechas.append(date.fromordinal(fecha_referencia.toordinal() + 1))

    # Fechas numéricas dd/mm o dd/mm/aaaa (o con '-')
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", texto):
        dia = int(m.group(1))
        mes = int(m.group(2))
        anio = int(m.group(3)) if m.group(3) else None
        d = _resolver_fecha_candidata(dia, mes, anio, fecha_referencia)
        if d and d not in fechas:
            fechas.append(d)

    # Fechas en español individuales o múltiples: "16, 17 y 18 de diciembre", "30 Nov", "17 al 21 de marzo de 2027"
    patron_mes = "|".join(sorted(_MESES_ES.keys(), key=len, reverse=True))
    patron_espanol = (
        rf"\b((?:\d{{1,2}}(?:\s*(?:,|y|al|a|-|del)\s*)?)+)\s*(?:de\s+)?({patron_mes})\b"
        rf"(?:\s*(?:de\s+|del\s+)?(\d{{2,4}}))?"
    )
    for m in re.finditer(patron_espanol, t_lower):
        bloque_dias = m.group(1)
        mes = _MESES_ES[m.group(2)]
        anio = int(m.group(3)) if m.group(3) else None
        for d_str in re.findall(r"\d{1,2}", bloque_dias):
            d = _resolver_fecha_candidata(int(d_str), mes, anio, fecha_referencia)
            if d and d not in fechas:
                fechas.append(d)

    fechas.sort()
    return fechas


def es_bloque_vigente(bloque: str, fecha_hoy: date) -> bool:
    """
    Determina si un bloque crudo del portal sigue vigente en `fecha_hoy`:
    - Conserva detalles de mensajes recientes o bloques con referencias relativas ('próxima semana')
      para que Gemini calcule la fecha de entrega real respecto a la fecha de envío.
    - Si tiene fechas explícitas y todas son anteriores a `fecha_hoy`, lo descarta.
    """
    if re.search(
        r"DETALLE MENSAJE \(ID|"
        r"\bpr[oó]xim[oa]s?\s+(semana|lunes|martes|mi[eé]rcoles|jueves|viernes)\b|"
        r"\bsiguiente\s+semana\b",
        bloque,
        flags=re.IGNORECASE,
    ):
        return True

    fechas = extraer_fechas_limite(bloque, fecha_hoy)
    if not fechas:
        return True
    return fechas[-1] >= fecha_hoy


def filtrar_secciones_vigentes(secciones: list[str], fecha_hoy: date) -> list[str]:
    """Filtra bloques vencidos dentro de cada sección conservando encabezados y bloques vigentes."""
    secciones_filtradas: list[str] = []
    for seccion in secciones:
        bloques = [b.strip() for b in re.split(r"\n\s*\n+", seccion) if b.strip()]
        if not bloques:
            continue

        encabezado = bloques[0] if bloques[0].startswith("===") else None
        cuerpo = bloques[1:] if encabezado else bloques

        vigentes = [b for b in cuerpo if es_bloque_vigente(b, fecha_hoy)]
        if encabezado and vigentes:
            secciones_filtradas.append("\n\n".join([encabezado, *vigentes]))
        elif not encabezado and vigentes:
            secciones_filtradas.append("\n\n".join(vigentes))

    return secciones_filtradas


def _es_linea_resumen_vencida(linea: str, fecha_hoy: date) -> bool:
    """
    Candado determinista sobre cada línea generada por Gemini:
    Devuelve True si la viñeta corresponde a una actividad/evento/tarea ya vencida antes de `fecha_hoy`.
    """
    limpia = linea.strip()
    if not limpia or not re.match(r"^[-•*]\s+", limpia):
        return False

    # No tocar líneas de estado sin novedades ("• *Alonso*: Sin tareas pendientes." o "No hay nada nuevo que avisar.")
    if re.search(
        r"\bsin\s+(tareas|pendientes|novedades)\b|\bno\s+hay\s+nada\s+nuevo\b",
        limpia,
        flags=re.IGNORECASE,
    ):
        return False

    # 1. Etiquetas explícitas de evento vencido o pasado que el modelo llegue a colar
    if re.search(
        r"\((evento\s+pasado|vencid[oa]|finalizad[oa]|concluid[oa])\)",
        limpia,
        flags=re.IGNORECASE,
    ):
        return True

    # 2. Si la línea menciona fechas explícitas y la fecha MÁS RECIENTE es anterior a hoy -> vencida
    fechas = extraer_fechas_limite(limpia, fecha_hoy)
    if fechas and fechas[-1] < fecha_hoy:
        return True

    return False


def limpiar_lineas_vencidas_resumen(texto_resumen: str, fecha_hoy: date) -> str:
    """
    Elimina del resumen final cualquier viñeta cuya fecha sea anterior a `fecha_hoy`
    o que haya sido etiquetada como pasada/vencida. Si una sección queda vacía tras
    limpiar, inserta un aviso explícito de que no hay nada nuevo que avisar.
    """
    if not texto_resumen:
        return "*📢 Avisos y Circulares*\n- No hay nada nuevo que avisar."

    lineas_filtradas: list[str] = []
    for linea in texto_resumen.splitlines():
        if _es_linea_resumen_vencida(linea, fecha_hoy):
            continue
        lineas_filtradas.append(linea)

    resultado = "\n".join(lineas_filtradas)

    # Si Avisos y Circulares quedó sin viñetas, avisa explícitamente que no hay nada nuevo
    patron_avisos_vacios = r"(\*📢\s*Avisos y Circulares\*)\s*(?=\n\*📚|\n\*⚡|\Z)"
    if re.search(patron_avisos_vacios, resultado):
        resultado = re.sub(
            patron_avisos_vacios,
            r"\1\n- No hay nada nuevo que avisar.",
            resultado,
        )

    # Si Mañana temprano quedó sin viñetas, avisa explícitamente que no hay nada nuevo
    patron_manana_vacio = r"(\*⚡\s*Mañana temprano\*)\s*(?=\n\*|\Z)"
    if re.search(patron_manana_vacio, resultado):
        resultado = re.sub(
            patron_manana_vacio,
            r"\1\n- No hay nada nuevo que avisar.",
            resultado,
        )

    resultado = re.sub(r"\n{3,}", "\n\n", resultado)
    return resultado.strip()


def resumir_con_gemini(
    datos_portal: dict, modelo: str = MODELO_DEFAULT
) -> str:
    """Genera resumen familiar filtrado estrictamente desde `fecha_hoy` en adelante."""
    client = crear_cliente_genai()
    ahora = _ahora_mexico()
    hoy_str = ahora.strftime("%d/%m/%Y")
    hora_str = ahora.strftime("%I:%M %p").lstrip("0")
    fecha_hoy = ahora.date()

    secciones_generales = filtrar_secciones_vigentes(
        datos_portal.get("general", {}).get("secciones", []),
        fecha_hoy,
    )

    contenidos = [
        f"Fecha y hora actual en México (HOY): {hoy_str} ({hora_str}).\n"
        f"FILTRO ESTRICTO DE FECHA: Solo debes reportar actividades, pagos, avisos y tareas con fecha "
        f"IGUAL O POSTERIOR a {hoy_str} (del {hoy_str} en adelante). "
        f"Todo lo que tenga fecha anterior a {hoy_str} (noviembre o días pasados de diciembre) IGNÓRALO POR COMPLETO.\n"
        "LECTURA DE IMÁGENES EN PORTADA: Lee con lupa todo el texto dentro de cada imagen/flyer, especialmente "
        "la parte inferior de los carteles donde vienen 'FECHAS DE PAGO' o fechas del evento (por ejemplo, en "
        "'SERVICIO DE COMEDOR ENERO' incluye las fechas exactas de pago que aparecen abajo del plato).\n"
        "TAREAS EN MENSAJES: Revisa la sección 'CUERPO COMPLETO DE MENSAJES RECIENTES'; cuando un profesor pida "
        "un proyecto, exposición o tarea vigente, inclúyelo completo en la sección del alumno correspondiente."
    ]

    contenidos.append(
        "\n\n==================== AVISOS Y MENSAJES GENERALES (COMUNES A LA FAMILIA) ====================\n"
        + "\n".join(secciones_generales)
    )
    for img_bytes in datos_portal.get("general", {}).get("capturas", []):
        contenidos.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

    for d in datos_portal.get("hijos", []):
        secciones_hijo = filtrar_secciones_vigentes(d.get("secciones", []), fecha_hoy)
        contenidos.append(
            f"\n\n==================== ALUMNO: {d['nombre']} ====================\n"
            + "\n".join(secciones_hijo)
        )
        for img_bytes in d.get("capturas", []):
            contenidos.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

    instrucciones = (
        "Eres un asistente familiar directo y ordenado para Rodrigo y Doreli. "
        f"HOY es {hoy_str}. Redacta el reporte diario en español con lectura ultra rápida:\n\n"
        "*📢 Avisos y Circulares*\n"
        f"- Incluye ÚNICAMENTE avisos y circulares vigentes del {hoy_str} en adelante. "
        "Escribe siempre las fechas exactas (ej. fechas de pago o del evento) leídas dentro de los flyers/imágenes. "
        "NO listes cumpleaños de otros alumnos del colegio (salvo que alguno sea de Alonso, Nicolás, Ellis o Dominic). "
        f"OMITE cualquier aviso con fecha anterior a {hoy_str}. "
        "Si no hay avisos vigentes, escribe exactamente: No hay nada nuevo que avisar.\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "Para cada alumno (Alonso, Nicolás, Ellis, Dominic):\n"
        "• *<Nombre>*: lista cada tarea, proyecto, exposición o examen VIGENTE (del día de hoy en adelante), "
        "incluyendo proyectos o tareas enviados por profesores dentro de Mensajes. "
        "Formato compacto: *Materia o Proyecto* — qué hacer, detalles clave (presentación, parejas, rúbrica, "
        "páginas, medio de entrega) y fecha de entrega/exposición (si es mañana usa 🔴 MAÑANA). "
        "Si no tiene nada vigente, escribe: Sin tareas pendientes.\n\n"
        "*⚡ Mañana temprano*\n"
        "- Viñetas breves con pagos vigentes próximos (ej. comedor), entregas, materiales o firmas. "
        "Si no hay nada nuevo que avisar para mañana temprano, escribe exactamente: No hay nada nuevo que avisar.\n\n"
        "Reglas de formato: usa *negrita* con un solo asterisco pegado a las palabras, sin tablas ni texto de relleno."
    )

    modelos_a_probar = (
        [modelo]
        if modelo == MODELO_DEFAULT
        else [modelo, MODELO_DEFAULT]
    )
    ultimo_error = None
    texto_respuesta = ""
    for m in modelos_a_probar:
        try:
            response = client.models.generate_content(
                model=m,
                contents=contenidos,
                config=types.GenerateContentConfig(
                    system_instruction=instrucciones,
                    temperature=0.1,
                ),
            )
            texto_respuesta = response.text or ""
            break
        except Exception as exc:
            ultimo_error = exc

    if not texto_respuesta and ultimo_error:
        raise ultimo_error

    return limpiar_lineas_vencidas_resumen(texto_respuesta, fecha_hoy)