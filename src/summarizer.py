from datetime import date, datetime
import os
import re
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types

TZ_MEXICO = ZoneInfo("America/Mexico_City")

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

    # Sin año explícito: prioriza el año de referencia y, si ya pasó hace más de 6 meses, prueba el siguiente
    for candidato_anio in (referencia.year, referencia.year + 1):
        try:
            d = date(candidato_anio, mes, dia)
            if candidato_anio == referencia.year and (referencia - d).days > 180:
                continue
            return d
        except ValueError:
            continue
    return None


def extraer_fechas_limite(texto: str, fecha_referencia: date) -> list[date]:
    """
    Extrae fechas explícitas asociadas a entrega/vencimiento/límite o eventos en un bloque de texto.
    Soporta expresiones relativas ('hoy', 'mañana'), formatos numéricos (dd/mm, dd/mm/aaaa)
    y listas de días en español ('16, 17 y 18 de diciembre', '7, 8 y 9 de diciembre', '12 dic 2026').
    Devuelve fechas únicas ordenadas.
    """
    if not texto:
        return []

    fechas: list[date] = []
    t_lower = texto.lower()

    # Palabras clave relativas
    if re.search(
        r"\b(entrega|vence|vencimiento|l[ií]mite|fecha)\b[^\n]{0,35}\bhoy\b|\bhoy\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b",
        t_lower,
    ):
        fechas.append(fecha_referencia)
    if re.search(
        r"\b(entrega|vence|vencimiento|l[ií]mite|fecha)\b[^\n]{0,35}\bma[ñn]ana\b|\bma[ñn]ana\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b",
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

    # Fechas en español individuales o múltiples: "16, 17 y 18 de diciembre", "12 dic 2026", "7 al 9 de diciembre"
    patron_mes = "|".join(sorted(_MESES_ES.keys(), key=len, reverse=True))
    patron_espanol = rf"\b((?:\d{{1,2}}(?:\s*(?:,|y|al|a|-)\s*)?)+)\s+(?:de\s+)?({patron_mes})(?:\s+(?:de\s+|del\s+)?(\d{{2,4}}))?\b"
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
    Determina si un bloque (tarea, aviso o mensaje) sigue vigente en `fecha_hoy`:
    - Si contiene referencias temporales relativas ('próxima semana', 'siguiente semana',
      'próximo lunes/martes...') o es un cuerpo completo de mensaje reciente (cuya única
      fecha explícita suele ser el encabezado de envío como '09/Dic 14:26'), se conserva
      (`True`) para que Gemini evalúe la vigencia real a partir del contexto completo.
    - En tareas/avisos con fechas explícitas de entrega o evento, se mantiene solo si su
      fecha más tardía es >= `fecha_hoy`.
    - Si NO tiene fecha explícita, se conserva (`True`).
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
    """
    Filtra bloques vencidos dentro de cada sección conservando encabezados y
    mensajes/tareas vigentes o sin fecha explícita.
    """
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


def resumir_con_gemini(
    datos_portal: dict, modelo: str = "gemini-3.5-flash-lite"
) -> str:
    """Genera resumen familiar compatible con formato de lectura en WhatsApp, Telegram y Correo."""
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
        f"Fecha y hora de corte (México): {hoy_str} a las {hora_str}.\n"
        "A continuacion tienes el texto y capturas de pantalla extraidas de Colaboranet (Colegio Vallarta). "
        f"La fecha de HOY es {hoy_str}. "
        "REGLA CRITICA DE VIGENCIA: Incluye TODOS los avisos, mensajes y tareas mientras sigan VIGENTES "
        "(hoy o en fechas futuras), y OMITE por completo cualquier evento, circular, pago o tarea cuya fecha "
        f"ya paso antes de {hoy_str} (PROHIBIDO listar eventos vencidos o poner etiquetas como 'Evento pasado' o 'Vencido'). "
        "REGLA CRITICA DE IMAGENES EN PORTADA: Muchos avisos en Portada vienen como imagenes/flyers donde aparecen "
        "las fechas reales (por ejemplo 'FECHAS DE PAGO: 16, 17 Y 18 DE DICIEMBRE', horarios o eventos); lee cada "
        "imagen con total precision, extrae esas fechas y usalas tanto para filtrar vigencia como para incluirlas en el resumen. "
        "REGLA CRITICA DE TAREAS EN MENSAJES: En la seccion de Mensajes con frecuencia se piden tareas, proyectos o "
        "exposiciones (con instrucciones, rubricas adjuntas, trabajo en parejas o fechas relativas como 'lunes, martes y "
        "miercoles de la proxima semana' respecto a la fecha de envio del mensaje). Calcula su vigencia respecto a hoy "
        f"({hoy_str}): mientras sigan vigentes, debes incluirlos siempre en el resumen con todas sus instrucciones clave."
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
        "Redacta el reporte diario en español con lectura ultra rápida:\n\n"
        "*📢 Avisos y Circulares*\n"
        "- Lista TODOS los avisos, circulares o flyers VIGENTES en una línea clara cada uno, incluyendo siempre "
        "las fechas exactas, fechas de pago y horarios leídos tanto del texto como de las imágenes de Portada. "
        "PROHIBIDO incluir eventos o avisos cuya fecha ya pasó (nunca escribas 'Evento pasado').\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "Para cada alumno (Alonso, Nicolás, Ellis, Dominic):\n"
        "• *<Nombre>*: lista cada tarea, proyecto, exposición o examen VIGENTE, combinando tanto lo que venga en "
        "Tareas/Exámenes como las tareas/proyectos pedidos dentro de Mensajes (asígnalos al niño correspondiente según "
        "su nombre, grado/nivel o grupo; si en un mensaje general de grado no identificas a cuál niño corresponde, "
        "indica el grado/nivel claramente para no perder la tarea). "
        "Formato compacto: *Materia o Proyecto* — qué hacer e instrucciones completas (páginas, presentación, rúbricas, "
        "parejas, medio de entrega y fecha de entrega/exposición; si es para mañana usa 🔴 MAÑANA). "
        "Mantén visibles todos los mensajes con tarea en cada resumen diario mientras sigan vigentes y deja de mostrarlos "
        "en cuanto pase su fecha. Si no tiene nada vigente, escribe: Sin tareas pendientes.\n\n"
        "*⚡ Mañana temprano*\n"
        "- Viñetas breves con pagos que inicien o venzan mañana, entregas, materiales o firmas vigentes.\n\n"
        "Reglas de formato: usa *negrita* con un solo asterisco pegado a las palabras (ejemplo: *Servicio de Comedor Enero*, "
        "sin dejar espacios entre el asterisco y la palabra), sin tablas ni texto de relleno."
    )

    response = client.models.generate_content(
        model=modelo,
        contents=contenidos,
        config=types.GenerateContentConfig(
            system_instruction=instrucciones,
            temperature=0.2,
        ),
    )
    return response.text