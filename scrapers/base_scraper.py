"""
Módulo: scrapers/base_scraper.py
Base asíncrona: un navegador por portal y varias pestañas trabajando a la vez.

Cada portal solo define cómo descubrir enlaces (_descubrir) y cómo leer una oferta (_leer_detalle).
"""
import asyncio
import time
from typing import Callable, Dict, List, Optional

from loguru import logger
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from playwright_stealth import stealth_async

# Publicidad y métricas: no aportan texto a la oferta.
# Se bloquean con opciones de Chromium y no con page.route(), porque route() desactiva la caché
# del navegador y obliga a descargar de nuevo todo el código del portal en cada oferta.
DOMINIOS_BLOQUEADOS = [
    "*.google-analytics.com", "*.googletagmanager.com", "*.doubleclick.net", "*.googlesyndication.com",
    "*.googleadservices.com", "connect.facebook.net", "*.hotjar.com", "*.criteo.com", "*.criteo.net",
    "*.clarity.ms", "accounts.google.com", "*.newrelic.com", "*.nr-data.net",
]


class PortalSaturado(Exception):
    """El portal respondió 429/999: pide que bajemos el ritmo."""


class BaseScraper:
    plataforma = ""
    PESTANAS = 4          # ofertas que se leen a la vez
    INTERVALO = 0.0       # segundos mínimos entre una petición y la siguiente
    ESPERA_SATURADO = 8   # segundos que se detiene todo el portal si pide bajar el ritmo

    def __init__(self):
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._pestanas: Optional[asyncio.Queue] = None
        self._pausa_hasta = 0.0
        self._turno = 0.0
        self.conocidas: Dict[str, dict] = {}  # link -> fila ya guardada en Sheets
        self.logger = logger

    # ------------------------------------------------------------------ navegador
    async def iniciar_navegador(self, headless: bool = True):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=headless,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-blink-features=AutomationControlled",
                "--disable-web-security",
                "--blink-settings=imagesEnabled=false",
                "--host-rules=" + ",".join(f"MAP {d} 127.0.0.1:9" for d in DOMINIOS_BLOQUEADOS),
            ],
        )
        self.context = await self.browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            locale="es-PE",
            timezone_id="America/Lima",
        )
        self.page = await self._nueva_pestana()
        self._pestanas = asyncio.Queue()
        for pestana in await asyncio.gather(*(self._nueva_pestana() for _ in range(self.PESTANAS))):
            self._pestanas.put_nowait(pestana)
        self.logger.info(f"✅ {self.plataforma}: navegador listo con {self.PESTANAS} pestañas")

    async def _nueva_pestana(self) -> Page:
        pagina = await self.context.new_page()
        await stealth_async(pagina)
        await pagina.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.chrome = { runtime: {} };
        """)
        return pagina

    async def cerrar_navegador(self):
        try:
            if self.context:
                await self.context.close()
            if self.browser:
                await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
        except Exception as e:
            self.logger.error(f"❌ {self.plataforma}: error al cerrar el navegador: {e}")

    # ------------------------------------------------------------------ navegación
    async def navegar_a(self, pagina: Page, url: str, timeout: int = 20000):
        while (espera := max(self._pausa_hasta, self._turno) - time.monotonic()) > 0:
            await asyncio.sleep(espera)
        self._turno = time.monotonic() + self.INTERVALO
        respuesta = await pagina.goto(url, wait_until="domcontentloaded", timeout=timeout)
        if respuesta and respuesta.status in (429, 999):
            if time.monotonic() >= self._pausa_hasta:
                self.logger.warning(f"⏸️ {self.plataforma} pide bajar el ritmo: pausa de {self.ESPERA_SATURADO}s")
            self._pausa_hasta = time.monotonic() + self.ESPERA_SATURADO
            raise PortalSaturado(f"HTTP {respuesta.status}")

    async def debug_snapshot(self, nombre: str):
        """Guarda evidencia (artifact scraper-debug-artifacts) cuando un listado falla."""
        try:
            await self.page.screenshot(path=f"{nombre}.png")
            with open(f"{nombre}.html", "w", encoding="utf-8") as f:
                f.write(await self.page.content())
        except Exception as e:
            self.logger.debug(f"No se pudo guardar snapshot: {e}")

    # ------------------------------------------------------------------ a definir por portal
    async def _descubrir(self, limite: int, puesto: str, lugar: str,
                         filtro: Optional[Callable], vistas: set) -> List[dict]:
        """Devuelve hasta `limite` candidatos {'link', 'titulo'} en el orden del portal."""
        raise NotImplementedError

    async def _leer_detalle(self, pagina: Page, candidato: dict) -> str:
        """Devuelve el texto de una oferta."""
        raise NotImplementedError

    # ------------------------------------------------------------------ flujo común
    async def _extraer(self, candidato: dict) -> Optional[dict]:
        previa = self.conocidas.get(candidato["link"])
        if previa:  # ya se leyó otro día: no hace falta volver a abrirla
            return {
                "link_oferta": candidato["link"],
                "plataforma_origen": self.plataforma,
                "texto_crudo": previa["descripcion_breve"],
                "titulo_puesto": candidato["titulo"],
                "fila_previa": previa,
            }
        pagina = await self._pestanas.get()
        try:
            for _ in range(3):
                try:
                    texto = (await self._leer_detalle(pagina, candidato) or "")[:4000]
                    if len(texto) > 50:
                        return {
                            "link_oferta": candidato["link"],
                            "plataforma_origen": self.plataforma,
                            "texto_crudo": texto,
                            "titulo_puesto": candidato["titulo"],
                        }
                    return None
                except PortalSaturado:
                    continue  # navegar_a ya dejó la pausa puesta
                except Exception as e:
                    self.logger.debug(f"{self.plataforma}: reintentando {candidato['titulo'][:30]}: {e}")
            self.logger.warning(f"⚠️ {self.plataforma}: no se pudo leer '{candidato['titulo'][:40]}'")
            return None
        finally:
            self._pestanas.put_nowait(pagina)

    async def recolectar_ofertas(self, limite_ofertas: int = 10, puesto: str = "", lugar: str = "",
                                 filtro_relevancia_cb: Optional[Callable] = None,
                                 urls_existentes: Optional[set] = None,
                                 validador: Optional[Callable] = None) -> List[dict]:
        """
        Junta hasta `limite_ofertas` ofertas válidas, respetando el orden del portal.
        Descubre el doble de enlaces como reserva, pero solo abre los de reserva si hacen falta.
        """
        vistas = urls_existentes if urls_existentes is not None else set()
        candidatos = []
        for intentos_restantes in (2, 1, 0):
            try:
                candidatos = await self._descubrir(limite_ofertas * 2, puesto, lugar, filtro_relevancia_cb, vistas)
                break
            except Exception as e:
                if intentos_restantes:
                    continue
                self.logger.error(f"❌ {self.plataforma}: falló el listado de '{puesto}': {e}")
                await self.debug_snapshot(f"error_{self.plataforma.lower()}")
                return []

        ofertas, siguiente = [], 0
        while len(ofertas) < limite_ofertas and siguiente < len(candidatos):
            lote = candidatos[siguiente:siguiente + limite_ofertas - len(ofertas)]
            siguiente += len(lote)
            vistas.update(c["link"] for c in lote)  # solo se marcan las que realmente se abren
            for oferta in await asyncio.gather(*(self._extraer(c) for c in lote)):
                if oferta and (validador is None or validador(oferta, puesto)):
                    ofertas.append(oferta)
        return ofertas
