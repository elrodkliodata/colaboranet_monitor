import html
import os
import re
import smtplib
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import requests


def _limpiar_markdown_base(texto: str) -> str:
    """Normaliza negritas dobles, encabezados y espacios excesivos."""
    limpio = re.sub(r"\*\*(.+?)\*\*", r"*\1*", texto)
    limpio = re.sub(r"^#{1,3}\s*(.+)$", r"*\1*", limpio, flags=re.MULTILINE)
    limpio = re.sub(r"\n{3,}", "\n\n", limpio)
    return limpio.strip()


def _formatear_para_whatsapp(texto: str) -> str:
    """Adapta el resumen a lectura rápida en WhatsApp (*negrita* nativa)."""
    base = _limpiar_markdown_base(texto)
    # Evita asteriscos pegados a puntuación que a veces rompen el formato en WhatsApp
    base = re.sub(r"\*\s+([^*]+?)\s+\*", r" *\1* ", base)
    return base.strip()


def _formatear_para_correo_html(titulo: str, texto: str) -> str:
    """Convierte el resumen a HTML limpio y fácil de escanear en correo."""
    base = _limpiar_markdown_base(texto)
    escapado = html.escape(base)
    # Convierte *texto* en negrita HTML
    con_negritas = re.sub(r"\*([^*\n]+?)\*", r"<strong>\1</strong>", escapado)
    # Resalta la etiqueta de entrega para mañana
    con_negritas = con_negritas.replace(
        "🔴 MAÑANA",
        '<span style="color:#b91c1c;font-weight:700;">🔴 MAÑANA</span>',
    )
    cuerpo_html = con_negritas.replace("\n", "<br>\n")

    return f"""<!DOCTYPE html>
<html lang="es">
<body style="margin:0;padding:16px;background-color:#f4f6f9;font-family:Arial,Helvetica,sans-serif;color:#1f2937;line-height:1.55;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e5e7eb;border-radius:10px;padding:20px 24px;">
    <div style="font-size:16px;font-weight:700;color:#1e3a8a;border-bottom:1px solid #e5e7eb;padding-bottom:10px;margin-bottom:16px;">
      {html.escape(titulo)}
    </div>
    <div style="font-size:14px;">
      {cuerpo_html}
    </div>
  </div>
</body>
</html>"""


def _dividir_mensaje(texto: str, max_len: int = 1500) -> list[str]:
    """Divide textos largos por saltos de línea para respetar límites de longitud."""
    if len(texto) <= max_len:
        return [texto]

    partes, actual = [], ""
    for linea in texto.splitlines(keepends=True):
        if len(actual) + len(linea) > max_len and actual:
            partes.append(actual.strip())
            actual = linea
        else:
            actual += linea
    if actual.strip():
        partes.append(actual.strip())
    return partes


