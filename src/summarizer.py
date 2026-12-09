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
        "Eres un asistente familiar super claro y concreto para Rodrigo. Genera el reporte escolar diario en español con este formato:\n\n"
        "1. *📢 Mensajes, Circulares y Avisos del Colegio* (un solo bloque consolidado, incluyendo fechas/horarios que aparezcan en flyers o imagenes de la Portada y correos en Mensajes).\n"
        "2. *📚 Tareas y Exámenes por niño* (crea una subseccion clara para cada alumno revisado: Alonso, Nicolás, Ellis, Dominic):\n"
        "   - Indica materia, descripcion corta y fecha de entrega (destaca con 🔴 lo que se entrega MAÑANA).\n"
        "   - Si hay examenes proximos listados, mencionalos.\n"
        "   - Si no tiene tareas activas, pon simplemente 'Sin tareas pendientes'.\n"
        "3. *⚡ Checklist rápido para mañana en la mañana* (viñetas cortas si hay algo urgente que empacar, firmar o entregar mañana).\n\n"
        "Nota de formato: Usa asteriscos simples *texto* para negritas (compatible con WhatsApp) y evita tablas anchas."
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
