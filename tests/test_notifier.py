from email import message_from_string
import smtplib
from unittest.mock import MagicMock, patch
import pytest

from src import notifier


def test_formatear_para_whatsapp_convierte_negritas_y_encabezados():
    raw = "## Título\n**Alonso**: **Español** — Tarea"
    out = notifier._formatear_para_whatsapp(raw)
    assert "**" not in out
    assert "##" not in out
    assert "*Título*" in out
    assert "*Alonso*" in out
    assert "*Español*" in out


def test_formatear_para_whatsapp_corrige_vinetas_y_asteriscos_pegados():
    entrada = (
        "*📢 Avisos y Circulares *- Festival Navideño 2026: 11 de diciembre.\n"
        "*•* Alonso*: * Español * — Tarea de lectura."
    )
    salida = notifier._formatear_para_whatsapp(entrada)

    assert "*•*" not in salida
    assert "* Español *" not in salida
    assert "• *Alonso*:" in salida
    assert "*Español*" in salida
    assert salida.count("\n") == 1


def test_formatear_para_correo_html_resalta_negritas_y_manana(sample_resumen):
    html_out = notifier._formatear_para_correo_html("Reporte Escolar", sample_resumen)
    assert "<strong>Alonso</strong>" in html_out
    assert "🔴 MAÑANA" in html_out
    assert "Reporte Escolar" in html_out


def test_dividir_mensaje_respeta_limite():
    texto = "\n".join([f"Línea {i} con contenido de prueba para dividir" for i in range(100)])
    partes = notifier._dividir_mensaje(texto, max_len=200)
    assert len(partes) > 1
    assert all(len(p) <= 220 for p in partes)


@patch("src.notifier.requests.post")
def test_enviar_whatsapp_green_api_envia_a_todos_los_chats(mock_post, sample_resumen, sample_config):
    mock_resp = MagicMock()
    mock_resp.ok = True
    mock_post.return_value = mock_resp

    notifier.enviar_whatsapp(sample_resumen, sample_config["notificaciones"]["whatsapp"])

    assert mock_post.call_count == 2
    urls = [call.args[0] for call in mock_post.call_args_list]
    assert all(u.startswith("https://7107.api.greenapi.com/waInstance710722833489/sendMessage/") for u in urls)

    destinos = [call.kwargs["json"]["chatId"] for call in mock_post.call_args_list]
    assert destinos == ["5215543482386@c.us", "5215585803995@c.us"]


@patch("src.notifier.requests.post")
def test_enviar_whatsapp_green_api_lanza_error_si_api_falla(mock_post, sample_resumen, sample_config):
    mock_resp = MagicMock()
    mock_resp.ok = False
    mock_resp.status_code = 401
    mock_resp.text = "Unauthorized"
    mock_post.return_value = mock_resp

    with pytest.raises(RuntimeError, match=r"Error Green-API \(401\)"):
        notifier.enviar_whatsapp(sample_resumen, sample_config["notificaciones"]["whatsapp"])


@patch("src.notifier.requests.get")
def test_enviar_whatsapp_callmebot(mock_get, sample_resumen):
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_get.return_value = mock_resp

    cfg = {
        "proveedor": "callmebot",
        "callmebot_destinatarios": [{"telefono": "+5215512345678", "apikey": "abc123"}],
    }
    notifier.enviar_whatsapp(sample_resumen, cfg)
    assert mock_get.call_count == 1
    assert mock_get.call_args.kwargs["params"]["phone"] == "5215512345678"


@patch("src.notifier.requests.post")
def test_enviar_whatsapp_twilio_y_meta_cloud(mock_post, sample_resumen):
    mock_resp = MagicMock()
    mock_resp.ok = True
    mock_resp.raise_for_status = MagicMock()
    mock_post.return_value = mock_resp

    notifier.enviar_whatsapp(
        sample_resumen,
        {
            "proveedor": "twilio",
            "twilio": {
                "account_sid": "AC123",
                "auth_token": "tok",
                "from_whatsapp": "whatsapp:+14155238886",
                "to_whatsapp": ["+5215512345678"],
            },
        },
    )
    notifier.enviar_whatsapp(
        sample_resumen,
        {
            "proveedor": "meta_cloud",
            "meta_cloud": {
                "access_token": "eaag123",
                "phone_number_id": "123456",
                "destinatarios": ["+5215512345678"],
            },
        },
    )
    assert mock_post.call_count == 2


def test_enviar_whatsapp_proveedor_desconocido_no_lanza_error(sample_resumen, capsys):
    notifier.enviar_whatsapp(sample_resumen, {"proveedor": "otro_proveedor"})
    assert "no reconocido" in capsys.readouterr().out


