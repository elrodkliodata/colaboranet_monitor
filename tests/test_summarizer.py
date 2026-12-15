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


def test_es_bloque_vigente_filtra_vencidos_y_conserva_vigentes_o_sin_fecha():
    hoy = date(2026, 12, 14)
    assert summarizer.es_bloque_vigente("Español — Entrega: 10/12/2026", hoy) is False
    assert summarizer.es_bloque_vigente("Matemáticas — Entrega: 15/12/2026", hoy) is True
    assert summarizer.es_bloque_vigente("Ciencias — Entrega: 14/12/2026", hoy) is True
    assert summarizer.es_bloque_vigente("Aviso de lectura — Traer cuaderno", hoy) is True


def test_extraer_fechas_limite_espanol_relativas_e_invalidas():
    ref = date(2026, 12, 14)
    assert summarizer.extraer_fechas_limite("Entrega: 15 de diciembre", ref) == [date(2026, 12, 15)]
    assert summarizer.extraer_fechas_limite("Fecha de entrega hoy", ref) == [date(2026, 12, 14)]
    assert summarizer.extraer_fechas_limite("Entrega mañana sin falta", ref) == [date(2026, 12, 15)]
    assert summarizer.extraer_fechas_limite("Fecha inválida 31/02/2026", ref) == []


def test_filtrar_secciones_vigentes_excluye_tareas_vencidas():
    hoy = date(2026, 12, 14)
    secciones = [
        "=== TAREAS DE ALONSO ===\n\n"
        "Historia — Entrega: 05/12/2026 — Línea del tiempo\n\n"
        "Inglés — Entrega: 18/12/2026 — Responder p. 42 y subir audio en el mensaje"
    ]
    filtradas = summarizer.filtrar_secciones_vigentes(secciones, hoy)
    assert len(filtradas) == 1
    assert "Historia" not in filtradas[0]
    assert "Inglés" in filtradas[0]
    assert "p. 42" in filtradas[0]


def test_filtrar_secciones_vigentes_sin_encabezado_y_todo_vencido():
    hoy = date(2026, 12, 14)
    secciones = [
        "=== TAREAS DE ALONSO ===\n\nTarea vieja — Entrega: 01/12/2026",
        "Recordatorio sin fecha en bloque suelto",
    ]
    filtradas = summarizer.filtrar_secciones_vigentes(secciones, hoy)
    assert filtradas == ["Recordatorio sin fecha en bloque suelto"]


def test_resumir_con_gemini_envia_texto_y_capturas_y_rescate_instrucciones(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-api-key")

    mock_response = MagicMock()
    mock_response.text = "*📢 Avisos y Circulares*\n- Sin novedades."

    mock_client_instance = MagicMock()
    mock_client_instance.models.generate_content.return_value = mock_response

    datos_portal = {
        "general": {
            "secciones": [
                "=== MENSAJES GENERALES ===\n\n"
                "Profa. Laura: Recuerden que la tarea de español incluye resolver páginas 18 y 19 con lápiz."
            ],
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

    with patch("src.summarizer.genai.Client", return_value=mock_client_instance):
        resumen = summarizer.resumir_con_gemini(datos_portal)

    assert "Avisos y Circulares" in resumen
    call_kwargs = mock_client_instance.models.generate_content.call_args.kwargs
    contents = call_kwargs["contents"]
    assert any("páginas 18 y 19" in str(item) for item in contents)
    sys_inst = call_kwargs["config"].system_instruction
    assert "instrucciones" in sys_inst.lower()
    assert "vigente" in sys_inst.lower()
    partes_binarias = [item for item in contents if hasattr(item, "inline_data")]
    assert len(partes_binarias) == 2