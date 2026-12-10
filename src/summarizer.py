import os
from datetime import datetime
from google import genai
from google.genai import types


def crear_cliente_genai() -> genai.Client:
    """Usa GEMINI_API_KEY si existe (pruebas en Colab) o Vertex AI en Cloud Run."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        return genai.Client(api_key=api_key)

    project_id = os.environ["GCP_PROJECT"]
    location = os.environ.get("GCP_REGION", "us-central1")
    return genai.Client(vertexai=True, project=project_id, location=location)


def resumir_con_gemini(
    datos_portal: dict, modelo: str = "gemini-3.5-flash-lite"
) -> str:
    """Genera resumen familiar compatible con formato de lectura en WhatsApp, Telegram y Correo."""
    client = crear_cliente_genai()
    hoy = datetime.now().strftime("%d/%m/%Y")

    contenidos = [
        f"Fecha de corte: {hoy} a las 6:00 PM.\n"
        "A continuacion tienes el texto y capturas de pantalla extraidas de Colaboranet (Colegio Vallarta). "
        "Ojo: Muchos avisos en Portada vienen dentro de imagenes/flyers (por ejemplo carteles de eventos, horarios o circulares), "
        "asi que lee con atencion el texto dentro de las imagenes adjuntas."
    ]

    contenidos.append(
        "\n\n==================== AVISOS Y MENSAJES GENERALES (COMUNES A LA FAMILIA) ====================\n"
        + "\n".join(datos_portal["general"]["secciones"])
    )
    for img_bytes in datos_portal["general"]["capturas"]:
        contenidos.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

    for d in datos_portal["hijos"]:
        contenidos.append(
            f"\n\n==================== ALUMNO: {d['nombre']} ====================\n"
            + "\n".join(d["secciones"])
        )
        for img_bytes in d["capturas"]:
            contenidos.append(types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"))

    instrucciones = (
        "Eres un asistente familiar directo y ordenado para Rodrigo y Doreli. "
        "Redacta el reporte diario en español con lectura ultra rápida:\n\n"
        "*📢 Avisos y Circulares*\n"
        "- Resume cada aviso o flyer en una sola línea clara (incluye fechas y horarios).\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "Para cada alumno (Alonso, Nicolás, Ellis, Dominic):\n"
        "• *<Nombre>*: lista cada tarea en formato compacto: *Materia* — qué hacer (entrega: fecha; si es para mañana usa 🔴 MAÑANA). "
        "Si tiene exámenes próximos, anótalos breve. Si no hay tareas, escribe: Sin tareas pendientes.\n\n"
        "*⚡ Mañana temprano*\n"
        "- Viñetas breves con lo que hay que alistar, firmar o pagar antes de salir.\n\n"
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
