import json
import os
import re
import unicodedata
from playwright.async_api import async_playwright, Page

DEFAULT_CACHE_PATH = os.environ.get("COLABORANET_CACHE_PATH", ".cache/mensajes_cache.json")


def _norm(texto: str) -> str:
    """Quita acentos y pasa a minusculas para comparar nombres sin fallos."""
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower().strip())
        if unicodedata.category(c) != "Mn"
    )


def _cargar_cache_mensajes(ruta: str) -> dict[str, dict]:
    """Carga el diccionario {msg_id: {'titulo': ..., 'fecha': ..., 'texto': ...}} desde disco."""
    if not ruta or not os.path.exists(ruta):
        return {}
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _guardar_cache_mensajes(ruta: str, cache: dict[str, dict], max_items: int = 120) -> None:
    """Guarda el cache en disco conservando los ultimos `max_items` mensajes para que no crezca sin limite."""
    if not ruta:
        return
    os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
    if len(cache) > max_items:
        claves_recientes = list(cache.keys())[-max_items:]
        cache = {k: cache[k] for k in claves_recientes}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


async def extract_all_text(page: Page) -> str:
    """Extrae texto visible del documento principal y de posibles iframes."""
    partes = []
    try:
        partes.append(await page.locator("body").inner_text(timeout=5000))
    except Exception:
        pass

    for frame in page.frames[1:]:
        try:
            texto_frame = await frame.locator("body").inner_text(timeout=3000)
            if texto_frame.strip():
                partes.append(texto_frame)
        except Exception:
            continue

    return "\n---\n".join(partes)


async def _scroll_completo(page: Page, pasos: int = 5, salto_px: int = 750) -> None:
    """Recorre la pagina hacia abajo para activar lazy-loading de flyers/imagenes y regresa arriba."""
    for i in range(1, pasos + 1):
        await page.evaluate(f"window.scrollTo(0, {i * salto_px})")
        await page.wait_for_timeout(350)
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(300)


async def login_colaboranet(page: Page, url: str, usuario: str, password: str):
    """Inicia sesion unica en Colegio Vallarta (placeholders 'Usuario', 'Contraseña' y boton 'Entrar')."""
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    await page.wait_for_timeout(1500)

    user_input = page.locator(
        "input[placeholder*='Usuario' i], input[name*='usu' i], input[name*='login' i], input[type='text']"
    ).first
    pass_input = page.locator(
        "input[placeholder*='Contrase' i], input[type='password']"
    ).first

    await user_input.fill(usuario)
    await pass_input.fill(password)

    submit_btn = page.locator(
        "button:has-text('Entrar'), input[value*='Entrar' i], button[type='submit'], input[type='submit']"
    ).first
    await submit_btn.click()
    await page.wait_for_load_state("networkidle", timeout=35000)
    await page.wait_for_timeout(2000)


async def obtener_hijo_activo(page: Page, lista_hijos: list[str]) -> str | None:
    """Detecta que hijo esta activo arriba a la derecha, ej: 'Alonso (Tutor)'."""
    try:
        tutor_el = page.locator("a:has-text('(Tutor)'), span:has-text('(Tutor)'), div:has-text('(Tutor)')").last
        if await tutor_el.count() > 0:
            texto_barra = await tutor_el.inner_text(timeout=3000)
            for h in lista_hijos:
                if _norm(h) in _norm(texto_barra):
                    return h
    except Exception:
        pass
    return None


async def cambiar_a_hijo(page: Page, nombre_objetivo: str, lista_hijos: list[str]) -> bool:
    """Cambia de hijo buscando directamente el enlace 'Cambiar a <Nombre>' en el DOM."""
    activo = await obtener_hijo_activo(page, lista_hijos)
    if activo and _norm(activo) == _norm(nombre_objetivo):
        print(f"   ↳ {nombre_objetivo} ya es el perfil activo.")
        return True

    enlaces = page.locator("a")
    total = await enlaces.count()
    for i in range(total):
        el = enlaces.nth(i)
        try:
            txt = (await el.inner_text(timeout=1000)).strip()
        except Exception:
            continue
        if "cambiar a" in _norm(txt) and _norm(nombre_objetivo) in _norm(txt):
            href = await el.get_attribute("href")
            if href and not href.startswith("#") and not href.lower().startswith("javascript"):
                if not href.startswith("http"):
                    base = "https://www.colaboranet.com/vallarta/"
                    href = base + href.lstrip("/")
                await page.goto(href, wait_until="networkidle", timeout=30000)
            else:
                await el.dispatch_event("click")
                await page.wait_for_load_state("networkidle", timeout=30000)
            await page.wait_for_timeout(2000)
            print(f"   ↳ Cambiado exitosamente a: {nombre_objetivo} ({txt})")
            return True

    print(f"⚠️ No se encontró 'Cambiar a {nombre_objetivo}' en el menú superior.")
    return False


