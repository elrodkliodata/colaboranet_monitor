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


def test_resumir_con_gemini_envia_texto_y_capturas(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-api-key")

    mock_response = MagicMock()
    mock_response.text = "*📢 Avisos y Circulares*\n- Sin novedades."

    mock_client_instance = MagicMock()
    mock_client_instance.models.generate_content.return_value = mock_response

    datos_portal = {
        "general": {"secciones": ["=== PORTADA ===\nAviso general"], "capturas": [b"img_portada"]},
        "hijos": [
            {
                "nombre": "Alonso",
                "secciones": ["=== TAREAS ===\nMatemáticas"],
                "capturas": [b"img_tareas"],
            }
        ],
    }

    with patch("src.summarizer.genai.Client", return_value=mock_client_instance):
        resumen = summarizer.resumir_con_gemini(datos_portal)

    assert "Avisos y Circulares" in resumen
    call_kwargs = mock_client_instance.models.generate_content.call_args.kwargs
    contents = call_kwargs["contents"]
    assert any("ALUMNO: Alonso" in str(item) for item in contents)
    # Verifica que se adjuntaron partes binarias JPEG
    partes_binarias = [item for item in contents if hasattr(item, "inline_data")]
    assert len(partes_binarias) == 2