def enviar_whatsapp(resumen: str, wa_cfg: dict):
    """Envía el resumen por WhatsApp usando Green-API, CallMeBot, Twilio o Meta Cloud API."""
    if not wa_cfg:
        print("⚠️ No se recibió configuración de WhatsApp.")
        return

    proveedor = (wa_cfg.get("proveedor") or "").lower().strip()
    encabezado = f"🕕 *Resumen Colegio Vallarta ({datetime.now().strftime('%d/%m/%Y')} - 6:00 PM)*\n\n"
    cuerpo_wa = _formatear_para_whatsapp(encabezado + resumen)

    if proveedor == "green_api":
        gapi = wa_cfg.get("green_api", {})
        id_instance = str(gapi.get("id_instance", "")).strip()
        api_token = str(gapi.get("api_token", "")).strip()
        api_url = str(gapi.get("api_url", "https://7107.api.greenapi.com")).rstrip("/")
        chat_ids = gapi.get("chat_ids", [])

        if not (id_instance and api_token and chat_ids):
            print("⚠️ Faltan datos en whatsapp.green_api (id_instance, api_token o chat_ids).")
            return

        url = f"{api_url}/waInstance{id_instance}/sendMessage/{api_token}"
        fragmentos = _dividir_mensaje(cuerpo_wa, max_len=3800)
        for chat_id in chat_ids:
            limpio = str(chat_id).strip()
            if not limpio:
                continue
            destino = limpio if "@" in limpio else f"{limpio.replace('+', '').replace(' ', '')}@c.us"
            for frag in fragmentos:
                resp = requests.post(
                    url,
                    json={"chatId": destino, "message": frag},
                    timeout=20,
                )
                if not resp.ok:
                    raise RuntimeError(f"Error Green-API ({resp.status_code}): {resp.text}")
            print(f"✅ Resumen enviado por WhatsApp (Green-API) a {destino}.")

    elif proveedor == "callmebot":
        destinatarios = wa_cfg.get("callmebot_destinatarios", [])
        fragmentos = _dividir_mensaje(cuerpo_wa, max_len=1400)
        for dest in destinatarios:
            tel = str(dest.get("telefono", "")).replace("+", "").replace(" ", "").strip()
            apikey = str(dest.get("apikey", "")).strip()
            if not tel or not apikey:
                continue
            for i, frag in enumerate(fragmentos, start=1):
                prefijo = f"[{i}/{len(fragmentos)}]\n" if len(fragmentos) > 1 else ""
                resp = requests.get(
                    "https://api.callmebot.com/whatsapp.php",
                    params={"phone": tel, "text": prefijo + frag, "apikey": apikey},
                    timeout=20,
                )
                resp.raise_for_status()
                if len(fragmentos) > 1:
                    time.sleep(1.5)
            print(f"✅ Resumen enviado por WhatsApp (CallMeBot) a +{tel}.")

    elif proveedor == "twilio":
        tw = wa_cfg.get("twilio", {})
        sid = str(tw.get("account_sid", "")).strip()
        token = str(tw.get("auth_token", "")).strip()
        remitente = str(tw.get("from_whatsapp", "whatsapp:+14155238886")).strip()
        destinos = tw.get("to_whatsapp", [])
        if not (sid and token and destinos):
            print("⚠️ Faltan datos en whatsapp.twilio.")
            return

        url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
        fragmentos = _dividir_mensaje(cuerpo_wa, max_len=1500)
        for destino in destinos:
            destino_fmt = destino if destino.startswith("whatsapp:") else f"whatsapp:{destino}"
            for i, frag in enumerate(fragmentos, start=1):
                prefijo = f"[{i}/{len(fragmentos)}]\n" if len(fragmentos) > 1 else ""
                resp = requests.post(
                    url,
                    data={"From": remitente, "To": destino_fmt, "Body": prefijo + frag},
                    auth=(sid, token),
                    timeout=20,
                )
                resp.raise_for_status()
            print(f"✅ Resumen enviado por WhatsApp (Twilio) a {destino_fmt}.")

    elif proveedor == "meta_cloud":
        meta = wa_cfg.get("meta_cloud", {})
        token = str(meta.get("access_token", "")).strip()
        phone_id = str(meta.get("phone_number_id", "")).strip()
        destinos = meta.get("destinatarios", [])
        if not (token and phone_id and destinos):
            print("⚠️ Faltan datos en whatsapp.meta_cloud.")
            return

        url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        fragmentos = _dividir_mensaje(cuerpo_wa, max_len=3800)
        for tel in destinos:
            tel_limpio = str(tel).replace("+", "").replace(" ", "").strip()
            for frag in fragmentos:
                payload = {
                    "messaging_product": "whatsapp",
                    "to": tel_limpio,
                    "type": "text",
                    "text": {"preview_url": False, "body": frag},
                }
                resp = requests.post(url, headers=headers, json=payload, timeout=20)
                resp.raise_for_status()
            print(f"✅ Resumen enviado por WhatsApp (Meta Cloud API) a +{tel_limpio}.")

    else:
        print(f"⚠️ Proveedor de WhatsApp no reconocido: '{proveedor}'.")


