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


def test_cache_mensajes_guardar_cargar_y_manejo_errores(tmp_path):
    assert scraper._cargar_cache_mensajes("") == {}
    assert scraper._cargar_cache_mensajes(str(tmp_path / "no_existe.json")) == {}

    corrupto = tmp_path / "corrupto.json"
    corrupto.write_text("{json_invalido", encoding="utf-8")
    assert scraper._cargar_cache_mensajes(str(corrupto)) == {}

    scraper._guardar_cache_mensajes("", {"1": {"texto": "x"}})

    ruta = str(tmp_path / "cache" / "mensajes.json")
    datos = {str(i): {"resumen": f"Msg {i}", "texto": f"Cuerpo {i}"} for i in range(10)}
    scraper._guardar_cache_mensajes(ruta, datos, max_items=5)

    cargado = scraper._cargar_cache_mensajes(ruta)
    assert len(cargado) == 5
    assert "9" in cargado
    assert "0" not in cargado


def test_construir_url_detalle_mensaje_variantes():
    base = "https://www.colaboranet.com/vallarta/index.php?psMode=ax#psMode=CMMsgList"
    assert (
        scraper._construir_url_detalle_mensaje(base, "#psMode=CMMsgDetail&pIdMsg=18155514")
        == "https://www.colaboranet.com/vallarta/index.php?psMode=ax#psMode=CMMsgDetail&pIdMsg=18155514"
    )
    assert (
        scraper._construir_url_detalle_mensaje(base, "https://otro.com/msg")
        == "https://otro.com/msg"
    )
    assert (
        scraper._construir_url_detalle_mensaje(base, "detalle.php?id=9")
        == "https://www.colaboranet.com/vallarta/detalle.php?id=9"
    )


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
async def test_extraer_mensajes_detallados_usa_cache_abre_nuevos_y_maneja_errores():
    menu_item = _make_locator_item(text="Mensajes", visible=True, box={"x": 40, "y": 120, "width": 100, "height": 25})
    page = MagicMock()
    page.url = "https://www.colaboranet.com/vallarta/index.php?psMode=ax#psMode=CMMsgList"
    page.frames = [MagicMock()]

    async def goto_side_effect(url, **kwargs):
        if "pIdMsg=333" in url:
            raise RuntimeError("Timeout abriendo detalle")

    page.goto = AsyncMock(side_effect=goto_side_effect)
    page.wait_for_timeout = AsyncMock()
    page.wait_for_load_state = AsyncMock()
    page.screenshot = AsyncMock(return_value=b"img-bandeja")

    async def evaluate_side_effect(script):
        if "querySelectorAll" in script:
            return [
                {"id": "", "href": "", "resumen": "Vacio"},
                {"id": "111", "href": "#psMode=CMMsgDetail&pIdMsg=111", "resumen": "Ya en cache"},
                {"id": "222", "href": "#psMode=CMMsgDetail&pIdMsg=222", "resumen": "Proyecto Exposición"},
                {"id": "333", "href": "#psMode=CMMsgDetail&pIdMsg=333", "resumen": "Falla al abrir"},
                {"id": "444", "href": "", "resumen": "Sin href"},
            ]
        return None

    page.evaluate = AsyncMock(side_effect=evaluate_side_effect)

    body_loc = MagicMock()
    body_loc.inner_text = AsyncMock(
        side_effect=[
            "Lista de bandeja de entrada",
            "PROYECTO : EXPOSICIÓN.\n\n\nLas exposiciones serán lunes, martes y miércoles.",
        ]
    )

    page.locator.side_effect = lambda sel: body_loc if sel == "body" else _make_collection_locator([menu_item])

    cache = {"111": {"resumen": "Ya en cache", "texto": "Texto guardado previamente en cache"}}
    texto_consolidado, captura = await scraper.extraer_mensajes_detallados(page, cache_mensajes=cache, max_mensajes=6)

    assert captura == b"img-bandeja"
    assert "Texto guardado previamente en cache" in texto_consolidado
    assert "PROYECTO : EXPOSICIÓN." in texto_consolidado
    assert "222" in cache
    assert "333" not in cache


@pytest.mark.asyncio
async def test_recolectar_sesion_unica_con_multiples_hijos_y_deduplicacion(tmp_path):
    menu_item = _make_locator_item(text="Portada", visible=True, box={"x": 50, "y": 100, "width": 120, "height": 30})
    link_nicolas = _make_locator_item(text="Cambiar a Nicolás", href="cambio.php?id=2")

    tutor_el = MagicMock()
    tutor_el.count = AsyncMock(return_value=1)
    tutor_el.inner_text = AsyncMock(return_value="Alonso (Tutor)")

    page = MagicMock()
    page.url = "https://www.colaboranet.com/vallarta/index.php?psMode=ax"
    page.frames = [MagicMock()]
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.wait_for_load_state = AsyncMock()
    page.screenshot = AsyncMock(return_value=b"jpeg-bytes")

    llamadas_bandeja = {"n": 0}

    async def evaluate_side_effect(script):
        if "querySelectorAll" in script:
            llamadas_bandeja["n"] += 1
            if llamadas_bandeja["n"] == 1:
                # Bandeja inicial (Alonso): mensaje común 100
                return [{"id": "100", "href": "#psMode=CMMsgDetail&pIdMsg=100", "resumen": "Común"}]
            # Bandeja de Nicolás: mensaje común 100 (en caché) + mensaje exclusivo 200
            return [
                {"id": "100", "href": "#psMode=CMMsgDetail&pIdMsg=100", "resumen": "Común"},
                {"id": "200", "href": "#psMode=CMMsgDetail&pIdMsg=200", "resumen": "Exclusivo Nicolás"},
            ]
        return None

    page.evaluate = AsyncMock(side_effect=evaluate_side_effect)

    body_loc = MagicMock()
    body_loc.inner_text = AsyncMock(return_value="Contenido de prueba del mensaje")
    body_loc.last = tutor_el

    def locator_side_effect(selector):
        if selector == "body":
            return body_loc
        if "(Tutor)" in selector:
            m = MagicMock()
            m.last = tutor_el
            return m
        if selector == "a":
            return _make_collection_locator([link_nicolas])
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
        "hijos": ["Alonso", "Nicolás"],
    }
    cache_file = tmp_path / "cache" / "mensajes_cache.json"

    with patch("src.scraper.async_playwright", return_value=FakeAsyncPlaywright()):
        res = await scraper.recolectar_sesion_unica(
            cfg,
            save_debug_dir=str(tmp_path),
            cache_path=str(cache_file),
        )

    assert len(res["general"]["secciones"]) == 2
    assert len(res["hijos"]) == 2
    # Nicolás recibe su sección exclusiva con ID 200 sin duplicar el ID 100
    secciones_nicolas = "\n".join(res["hijos"][1]["secciones"])
    assert "MENSAJES DE NICOLÁS" in secciones_nicolas
    assert "(ID 200)" in secciones_nicolas
    assert "(ID 100)" not in secciones_nicolas
    assert cache_file.exists()
    context.close.assert_awaited_once()
    browser.close.assert_awaited_once()