"""
Módulo: scrapers/bumeran_scraper.py
"""
from scrapers.base_scraper import BaseScraper
from utils.time_parser import calcular_dias_antiguedad
from utils.url_cleaner import normalizar_termino_busqueda

MAX_PAGINAS = 9
NO_ES_TITULO = ["actualizado", "hace", "promocionado", "nuevo", "días", "horas"]

# Termina apenas aparecen tarjetas o el aviso de "sin resultados"
LISTADO_LISTO = """() => document.querySelector("a[href*='/empleos/']")
    || document.body.innerText.includes('No encontramos lo que')"""

# La oferta está completa cuando React pinta el título de la descripción
OFERTA_LISTA = """() => [...document.querySelectorAll('h2, h3')]
    .some(h => /descripci[oó]n del puesto/i.test(h.innerText))"""


class BumeranScraper(BaseScraper):
    plataforma = "Bumeran"

    @staticmethod
    def _titulo_de_tarjeta(texto: str, respaldo: str) -> str:
        for linea in (l.strip() for l in texto.split("\n")):
            if linea and not any(b in linea.lower() for b in NO_ES_TITULO):
                return linea
        return respaldo

    async def _descubrir(self, limite, puesto, lugar, filtro, vistas):
        slug = normalizar_termino_busqueda(puesto)["slug_guiones"]
        url_base = f"https://www.bumeran.com.pe/empleos-busqueda-{slug}.html"

        candidatos, links = [], set()
        for numero in range(1, MAX_PAGINAS + 1):
            url = url_base if numero == 1 else f"{url_base}?page={numero}"
            self.logger.info(f"📄 Bumeran -> Página {numero}: {url}")
            await self.navegar_a(self.page, url)
            await self.page.wait_for_function(LISTADO_LISTO, timeout=15000)

            tarjetas = await self.page.eval_on_selector_all(
                "a[href*='/empleos/']", "els => els.map(el => ({href: el.href, texto: el.innerText.trim()}))"
            )
            if not tarjetas:
                break
            for tarjeta in tarjetas:
                link = tarjeta["href"]
                if not link or link in vistas or link in links:
                    continue
                if calcular_dias_antiguedad(tarjeta["texto"]) > 45:
                    continue
                links.add(link)
                candidatos.append({"link": link, "titulo": self._titulo_de_tarjeta(tarjeta["texto"], puesto)})
                if len(candidatos) >= limite:
                    return candidatos
        return candidatos

    async def _leer_detalle(self, pagina, candidato):
        await self.navegar_a(pagina, candidato["link"])
        await pagina.wait_for_function(OFERTA_LISTA, timeout=12000)
        # Se lee toda la página: el extractor de empresa se apoya en "Seguir empresa"
        return await pagina.inner_text("body", timeout=2500)
