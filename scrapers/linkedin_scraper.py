"""
Módulo: scrapers/linkedin_scraper.py
"""
import re
from urllib.parse import unquote

from scrapers.base_scraper import BaseScraper
from utils.time_parser import calcular_dias_antiguedad
from utils.url_cleaner import normalizar_termino_busqueda

SELECTOR_TARJETA = "a.base-card__full-link, a.job-search-card__title"
SELECTOR_DETALLE = "div.show-more-less-html__markup, div.description__text, section.core-section-container"
MAX_SCROLLS = 3


class LinkedInScraper(BaseScraper):
    plataforma = "LinkedIn"
    # LinkedIn responde 429 si recibe ráfagas: ir a ritmo parejo termina siendo más rápido
    PESTANAS = 2
    INTERVALO = 1.5

    async def _descubrir(self, limite, puesto, lugar, filtro, vistas):
        q_puesto = normalizar_termino_busqueda(puesto)["slug_mas"]
        q_lugar = normalizar_termino_busqueda(lugar)["slug_mas"]
        # f_TPR=r2592000: últimos 30 días
        url = f"https://pe.linkedin.com/jobs/search?keywords={q_puesto}&location={q_lugar}&f_TPR=r2592000"
        self.logger.info(f"📄 LinkedIn -> {url}")
        await self.navegar_a(self.page, url)
        try:
            await self.page.wait_for_selector(SELECTOR_TARJETA, state="attached", timeout=5000)
        except Exception:
            self.logger.warning(f"⚠️ LinkedIn no mostró ofertas para '{puesto}' ({self.page.url[:70]})")
            return []

        candidatos = []
        for scroll in range(MAX_SCROLLS + 1):
            tarjetas = await self.page.eval_on_selector_all(
                SELECTOR_TARJETA, "els => els.map(el => ({href: el.href, texto: el.innerText.trim()}))"
            )
            candidatos, links = [], set()
            for tarjeta in tarjetas:
                link = (tarjeta["href"] or "").split("?")[0]
                if not link or link in vistas or link in links:
                    continue
                if calcular_dias_antiguedad(tarjeta["texto"]) > 45:
                    continue
                links.add(link)
                candidatos.append({"link": link, "titulo": tarjeta["texto"].split("\n")[0]})
                if len(candidatos) >= limite:
                    return candidatos
            if scroll < MAX_SCROLLS:  # solo se baja si faltan ofertas
                await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await self.page.wait_for_timeout(1000)
        return candidatos

    async def _leer_detalle(self, pagina, candidato):
        link = candidato["link"]
        await self.navegar_a(pagina, link)
        try:
            cuerpo = pagina.locator(SELECTOR_DETALLE).first
            await cuerpo.wait_for(state="visible", timeout=5000)
            texto = await cuerpo.inner_text()
        except Exception:
            texto = await pagina.inner_text("body", timeout=2500)

        # La empresa viene en la URL: .../jobs/view/<puesto>-at-<empresa>-<id>
        empresa = re.search(r"-at-(.*?)-\d+$", link)
        if empresa:
            nombre = unquote(empresa.group(1)).replace("-", " ").title()
            texto = f"Somos {nombre}.\n\n{texto[:4000]}"
        return texto
