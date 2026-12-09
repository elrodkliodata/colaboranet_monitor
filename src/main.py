import sys
import os
import json
import asyncio

# Forzar la inclusión del directorio raíz en sys.path para evitar ModuleNotFoundError
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.scraper import recolectar_sesion_unica
from src.summarizer import resumir_con_gemini
from src.notifier import enviar_mensaje_whatsapp

async def main():
    # Cargar configuración desde las variables de entorno de GitHub
    config_str = os.environ.get('COLABORANET_CONFIG')
    if not config_str:
        raise ValueError("La variable de entorno COLABORANET_CONFIG no está configurada.")
    
    config = json.loads(config_str)
    
    # Ejecutar scraping y generación del resumen
    datos = await recolectar_sesion_unica(config, solo_hijo=None)
    resumen = resumir_con_gemini(datos)
    print("--- Resumen Generado ---")
    print(resumen)
    print("------------------------")
    
    # Enviar notificaciones por WhatsApp
    tel1 = os.environ.get('WHATSAPP_TELEFONO_1')
    key1 = os.environ.get('WHATSAPP_APIKEY_1')
    if tel1 and key1:
        enviar_mensaje_whatsapp(tel1, key1, resumen)
    
    tel2 = os.environ.get('WHATSAPP_TELEFONO_2')
    key2 = os.environ.get('WHATSAPP_APIKEY_2')
    if tel2 and key2:
        enviar_mensaje_whatsapp(tel2, key2, resumen)

if __name__ == '__main__':
    asyncio.run(main())
