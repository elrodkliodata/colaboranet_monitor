import json
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from src import main


@pytest.mark.asyncio
async def test_main_flujo_completo_llama_a_scraper_summarizer_y_notifier(monkeypatch, sample_config):
    monkeypatch.setenv("COLABORANET_CONFIG", json.dumps(sample_config))

    datos_falsos = {"general": {"secciones": [], "capturas": []}, "hijos": []}
    resumen_falso = "*📢 Avisos y Circulares*\n- Prueba."

    with (
        patch("src.main.recolectar_sesion_unica", new=AsyncMock(return_value=datos_falsos)) as mock_scrape,
        patch("src.main.resumir_con_gemini", return_value=resumen_falso) as mock_sum,
        patch("src.main.enviar_notificaciones") as mock_notif,
    ):
        await main.main()

    mock_scrape.assert_awaited_once_with(sample_config, solo_hijo=None)
    mock_sum.assert_called_once_with(datos_falsos)
    mock_notif.assert_called_once_with(resumen_falso, sample_config["notificaciones"])


@pytest.mark.asyncio
async def test_main_lanza_error_si_falta_colaboranet_config(monkeypatch):
    monkeypatch.delenv("COLABORANET_CONFIG", raising=False)

    with pytest.raises(ValueError, match="COLABORANET_CONFIG"):
        await main.main()


@pytest.mark.asyncio
async def test_main_pasa_dict_vacio_si_no_hay_seccion_notificaciones(monkeypatch):
    cfg_sin_notif = {
        "login_url": "https://www.colaboranet.com/vallarta/",
        "usuario": "tutor.prueba",
        "password": "secret_password",
        "hijos": ["Alonso"],
    }
    monkeypatch.setenv("COLABORANET_CONFIG", json.dumps(cfg_sin_notif))

    with (
        patch("src.main.recolectar_sesion_unica", new=AsyncMock(return_value={})),
        patch("src.main.resumir_con_gemini", return_value="Resumen"),
        patch("src.main.enviar_notificaciones") as mock_notif,
    ):
        await main.main()

    mock_notif.assert_called_once_with("Resumen", {})