import pytest


@pytest.fixture
def sample_resumen():
    return (
        "*📢 Avisos y Circulares*\n"
        "- *Festival Navideño 2026:* Viernes 11 de diciembre a las 5:30 pm.\n"
        "- *Recordatorio para mañana:* Pago de $10 pesos (🔴 MAÑANA).\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "• *Alonso*: *Español* — Oraciones sobre navidad (entrega: 🔴 MAÑANA). Sin exámenes próximos.\n"
        "• *Nicolás*: *Matemáticas* — Fracciones página 42 (entrega: 12 de diciembre).\n"
        "• *Ellis*: Sin tareas pendientes.\n"
        "• *Dominic*: *Ciencias* — Dibujo de plantas (entrega: 🔴 MAÑANA).\n\n"
        "*⚡ Mañana temprano*\n"
        "- Llevar $10 pesos y revisar tareas de Alonso y Dominic."
    )


@pytest.fixture
def sample_config():
    return {
        "login_url": "https://www.colaboranet.com/vallarta/",
        "usuario": "tutor.prueba",
        "password": "secret_password",
        "hijos": ["Alonso", "Nicolás", "Ellis", "Dominic"],
        "notificaciones": {
            "whatsapp": {
                "proveedor": "green_api",
                "green_api": {
                    "api_url": "https://7107.api.greenapi.com",
                    "id_instance": "710722833489",
                    "api_token": "token_prueba",
                    "chat_ids": ["5215543482386@c.us", "5215585803995@c.us"],
                },
            },
            "gmail_remitente": "remitente@ejemplo.com",
            "gmail_app_password": "app_password_prueba",
            "destinatarios": ["rodrigo@ejemplo.com", "doreli@ejemplo.com"],
        },
    }