def enviar_correo(resumen: str, notif_cfg: dict):
    """Envía el resumen por correo electrónico vía Gmail SMTP en formato HTML + texto plano."""
    remitente = str(notif_cfg.get("gmail_remitente", "")).strip()
    app_password = str(notif_cfg.get("gmail_app_password", "")).strip()
    destinatarios = [str(d).strip() for d in notif_cfg.get("destinatarios", []) if str(d).strip()]

    if not (remitente and app_password and destinatarios):
        print("ℹ️ Correo omitido (falta gmail_remitente, gmail_app_password o destinatarios).")
        return

    fecha_hoy = datetime.now().strftime("%d/%m/%Y")
    asunto = f"📋 Resumen Colegio Vallarta (Alonso, Nicolás, Ellis y Dominic) - {fecha_hoy}"
    texto_plano = _limpiar_markdown_base(resumen).replace("*", "")
    html_cuerpo = _formatear_para_correo_html(asunto, resumen)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = asunto
    msg["From"] = remitente
    msg["To"] = ", ".join(destinatarios)
    msg.attach(MIMEText(texto_plano, "plain", "utf-8"))
    msg.attach(MIMEText(html_cuerpo, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(remitente, app_password)
        server.sendmail(remitente, destinatarios, msg.as_string())

    print(f"✅ Resumen enviado por correo a: {', '.join(destinatarios)}.")


def enviar_notificaciones(resumen: str, notif_cfg: dict):
    """Envía el reporte diario por WhatsApp, Telegram y/o Gmail en una sola corrida."""
    notif_cfg = notif_cfg or {}
    print(f"\n📲 Iniciando envío de notificaciones. Claves configuradas: {list(notif_cfg.keys())}")

    if notif_cfg.get("whatsapp"):
        enviar_whatsapp(resumen, notif_cfg["whatsapp"])
    else:
        print("ℹ️ WhatsApp omitido (sin bloque 'whatsapp' en configuración).")

    if notif_cfg.get("telegram_bot_token") and notif_cfg.get("telegram_chat_id"):
        url = f"https://api.telegram.org/bot{notif_cfg['telegram_bot_token']}/sendMessage"
        resp = requests.post(
            url,
            json={
                "chat_id": notif_cfg["telegram_chat_id"],
                "text": f"🕕 *Resumen Colegio Vallarta (6:00 PM)*\n\n{resumen}",
                "parse_mode": "Markdown",
            },
            timeout=15,
        )
        if not resp.ok:
            requests.post(
                url,
                json={
                    "chat_id": notif_cfg["telegram_chat_id"],
                    "text": f"🕕 Resumen Colegio Vallarta (6:00 PM)\n\n{resumen}",
                },
                timeout=15,
            )
        print("✅ Resumen enviado por Telegram.")

    enviar_correo(resumen, notif_cfg)


def enviar_mensaje_whatsapp(mensaje: str, wa_cfg: dict | None = None):
    """Puente de compatibilidad para llamadas directas desde src/main.py."""
    if wa_cfg:
        enviar_whatsapp(mensaje, wa_cfg)
        return

    id_instance = os.environ.get("GREEN_ID_INSTANCE", "").strip()
    api_token = os.environ.get("GREEN_API_TOKEN", "").strip()
    api_url = os.environ.get("GREEN_API_URL", "https://7107.api.greenapi.com").rstrip("/")
    telefonos = [
        t.strip()
        for t in [
            os.environ.get("WHATSAPP_TELEFONO_1", ""),
            os.environ.get("WHATSAPP_TELEFONO_2", ""),
        ]
        if t.strip()
    ]
    if id_instance and api_token and telefonos:
        enviar_whatsapp(
            mensaje,
            {
                "proveedor": "green_api",
                "green_api": {
                    "api_url": api_url,
                    "id_instance": id_instance,
                    "api_token": api_token,
                    "chat_ids": telefonos,
                },
            },
        )
        return

    destinatarios = []
    for idx in ("1", "2"):
        tel = os.environ.get(f"WHATSAPP_TELEFONO_{idx}", "").strip()
        key = os.environ.get(f"WHATSAPP_APIKEY_{idx}", "").strip()
        if tel and key:
            destinatarios.append({"telefono": tel, "apikey": key})
    if destinatarios:
        enviar_whatsapp(
            mensaje,
            {
                "proveedor": "callmebot",
                "callmebot_destinatarios": destinatarios,
            },
        )