import os
import unicodedata
from playwright.async_api import async_playwright, Page


def _norm(texto: str) -> str:
    """Quita acentos y pasa a minusculas para comparar nombres sin fallos."""
    return "".join(
        c for c in unicodedata.normalize("NFD", texto.lower().strip())
        if unicodedata.category(c) != "Mn"
    )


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

    # En Colaboranet los enlaces 'Cambiar a <Nombre>' ya existen en el HTML del dropdown superior derecho:
    # podemos extraer su href o disparar el clic via JS aunque el menu este cerrado.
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
                # Navegar directo al href del cambio de alumno
                if not href.startswith("http"):
                    base = "https://www.colaboranet.com/vallarta/"
                    href = base + href.lstrip("/")
                await page.goto(href, wait_until="networkidle", timeout=30000)
            else:
                # Si es javascript o requiere click, lo disparamos directo en el DOM
                await el.dispatch_event("click")
                await page.wait_for_load_state("networkidle", timeout=30000)
            await page.wait_for_timeout(2000)
            print(f"   ↳ Cambiado exitosamente a: {nombre_objetivo} ({txt})")
            return True

    print(f"⚠️ No se encontró 'Cambiar a {nombre_objetivo}' en el menú superior.")
    return False

async def ir_a_menu_lateral(page: Page, nombre_seccion: str) -> tuple[str, bytes]:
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

    await page.evaluate("window.scrollTo(0, 400)")
    await page.wait_for_timeout(500)
    await page.evaluate("window.scrollTo(0, 0)")

    texto = await extract_all_text(page)
    captura = await page.screenshot(full_page=True, type="jpeg", quality=75)
    return texto, captura


async def recolectar_sesion_unica(
    config: dict, solo_hijo: str | None = None, save_debug_dir: str | None = None
) -> dict:
    """
    Inicia UNA sola sesion:
    1) Captura Portada (Circulares/Avisos) y Mensajes generales una sola vez.
    2) Recorre cada hijo usando 'Cambiar a <Nombre>' y extrae sus Tareas (y Examenes).
    """
    lista_hijos: list[str] = config["hijos"]
    hijos_a_revisar = [
        h for h in lista_hijos
        if (solo_hijo is None or _norm(h) == _norm(solo_hijo))
    ]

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

            print("📰 Capturando Portada (Circulares / Avisos generales)...")
            txt_portada, img_portada = await ir_a_menu_lateral(page, "Portada")
            resultado["general"]["secciones"].append(f"=== PORTADA Y CIRCULARES ===\n{txt_portada}")
            resultado["general"]["capturas"].append(img_portada)

            print("📩 Capturando bandeja de Mensajes...")
            txt_mensajes, img_mensajes = await ir_a_menu_lateral(page, "Mensajes")
            resultado["general"]["secciones"].append(f"=== MENSAJES GENERALES ===\n{txt_mensajes}")
            resultado["general"]["capturas"].append(img_mensajes)

            if save_debug_dir:
                with open(os.path.join(save_debug_dir, "00_general_portada.jpg"), "wb") as f:
                    f.write(img_portada)
                with open(os.path.join(save_debug_dir, "01_general_mensajes.jpg"), "wb") as f:
                    f.write(img_mensajes)

            activo_inicial = await obtener_hijo_activo(page, lista_hijos)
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

                txt_tareas, img_tareas = await ir_a_menu_lateral(page, "Tareas")
                datos_hijo["secciones"].append(f"=== TAREAS DE {nombre_hijo.upper()} ===\n{txt_tareas}")
                datos_hijo["capturas"].append(img_tareas)

                txt_exam, img_exam = await ir_a_menu_lateral(page, "Exámenes")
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
            await context.close()
            await browser.close()

    return resultado
