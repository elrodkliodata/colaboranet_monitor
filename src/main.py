import asyncio
import json
import os
import sys

# Forzar la inclusión del directorio raíz en sys.path como redundancia de seguridad
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.notifier import enviar_notificaciones
from src.scraper import recolectar_sesion_unica
from src.summarizer import resumir_con_gemini


async def main():
    # Cargar configuración desde las variables de entorno de GitHub
    config_str = os.environ.get("COLABORANET_CONFIG")
    if not config_str:
        raise ValueError("La variable de entorno COLABORANET_CONFIG no está configurada.")

    config = json.loads(config_str)

    # Ejecutar scraping y generación del resumen
    datos = await recolectar_sesion_unica(config, solo_hijo=None)
    resumen = resumir_con_gemini(datos)
    print("--- Resumen Generado ---")
    print(resumen)
    print("------------------------")

    # Enviar notificaciones por WhatsApp y/o Correo según la sección 'notificaciones' del JSON
    notif_cfg = config.get("notificaciones", {})
    enviar_notificaciones(resumen, notif_cfg)


if __name__ == "__main__":
    asyncio.run(main())