async def ir_a_menu_lateral(page: Page, nombre_seccion: str, pasos_scroll: int = 2) -> tuple[str, bytes]:
    """Hace clic en una opcion del menu azul izquierdo ('Portada', 'Mensajes', 'Tareas', 'Exámenes')."""
    selector = (
        f"nav a:has-text('{nombre_seccion}'), "
        f"aside a:has-text('{nombre_seccion}'), "
        f"ul a:has-text('{nombre_seccion}'), "
        f"a:has-text('{nombre_seccion}')"
    )
    enlaces = page.locator(selector)
    total = await enlaces.count()

    for idx in range(total):
        el = enlaces.nth(idx)
        try:
            if await el.is_visible():
                box = await el.bounding_box()
                if box and box["x"] < 320:
                    await el.click(timeout=8000)
                    await page.wait_for_load_state("networkidle", timeout=20000)
                    await page.wait_for_timeout(1800)
                    break
        except Exception:
            continue

    await _scroll_completo(page, pasos=pasos_scroll)

    texto = await extract_all_text(page)
    captura = await page.screenshot(full_page=True, type="jpeg", quality=75)
    return texto, captura


def _construir_url_detalle_mensaje(url_actual: str, href: str) -> str:
    """Normaliza un href de detalle (ej. '#psMode=CMMsgDetail&pIdMsg=18155514...') a URL navegable."""
    href = href.strip()
    if href.startswith("http://") or href.startswith("https://"):
        return href
    base_sin_hash = url_actual.split("#", 1)[0]
    if href.startswith("#"):
        return f"{base_sin_hash}{href}"
    base_portal = "https://www.colaboranet.com/vallarta/"
    return base_portal + href.lstrip("/")


async def _descubrir_mensajes_en_bandeja(page: Page, max_mensajes: int = 10) -> list[dict]:
    """
    Busca en el DOM de la bandeja de Mensajes enlaces o elementos con `CMMsgDetail` o `pIdMsg`.
    Devuelve una lista ordenada de dicts: [{'id': '18155514', 'href': '...', 'resumen': '...'}].
    """
    script = """
    () => {
        const encontrados = [];
        const vistos = new Set();
        const candidatos = document.querySelectorAll('a[href], tr[onclick], div[onclick], li[onclick], [data-idmsg], [data-id]');

        for (const el of candidatos) {
            const href = el.getAttribute('href') || '';
            const onclick = el.getAttribute('onclick') || '';
            const combinado = `${href} ${onclick}`;

            let msgId = el.getAttribute('data-idmsg') || '';
            const matchId = combinado.match(/pIdMsg=(\\d+)/i);
            if (!msgId && matchId) {
                msgId = matchId[1];
            }
            const esDetalle = /CMMsgDetail/i.test(combinado) || Boolean(msgId);
            if (!esDetalle) continue;

            let destino = '';
            if (/CMMsgDetail|pIdMsg=/i.test(href)) {
                destino = href;
            } else {
                const mHash = onclick.match(/(#?psMode=CMMsgDetail[^'"\\s)]+)/i);
                if (mHash) {
                    destino = mHash[1].startsWith('#') ? mHash[1] : '#' + mHash[1];
                }
            }

            const clave = msgId || destino;
            if (!clave || vistos.has(clave)) continue;
            vistos.add(clave);

            const resumen = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 180);
            encontrados.push({ id: String(clave), href: destino, resumen });
        }
        return encontrados;
    }
    """
    try:
        items = await page.evaluate(script)
        if isinstance(items, list):
            return items[:max_mensajes]
    except Exception:
        pass
    return []


