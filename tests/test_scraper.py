from unittest.mock import AsyncMock, MagicMock
import pytest

from src import scraper


def test_norm_quita_acentos_y_mayusculas():
    assert scraper._norm("  Nicolás  ") == "nicolas"
    assert scraper._norm("EXÁMENES") == "examenes"


@pytest.mark.asyncio
async def test_extract_all_text_incluye_body_e_iframes():
    page = MagicMock()
    page.locator.return_value.inner_text = AsyncMock(return_value="Texto principal")

    frame_vacio = MagicMock()
    frame_vacio.locator.return_value.inner_text = AsyncMock(return_value="   ")

    frame_con_texto = MagicMock()
    frame_con_texto.locator.return_value.inner_text = AsyncMock(return_value="Texto dentro de iframe")

    page.frames = [MagicMock(), frame_vacio, frame_con_texto]

    resultado = await scraper.extract_all_text(page)
    assert "Texto principal" in resultado
    assert "Texto dentro de iframe" in resultado
    assert "   " not in resultado


@pytest.mark.asyncio
async def test_obtener_hijo_activo_detecta_nombre_en_barra():
    page = MagicMock()
    el = MagicMock()
    el.count = AsyncMock(return_value=1)
    el.inner_text = AsyncMock(return_value="Alonso (Tutor)")
    page.locator.return_value.last = el

    activo = await scraper.obtener_hijo_activo(page, ["Alonso", "Nicolás", "Ellis", "Dominic"])
    assert activo == "Alonso"
