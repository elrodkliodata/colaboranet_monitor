from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from src import scraper


def _make_locator_item(text: str = "", href: str | None = None, visible: bool = True, box: dict | None = None):
    item = MagicMock()
    item.inner_text = AsyncMock(return_value=text)
    item.get_attribute = AsyncMock(return_value=href)
    item.is_visible = AsyncMock(return_value=visible)
    item.bounding_box = AsyncMock(return_value=box)
    item.click = AsyncMock()
    item.fill = AsyncMock()
    item.dispatch_event = AsyncMock()
    return item


def _make_collection_locator(items: list[MagicMock]):
    col = MagicMock()
    col.count = AsyncMock(return_value=len(items))
    col.nth = MagicMock(side_effect=lambda i: items[i])
    col.first = items[0] if items else MagicMock(fill=AsyncMock(), click=AsyncMock())
    return col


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


@pytest.mark.asyncio
async def test_login_colaboranet_llena_campos_y_envia():
    page = MagicMock()
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.wait_for_load_state = AsyncMock()

    user_el = _make_locator_item()
    pass_el = _make_locator_item()
    btn_el = _make_locator_item()

    def locator_side_effect(selector):
        if "password" in selector or "Contrase" in selector:
            return _make_collection_locator([pass_el])
        if "Entrar" in selector or "submit" in selector:
            return _make_collection_locator([btn_el])
        return _make_collection_locator([user_el])

    page.locator.side_effect = locator_side_effect

    await scraper.login_colaboranet(page, "https://example.com/login", "usuario1", "clave1")

    page.goto.assert_awaited_once_with("https://example.com/login", wait_until="domcontentloaded", timeout=45000)
    user_el.fill.assert_awaited_once_with("usuario1")
    pass_el.fill.assert_awaited_once_with("clave1")
    btn_el.click.assert_awaited_once()


@pytest.mark.asyncio
async def test_cambiar_a_hijo_navega_por_href_y_js():
    page = MagicMock()
    page.goto = AsyncMock()
    page.wait_for_load_state = AsyncMock()
    page.wait_for_timeout = AsyncMock()

    tutor_el = MagicMock()
    tutor_el.count = AsyncMock(return_value=1)
    tutor_el.inner_text = AsyncMock(return_value="Alonso (Tutor)")

    link_href = _make_locator_item(text="Cambiar a Nicolás", href="cambio_hijo.php?id=2")
    link_js = _make_locator_item(text="Cambiar a Ellis", href="javascript:void(0)")

    def locator_side_effect(selector):
        if "(Tutor)" in selector:
            last_mock = MagicMock()
            last_mock.last = tutor_el
            return last_mock
        return _make_collection_locator([link_href, link_js])

    page.locator.side_effect = locator_side_effect

    ok_nicolas = await scraper.cambiar_a_hijo(page, "Nicolás", ["Alonso", "Nicolás", "Ellis"])
    assert ok_nicolas is True
    page.goto.assert_awaited_once()

    ok_ellis = await scraper.cambiar_a_hijo(page, "Ellis", ["Alonso", "Nicolás", "Ellis"])
    assert ok_ellis is True
    link_js.dispatch_event.assert_awaited_once_with("click")


@pytest.mark.asyncio
async def test_recolectar_sesion_unica_con_playwright_mockeado(tmp_path):
    menu_item = _make_locator_item(text="Portada", visible=True, box={"x": 50, "y": 100, "width": 120, "height": 30})
    tutor_el = MagicMock()
    tutor_el.count = AsyncMock(return_value=1)
    tutor_el.inner_text = AsyncMock(return_value="Alonso (Tutor)")

    page = MagicMock()
    page.frames = [MagicMock()]
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.wait_for_load_state = AsyncMock()
    page.evaluate = AsyncMock()
    page.screenshot = AsyncMock(return_value=b"jpeg-bytes")

    body_loc = MagicMock()
    body_loc.inner_text = AsyncMock(return_value="Contenido de prueba")
    body_loc.last = tutor_el

    def locator_side_effect(selector):
        if selector == "body":
            return body_loc
        if "(Tutor)" in selector:
            m = MagicMock()
            m.last = tutor_el
            return m
        if selector == "a":
            return _make_collection_locator([])
        return _make_collection_locator([menu_item])

    page.locator.side_effect = locator_side_effect

    context = MagicMock()
    context.new_page = AsyncMock(return_value=page)
    context.close = AsyncMock()

    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=context)
    browser.close = AsyncMock()

    chromium = MagicMock()
    chromium.launch = AsyncMock(return_value=browser)

    pw_instance = MagicMock()
    pw_instance.chromium = chromium

    class FakeAsyncPlaywright:
        async def __aenter__(self):
            return pw_instance

        async def __aexit__(self, exc_type, exc, tb):
            return False

    cfg = {
        "login_url": "https://www.colaboranet.com/vallarta/",
        "usuario": "user",
        "password": "pwd",
        "hijos": ["Alonso"],
    }

    with patch("src.scraper.async_playwright", return_value=FakeAsyncPlaywright()):
        res = await scraper.recolectar_sesion_unica(cfg, save_debug_dir=str(tmp_path))

    assert len(res["general"]["secciones"]) == 2
    assert len(res["hijos"]) == 1
    assert res["hijos"][0]["nombre"] == "Alonso"
    assert (tmp_path / "00_general_portada.jpg").exists()
    context.close.assert_awaited_once()
    browser.close.assert_awaited_once()