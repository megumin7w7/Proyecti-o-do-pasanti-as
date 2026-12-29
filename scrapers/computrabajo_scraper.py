"""
Módulo: scrapers/computrabajo_scraper.py
"""
from scrapers.base_scraper import BaseScraper
from utils.time_parser import calcular_dias_antiguedad
from utils.url_cleaner import normalizar_termino_busqueda

MAX_PAGINAS = 30

# Todo el listado en una sola llamada (la fecha está en la tarjeta <article>)
LEER_LISTADO = """els => els.map(el => ({
    href: el.href,
    titulo: el.innerText.trim(),
    tarjeta: (el.closest('article') || el).innerText
}))"""


class ComputrabajoScraper(BaseScraper):
    plataforma = "Computrabajo"

    async def _descubrir(self, limite, puesto, lugar, filtro, vistas):
        slug_puesto = normalizar_termino_busqueda(puesto)["slug_guiones"]
        slug_lugar = normalizar_termino_busqueda(lugar.replace("-", " "))["slug_guiones"]
        url_base = f"https://pe.computrabajo.com/trabajo-de-{slug_puesto}"
        if slug_lugar:
            url_base += f"-en-{slug_lugar}"

        candidatos, links = [], set()
        for numero in range(1, MAX_PAGINAS + 1):
            self.logger.info(f"📄 Computrabajo -> Página {numero}: {url_base}?p={numero}")
            await self.navegar_a(self.page, f"{url_base}?p={numero}")
            try:
                await self.page.wait_for_selector("a.js-o-link", state="attached", timeout=4000)
            except Exception:
                break  # no hay más páginas

            for item in await self.page.eval_on_selector_all("a.js-o-link", LEER_LISTADO):
                # El '#lc=ListOffers-Score6-0' final cambia con la posición: sin quitarlo se duplican ofertas
                link = (item["href"] or "").split("#")[0]
                titulo = item["titulo"]
                if not link or not titulo or link in vistas or link in links:
                    continue
                if calcular_dias_antiguedad(item["tarjeta"]) > 45:
                    continue
                if filtro and not filtro(titulo, puesto):
                    continue
                links.add(link)
                candidatos.append({"link": link, "titulo": titulo})
                if len(candidatos) >= limite:
                    return candidatos
        return candidatos

    async def _leer_detalle(self, pagina, candidato):
        await self.navegar_a(pagina, candidato["link"])
        try:
            return await pagina.locator(
                "main, section.job-description, div.offer_requirements, .job-description"
            ).first.inner_text(timeout=2500)
        except Exception:
            return await pagina.inner_text("body", timeout=2500)
