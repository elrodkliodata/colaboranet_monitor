from datetime import date
from unittest.mock import MagicMock, patch
import pytest

from src import summarizer


def test_crear_cliente_genai_usa_api_key_si_existe(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-api-key")
    with patch("src.summarizer.genai.Client") as mock_client:
        summarizer.crear_cliente_genai()
        mock_client.assert_called_once_with(api_key="fake-api-key")


def test_crear_cliente_genai_usa_vertex_si_no_hay_api_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GCP_PROJECT", "mi-proyecto-gcp")
    monkeypatch.setenv("GCP_REGION", "us-central1")
    with patch("src.summarizer.genai.Client") as mock_client:
        summarizer.crear_cliente_genai()
        mock_client.assert_called_once_with(vertexai=True, project="mi-proyecto-gcp", location="us-central1")


def test_es_bloque_vigente_filtra_vencidos_incluyendo_noviembre_en_diciembre():
    hoy = date(2026, 12, 15)
    assert summarizer.es_bloque_vigente("Comunicado Sismo 30 Nov", hoy) is False
    assert summarizer.es_bloque_vigente("Festival Navideño: 11 de diciembre", hoy) is False
    assert summarizer.es_bloque_vigente("Encuentro Vocacional: sábado 5 de diciembre", hoy) is False
    assert summarizer.es_bloque_vigente("Servicio de Comedor Enero: Fechas de pago 16, 17 y 18 de diciembre", hoy) is True
    assert summarizer.es_bloque_vigente("Ciencias — Entrega: 15/12/2026", hoy) is True
    assert summarizer.es_bloque_vigente("Aviso de lectura — Traer cuaderno", hoy) is True


def test_extraer_fechas_limite_espanol_multiples_relativas_e_invalidas():
    ref = date(2026, 12, 15)
    assert summarizer.extraer_fechas_limite("Fechas de pago: 16, 17 y 18 de diciembre", ref) == [
        date(2026, 12, 16),
        date(2026, 12, 17),
        date(2026, 12, 18),
    ]
    assert summarizer.extraer_fechas_limite("Comunicado Sismo 30 Nov", ref) == [date(2026, 11, 30)]
    assert summarizer.extraer_fechas_limite("Fecha de entrega hoy", ref) == [date(2026, 12, 15)]
    assert summarizer.extraer_fechas_limite("Entrega mañana sin falta", ref) == [date(2026, 12, 16)]
    assert summarizer.extraer_fechas_limite("Fecha inválida 31/02/2026", ref) == []


def test_limpiar_lineas_vencidas_resumen_elimina_todo_lo_anterior_a_hoy():
    hoy = date(2026, 12, 15)
    resumen_sucio = (
        "*📢 Avisos y Circulares*\n"
        "- *Servicio de Comedor Enero*: Fechas de pago 16, 17 y 18 de diciembre.\n"
        "- *Festival Navideño*: Celebración el 11 de diciembre a las 5:30 PM (Evento pasado).\n"
        "- *Bazar Navideño Vallarta*: Celebrado del 7 al 9 de diciembre (Evento pasado).\n"
        "- *Aviso Cosas Perdidas*: Retirar prendas antes del 04 de diciembre (Vencido).\n"
        "- *Comunicado Sismo 30 Nov*: Aviso sobre el sismo registrado el 30 de noviembre.\n"
        "- *Encuentro Vocacional de Adviento*: Realizado el sábado 5 de diciembre de 9:00 AM a 4:00 PM.\n"
        "- *Servicio de Comedor Diciembre*: Fechas de pago 25, 26 y 30 de noviembre (Vencido).\n"
        "- *Recaudación para Copa Rougier*: Actividades del 17 al 21 de marzo de 2027.\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "• *Alonso*: Sin tareas pendientes."
    )

    limpio = summarizer.limpiar_lineas_vencidas_resumen(resumen_sucio, hoy)

    assert "Servicio de Comedor Enero" in limpio
    assert "Copa Rougier" in limpio
    assert "Alonso" in limpio
    assert "11 de diciembre" not in limpio
    assert "7 al 9 de diciembre" not in limpio
    assert "04 de diciembre" not in limpio
    assert "30 de noviembre" not in limpio
    assert "5 de diciembre" not in limpio
    assert "Comedor Diciembre" not in limpio


def test_filtrar_secciones_vigentes_excluye_tareas_vencidas():
    hoy = date(2026, 12, 15)
    secciones = [
        "=== TAREAS DE ALONSO ===\n\n"
        "Historia — Entrega: 05/12/2026 — Línea del tiempo\n\n"
        "Inglés — Entrega: 18/12/2026 — Responder p. 42 y subir audio en el mensaje"
    ]
    filtradas = summarizer.filtrar_secciones_vigentes(secciones, hoy)
    assert len(filtradas) == 1
    assert "Historia" not in filtradas[0]
    assert "Inglés" in filtradas[0]


def test_filtrar_secciones_vigentes_sin_encabezado_y_todo_vencido():
    hoy = date(2026, 12, 15)
    secciones = [
        "=== TAREAS DE ALONSO ===\n\nTarea vieja — Entrega: 01/12/2026",
        "Recordatorio sin fecha en bloque suelto",
    ]
    filtradas = summarizer.filtrar_secciones_vigentes(secciones, hoy)
    assert filtradas == ["Recordatorio sin fecha en bloque suelto"]


def test_resumir_con_gemini_aplica_post_filtro_de_vigencia(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-api-key")

    mock_response = MagicMock()
    mock_response.text = (
        "*📢 Avisos y Circulares*\n"
        "- *Comedor Enero*: Pago 16, 17 y 18 de diciembre.\n"
        "- *Sismo*: 30 de noviembre.\n\n"
        "*📚 Tareas y Exámenes por niño*\n"
        "• *Alonso*: Sin tareas pendientes."
    )

    mock_client_instance = MagicMock()
    mock_client_instance.models.generate_content.return_value = mock_response

    datos_portal = {
        "general": {
            "secciones": ["=== MENSAJES GENERALES ===\n\nProyecto vigente para próxima semana."],
            "capturas": [b"img_portada"],
        },
        "hijos": [
            {
                "nombre": "Alonso",
                "secciones": ["=== TAREAS ===\n\nMatemáticas — Entrega: 20/12/2026"],
                "capturas": [b"img_tareas"],
            }
        ],
    }

    with patch("src.summarizer._ahora_mexico", return_value=summarizer.datetime(2026, 12, 15, 17, 30, tzinfo=summarizer.TZ_MEXICO)):
        with patch("src.summarizer.genai.Client", return_value=mock_client_instance):
            resumen = summarizer.resumir_con_gemini(datos_portal)

    assert "Comedor Enero" in resumen
    assert "30 de noviembre" not in resumen