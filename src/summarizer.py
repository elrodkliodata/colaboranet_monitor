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
    """Usa GEMINI_API_KEY si existe (pruebas en Colab) o Vertex AI en Cloud Run."""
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
    Extrae fechas explícitas asociadas a entrega/vencimiento/límite en un bloque de texto.
    Devuelve fechas únicas ordenadas.
    """
    if not texto:
        return []

    fechas: list[date] = []
    t_lower = texto.lower()

    # Palabras clave relativas
    if re.search(r"\b(entrega|vence|vencimiento|l[ií]mite|fecha)\b[^\n]{0,35}\bhoy\b|\bhoy\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b", t_lower):
        fechas.append(fecha_referencia)
    if re.search(r"\b(entrega|vence|vencimiento|l[ií]mite|fecha)\b[^\n]{0,35}\bma[ñn]ana\b|\bma[ñn]ana\b[^\n]{0,25}\b(entrega|vence|l[ií]mite)\b", t_lower):
        fechas.append(date.fromordinal(fecha_referencia.toordinal() + 1))

    # Fechas numéricas dd/mm o dd/mm/aaaa (o con '-') cerca de contexto de fecha/entrega/vence o en líneas de tarea
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", texto):
        dia = int(m.group(1))
        mes = int(m.group(2))
        anio = int(m.group(3)) if m.group(3) else None
        d = _resolver_fecha_candidata(dia, mes, anio, fecha_referencia)
        if d and d not in fechas:
            fechas.append(d)

    # Fechas en español tipo "12 de diciembre" o "12 dic 2026"
    patron_mes = "|".join(sorted(_MESES_ES.keys(), key=len, reverse=True))
    for m in re.finditer(rf"\b(\d{{1,2}})\s+(?:de\s+)?({patron_mes})(?:\s+(?:de\s+|del\s+)?(\d{{2,4}}))?\b", t_lower):
        dia = int(m.group(1))
        mes = _MESES_ES[m.group(2)]
        anio = int(m.group(3)) if m.group(3) else None
        d = _resolver_fecha_candidata(dia, mes, anio, fecha_referencia)
        if d and d not in fechas:
            fechas.append(d)

    fechas.sort()
    return fechas


def es_bloque_vigente(bloque: str, fecha_hoy: date) -> bool:
    """
    Determina si un bloque (tarea, aviso o mensaje) sigue vigente en `fecha_hoy`.
    - Si tiene fechas explícitas, se considera vigente si al menos su fecha más tardía
      es mayor o igual a `fecha_hoy` (evita descartar avisos de un rango o con fecha futura).
    - Si NO tiene fecha explícita, se conserva (`True`) para no ocultar instrucciones sin fecha.
    """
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
        "Considera SOLO informacion vigente a partir de hoy (ignora tareas o eventos ya vencidos antes de "
        f"{hoy_str}). "
        "Ojo: Muchos avisos en Portada vienen dentro de imagenes/flyers y varias instrucciones de tarea "
        "vienen escritas dentro de mensajes o avisos; lee con atencion tanto el texto como las imagenes "
        "y rescata todas las instrucciones de tarea (consignas, paginas, ejercicios, materiales o entregas)."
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
        "- Resume cada aviso o flyer VIGENTE en una sola línea clara (incluye fechas y horarios).\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "Para cada alumno (Alonso, Nicolás, Ellis, Dominic):\n"
        "• *<Nombre>*: lista cada tarea VIGENTE en formato compacto: *Materia* — qué hacer e instrucciones "
        "completas (páginas, ejercicios, materiales o indicaciones que vengan en el mensaje/tarea; "
        "entrega: fecha; si es para mañana usa 🔴 MAÑANA). "
        "Si dentro de un mensaje general o de mensajería viene una instrucción de tarea para un alumno o "
        "grupo, inclúyela también aquí. "
        "NO incluyas tareas cuya fecha de entrega ya pasó antes de hoy. "
        "Si tiene exámenes próximos vigentes, anótalos breve. Si no hay tareas vigentes, escribe: Sin tareas pendientes.\n\n"
        "*⚡ Mañana temprano*\n"
        "- Viñetas breves con lo que hay que alistar, firmar, entregar o pagar antes de salir.\n\n"
        "Reglas: usa *negrita* con un solo asterisco, sin tablas ni texto de relleno."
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