async def extraer_mensajes_detallados(
    page: Page,
    cache_mensajes: dict[str, dict],
    max_mensajes: int = 8,
) -> tuple[str, bytes]:
    """
    Abre la bandeja de Mensajes, detecta los `max_mensajes` mas recientes y:
    - Si un `pIdMsg` ya esta en `cache_mensajes`, reutiliza su texto completo sin hacer clic.
    - Si es nuevo, entra al detalle, extrae el cuerpo completo y lo guarda en `cache_mensajes`.
    Devuelve el texto consolidado (bandeja + detalles completos) y la captura de la bandeja.
    """
    txt_bandeja, img_bandeja = await ir_a_menu_lateral(page, "Mensajes", pasos_scroll=2)
    url_bandeja = page.url
    items = await _descubrir_mensajes_en_bandeja(page, max_mensajes=max_mensajes)

    if not items:
        return txt_bandeja, img_bandeja

    bloques_detalle: list[str] = []
    nuevos_abiertos = 0
    reutilizados = 0

    for item in items:
        msg_id = str(item.get("id", "")).strip()
        href = str(item.get("href", "")).strip()
        resumen_lista = str(item.get("resumen", "")).strip()
        if not msg_id:
            continue

        if msg_id in cache_mensajes and cache_mensajes[msg_id].get("texto"):
            reutilizados += 1
            bloques_detalle.append(
                f"--- DETALLE MENSAJE (ID {msg_id}) ---\n{cache_mensajes[msg_id]['texto']}"
            )
            continue

        if not href:
            continue

        try:
            url_detalle = _construir_url_detalle_mensaje(url_bandeja, href)
            await page.goto(url_detalle, wait_until="networkidle", timeout=25000)
            await page.wait_for_timeout(1500)
            texto_completo = (await extract_all_text(page)).strip()

            # Limpia menu lateral repetido si viene al principio para ahorrar tokens
            texto_limpio = re.sub(r"\n{3,}", "\n\n", texto_completo)
            if texto_limpio:
                cache_mensajes[msg_id] = {
                    "resumen": resumen_lista,
                    "texto": texto_limpio,
                }
                nuevos_abiertos += 1
                bloques_detalle.append(f"--- DETALLE MENSAJE (ID {msg_id}) ---\n{texto_limpio}")
        except Exception as exc:
            print(f"   ⚠️ No se pudo abrir el detalle del mensaje {msg_id}: {exc}")

    if nuevos_abiertos > 0:
        # Regresamos a una vista limpia si navegamos a detalles
        try:
            await page.goto(url_bandeja, wait_until="networkidle", timeout=20000)
            await page.wait_for_timeout(1000)
        except Exception:
            pass

    print(
        f"   📬 Mensajes recientes: {len(items)} detectados "
        f"({nuevos_abiertos} abiertos nuevos, {reutilizados} leídos de caché)."
    )

    if not bloques_detalle:
        return txt_bandeja, img_bandeja

    consolidado = (
        f"{txt_bandeja}\n\n"
        "=== CUERPO COMPLETO DE MENSAJES RECIENTES ===\n\n"
        + "\n\n".join(bloques_detalle)
    )
    return consolidado, img_bandeja