@patch("src.notifier.smtplib.SMTP_SSL")
def test_enviar_correo_envia_multipart_html_y_texto(mock_smtp_ssl, sample_resumen, sample_config):
    server_instance = MagicMock()
    mock_smtp_ssl.return_value.__enter__.return_value = server_instance

    notifier.enviar_correo(sample_resumen, sample_config["notificaciones"])

    server_instance.login.assert_called_once_with("remitente@ejemplo.com", "app_password_prueba")
    server_instance.sendmail.assert_called_once()
    remitente, destinatarios, raw_msg = server_instance.sendmail.call_args.args
    assert remitente == "remitente@ejemplo.com"
    assert destinatarios == ["rodrigo@ejemplo.com", "doreli@ejemplo.com"]

    parsed = message_from_string(raw_msg)
    assert parsed.is_multipart()
    subtipos = {part.get_content_subtype() for part in parsed.walk() if part.get_content_maintype() == "text"}
    assert "plain" in subtipos
    assert "html" in subtipos


@patch("src.notifier.time.sleep")
@patch("src.notifier.smtplib.SMTP")
@patch("src.notifier.smtplib.SMTP_SSL")
def test_enviar_correo_maneja_fallo_smtp_sin_interrumpir(
    mock_smtp_ssl, mock_smtp, mock_sleep, sample_resumen, sample_config, capsys
):
    mock_smtp_ssl.return_value.__enter__.side_effect = smtplib.SMTPServerDisconnected(
        "Connection unexpectedly closed"
    )
    mock_smtp.return_value.__enter__.side_effect = smtplib.SMTPServerDisconnected(
        "Connection unexpectedly closed"
    )

    notifier.enviar_correo(sample_resumen, sample_config["notificaciones"])

    salida = capsys.readouterr().out
    assert "No se pudo enviar el correo tras 2 intentos" in salida


@patch("src.notifier.enviar_correo")
@patch("src.notifier.enviar_whatsapp")
def test_enviar_notificaciones_dispara_whatsapp_y_correo(mock_wa, mock_mail, sample_resumen, sample_config):
    notifier.enviar_notificaciones(sample_resumen, sample_config["notificaciones"])
    mock_wa.assert_called_once()
    mock_mail.assert_called_once()


@patch("src.notifier.requests.post")
def test_enviar_notificaciones_telegram_con_fallback(mock_post, sample_resumen):
    resp_fail = MagicMock()
    resp_fail.ok = False
    resp_ok = MagicMock()
    resp_ok.ok = True
    mock_post.side_effect = [resp_fail, resp_ok]

    cfg = {"telegram_bot_token": "tok123", "telegram_chat_id": "999"}
    notifier.enviar_notificaciones(sample_resumen, cfg)

    assert mock_post.call_count == 2
    assert "parse_mode" in mock_post.call_args_list[0].kwargs["json"]
    assert "parse_mode" not in mock_post.call_args_list[1].kwargs["json"]


def test_enviar_correo_omite_si_faltan_credenciales(sample_resumen, capsys):
    notifier.enviar_correo(sample_resumen, {"gmail_remitente": "", "gmail_app_password": "", "destinatarios": []})
    captured = capsys.readouterr()
    assert "Correo omitido" in captured.out


def test_enviar_mensaje_whatsapp_usa_variables_de_entorno_green_api(monkeypatch, sample_resumen):
    monkeypatch.setenv("GREEN_ID_INSTANCE", "710722833489")
    monkeypatch.setenv("GREEN_API_TOKEN", "token_env_prueba")
    monkeypatch.setenv("GREEN_API_URL", "https://7107.api.greenapi.com")
    monkeypatch.setenv("WHATSAPP_TELEFONO_1", "5215543482386@c.us")
    monkeypatch.setenv("WHATSAPP_TELEFONO_2", "5215585803995@c.us")

    with patch("src.notifier.enviar_whatsapp") as mock_wa:
        notifier.enviar_mensaje_whatsapp(sample_resumen, None)
        mock_wa.assert_called_once()
        args, _ = mock_wa.call_args
        assert args[0] == sample_resumen
        assert args[1]["proveedor"] == "green_api"
        assert args[1]["green_api"]["chat_ids"] == ["5215543482386@c.us", "5215585803995@c.us"]


def test_enviar_mensaje_whatsapp_fallback_callmebot(monkeypatch, sample_resumen):
    monkeypatch.delenv("GREEN_ID_INSTANCE", raising=False)
    monkeypatch.delenv("GREEN_API_TOKEN", raising=False)
    monkeypatch.setenv("WHATSAPP_TELEFONO_1", "5215511112222")
    monkeypatch.setenv("WHATSAPP_APIKEY_1", "key_callmebot")

    with patch("src.notifier.enviar_whatsapp") as mock_wa:
        notifier.enviar_mensaje_whatsapp(sample_resumen, None)
        mock_wa.assert_called_once()
        assert mock_wa.call_args.args[1]["proveedor"] == "callmebot"