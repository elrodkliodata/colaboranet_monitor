import re
import smtplib
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import requests


def _formatear_para_whatsapp(texto: str) -> str:
    """Convierte negritas Markdown (**texto**) a formato nativo de WhatsApp (*texto*)."""
    texto_wa = re.sub(r"\*\*(.+?)\*\*", r"*\1*", texto)
    texto_wa = re.sub(r"^#{1,3}\s*(.+)$", r"*\1*", texto_wa, flags=re.MULTILINE)
    return texto_wa.strip()


def _dividir_mensaje(texto: str, max_len: int = 1500) -> list[str]:
    """Divide textos largos por saltos de linea para respetar limites de APIs."""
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
    """Envia el resumen por WhatsApp via Green-API, CallMeBot, Twilio o Meta Cloud."""
    if not wa_cfg:
        return

    proveedor = (wa_cfg.get("proveedor") or "").lower().strip()
    encabezado = f"🕕 *Resumen Colegio Vallarta ({datetime.now().strftime('%d/%m/%Y')} - 6:00 PM)*\n\n"
    cuerpo_wa = _formatear_para_whatsapp(encabezado + resumen)

    # --- OPCION 1: Green-API (WhatsApp personal por QR, soporta chats y grupos) ---
    if proveedor == "green_api":
        gapi = wa_cfg.get("green_api", {})
        id_instance = str(gapi.get("id_instance", "")).strip()
        api_token = str(gapi.get("api_token", "")).strip()
        api_url = str(gapi.get("api_url", "https://api.green-api.com")).rstrip("/")
        chat_ids = gapi.get("chat_ids", [])
        if not (id_instance and api_token and chat_ids):
            print("⚠️ Faltan datos en whatsapp.green_api (id_instance, api_token o chat_ids).")
            return

        url = f"{api_url}/waInstance{id_instance}/sendMessage/{api_token}"
        fragmentos = _dividir_mensaje(cuerpo_wa, max_len=3800)
        for chat_id in chat_ids:
            destino = chat_id.strip() if "@" in chat_id else f"{chat_id.replace('+', '').replace(' ', '').strip()}@c.us"
            for frag in fragmentos:
                resp = requests.post(
                    url,
                    json={"chatId": destino, "message": frag},
                    timeout=20,
                )
                if not resp.ok:
                    raise RuntimeError(f"Error Green-API ({resp.status_code}): {resp.text}")
            print(f"✅ Resumen enviado por WhatsApp (Green-API) a {destino}.")

    # --- OPCION 2: CallMeBot ---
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

    # --- OPCION 3: Twilio ---
    elif proveedor == "twilio":
        tw = wa_cfg.get("twilio", {})
        sid = tw.get("account_sid", "").strip()
        token = tw.get("auth_token", "").strip()
        remitente = tw.get("from_whatsapp", "whatsapp:+14155238886").strip()
        destinos = tw.get("to_whatsapp", [])
        if not (sid and token and destinos):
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

    # --- OPCION 4: Meta Cloud API ---
    elif proveedor == "meta_cloud":
        meta = wa_cfg.get("meta_cloud", {})
        token = meta.get("access_token", "").strip()
        phone_id = meta.get("phone_number_id", "").strip()
        destinos = meta.get("destinatarios", [])
        if not (token and phone_id and destinos):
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


def enviar_notificaciones(resumen: str, notif_cfg: dict):
    """Envia el reporte diario por WhatsApp, Telegram y/o Gmail segun lo configurado."""
    if notif_cfg.get("whatsapp"):
        enviar_whatsapp(resumen, notif_cfg["whatsapp"])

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

    if notif_cfg.get("gmail_remitente") and notif_cfg.get("gmail_app_password"):
        msg = MIMEMultipart()
        msg["Subject"] = f"📋 Resumen Colegio Vallarta (Alonso, Nicolás, Ellis y Dominic) - {datetime.now().strftime('%d/%m/%Y')}"
        msg["From"] = notif_cfg["gmail_remitente"]
        msg["To"] = ", ".join(notif_cfg.get("destinatarios", []))
        msg.attach(MIMEText(resumen, "plain", "utf-8"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(notif_cfg["gmail_remitente"], notif_cfg["gmail_app_password"])
            server.sendmail(
                notif_cfg["gmail_remitente"],
                notif_cfg.get("destinatarios", []),
                msg.as_string(),
            )
        print("✅ Resumen enviado por correo.")