async def recolectar_sesion_unica(
    config: dict,
    solo_hijo: str | None = None,
    save_debug_dir: str | None = None,
    cache_path: str | None = DEFAULT_CACHE_PATH,
    max_mensajes_por_bandeja: int = 8,
) -> dict:
    """
    Inicia UNA sola sesion:
    1) Captura Portada (con scroll completo para flyers) y Mensajes generales (abriendo detalles nuevos).
    2) Recorre cada hijo usando 'Cambiar a <Nombre>' y extrae sus Mensajes propios, Tareas y Examenes.
    3) Persiste el cache de mensajes por `pIdMsg` para no re-abrir en futuras corridas lo ya extraido.
    """
    lista_hijos: list[str] = config["hijos"]
    hijos_a_revisar = [
        h for h in lista_hijos
        if (solo_hijo is None or _norm(h) == _norm(solo_hijo))
    ]

    cache_mensajes = _cargar_cache_mensajes(cache_path) if cache_path else {}
    ids_incluidos_en_general: set[str] = set()

    resultado = {
        "general": {"secciones": [], "capturas": []},
        "hijos": [],
    }

    if save_debug_dir:
        os.makedirs(save_debug_dir, exist_ok=True)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context(viewport={"width": 1366, "height": 900}, locale="es-MX")
        page = await context.new_page()

        try:
            print("🔐 Iniciando sesión única en Colaboranet Colegio Vallarta...")
            await login_colaboranet(page, config["login_url"], config["usuario"], config["password"])

            print("📰 Capturando Portada (Circulares / Flyers con scroll completo)...")
            txt_portada, img_portada = await ir_a_menu_lateral(page, "Portada", pasos_scroll=6)
            resultado["general"]["secciones"].append(f"=== PORTADA Y CIRCULARES ===\n{txt_portada}")
            resultado["general"]["capturas"].append(img_portada)

            activo_inicial = await obtener_hijo_activo(page, lista_hijos)
            etiqueta_inicial = f" (vista inicial: {activo_inicial})" if activo_inicial else ""
            print(f"📩 Capturando bandeja y detalle de Mensajes{etiqueta_inicial}...")
            txt_mensajes, img_mensajes = await extraer_mensajes_detallados(
                page,
                cache_mensajes=cache_mensajes,
                max_mensajes=max_mensajes_por_bandeja,
            )
            for m_id in re.findall(r"DETALLE MENSAJE \(ID ([^)]+)\)", txt_mensajes):
                ids_incluidos_en_general.add(m_id)

            resultado["general"]["secciones"].append(f"=== MENSAJES GENERALES ===\n{txt_mensajes}")
            resultado["general"]["capturas"].append(img_mensajes)

            if save_debug_dir:
                with open(os.path.join(save_debug_dir, "00_general_portada.jpg"), "wb") as f:
                    f.write(img_portada)
                with open(os.path.join(save_debug_dir, "01_general_mensajes.jpg"), "wb") as f:
                    f.write(img_mensajes)

            if activo_inicial and any(_norm(activo_inicial) == _norm(h) for h in hijos_a_revisar):
                hijos_ordenados = [activo_inicial] + [
                    h for h in hijos_a_revisar if _norm(h) != _norm(activo_inicial)
                ]
            else:
                hijos_ordenados = hijos_a_revisar

            for idx, nombre_hijo in enumerate(hijos_ordenados, start=1):
                print(f"👦 [{idx}/{len(hijos_ordenados)}] Revisando sección de: {nombre_hijo}...")
                await cambiar_a_hijo(page, nombre_hijo, lista_hijos)

                datos_hijo = {"nombre": nombre_hijo, "secciones": [], "capturas": []}

                # Si no es el hijo inicial, revisamos su bandeja de Mensajes por si tiene mensajes propios de su grado
                if not (activo_inicial and _norm(nombre_hijo) == _norm(activo_inicial)):
                    txt_msg_hijo, _ = await extraer_mensajes_detallados(
                        page,
                        cache_mensajes=cache_mensajes,
                        max_mensajes=max_mensajes_por_bandeja,
                    )
                    # Evita duplicar bloques ya enviados en general para no inflar el prompt
                    bloques_exclusivos = []
                    for bloque in txt_msg_hijo.split("--- DETALLE MENSAJE "):
                        if not bloque.startswith("(ID "):
                            continue
                        m = re.match(r"\(ID ([^)]+)\)", bloque)
                        if m and m.group(1) not in ids_incluidos_en_general:
                            bloques_exclusivos.append("--- DETALLE MENSAJE " + bloque.strip())
                    if bloques_exclusivos:
                        datos_hijo["secciones"].append(
                            f"=== MENSAJES DE {nombre_hijo.upper()} ===\n\n" + "\n\n".join(bloques_exclusivos)
                        )

                txt_tareas, img_tareas = await ir_a_menu_lateral(page, "Tareas", pasos_scroll=3)
                datos_hijo["secciones"].append(f"=== TAREAS DE {nombre_hijo.upper()} ===\n{txt_tareas}")
                datos_hijo["capturas"].append(img_tareas)

                txt_exam, img_exam = await ir_a_menu_lateral(page, "Exámenes", pasos_scroll=2)
                datos_hijo["secciones"].append(f"=== EXÁMENES DE {nombre_hijo.upper()} ===\n{txt_exam}")
                datos_hijo["capturas"].append(img_exam)

                if save_debug_dir:
                    slug = _norm(nombre_hijo).replace(" ", "_")
                    with open(os.path.join(save_debug_dir, f"{idx:02d}_{slug}_tareas.jpg"), "wb") as f:
                        f.write(img_tareas)
                    with open(os.path.join(save_debug_dir, f"{idx:02d}_{slug}_examenes.jpg"), "wb") as f:
                        f.write(img_exam)

                resultado["hijos"].append(datos_hijo)

        finally:
            if cache_path:
                _guardar_cache_mensajes(cache_path, cache_mensajes)
            await context.close()
            await browser.close()

    return resultado