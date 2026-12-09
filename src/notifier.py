import urllib.parse
import requests

def enviar_mensaje_whatsapp(telefono, apikey, mensaje):
    # Reemplazar caracteres especiales y formatear para URL
    mensaje_url = urllib.parse.quote(mensaje)
    url = f"https://api.callmebot.com/whatsapp.php?phone={telefono}&text={mensaje_url}&apikey={apikey}"
    
    try:
        response = requests.get(url)
        if response.status_code == 200:
            print(f"✅ Mensaje enviado exitosamente a {telefono}")
        else:
            print(f"❌ Error al enviar a {telefono}: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"❌ Excepción al enviar a {telefono}: {str(e)}")
