"""
Módulo: main.py (Optimizado y Unificado)
Ejecuta el pipeline completo usando los scrapers refactorizados.
Al final de la corrida genera ofertas_latest.xlsx para el dashboard / artifact.
"""
import sys
import os
import time
import hashlib
from datetime import datetime
from typing import Dict, Optional, List
from loguru import logger
import asyncio
import pandas as pd

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from nlp.text_cleaner import TextCleaner
from nlp.ai_extractor import AIExtractor
from storage.sheets_handler import SheetsHandler, SheetsHandlerSimulado
from scrapers.base_scraper import BaseScraper
from scrapers.computrabajo_scraper import ComputrabajoScraper
from scrapers.linkedin_scraper import LinkedInScraper
from scrapers.bumeran_scraper import BumeranScraper
from scrapers.indeed_scraper import IndeedScraperPlaywright
from config.settings import DEST_COLUMNS


def es_titulo_relevante(titulo: str, puesto_buscado: str) -> bool:
    titulo_lower = titulo.lower().strip()
    puesto_lower = puesto_buscado.lower().strip()
    if puesto_lower in titulo_lower:
        return True
    return any(
        gen in titulo_lower
        for gen in ["practicante", "pasante", "trainee", "intern", "prácticas", "estudiante", "apoyo"]
    )


def validar_contenido_semantico(oferta: dict, puesto: str) -> bool:
    DICCIONARIO_AREAS = {
        "marketing": [
            "marketing", "branding", "digital", "seo", "sem", "growth",
            "comunicaciones", "publicidad", "social media",
        ],
        "datos": [
            "data", "datos", "analytics", "analista de datos", "bi",
            "business intelligence", "sql", "power bi", "python", "excel", "dashboard",
        ],
    }
    texto = oferta.get("texto_crudo", "").lower()
    titulo = oferta.get("titulo_puesto", "").lower()
    puesto_normalizado = puesto.lower()

    palabras_clave = [puesto_normalizado]
    if "marketing" in puesto_normalizado:
        palabras_clave.extend(DICCIONARIO_AREAS["marketing"])
    elif any(x in puesto_normalizado for x in ["dato", "data", "analyst"]):
        palabras_clave.extend(DICCIONARIO_AREAS["datos"])
    else:
        palabras_clave.extend(puesto_normalizado.split())

    return any(p in titulo for p in palabras_clave) or any(p in texto for p in palabras_clave)


def categoria_de(puesto: str) -> str:
    return "Marketing" if "marketing" in puesto.lower() else "Data & Analytics"


def reutilizar_oferta(oferta: dict, puesto: str, lugar: str) -> Dict:
    """Arma la fila de una oferta que ya estaba en Sheets, con los datos propios de esta búsqueda."""
    return {
        **oferta["fila_previa"],
        "fecha_scraping": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "titulo_puesto": oferta["titulo_puesto"],
        "departamento": lugar.capitalize(),
        "area_categoria": categoria_de(puesto),
    }


def procesar_oferta_con_nlp(
    oferta: dict, nombre_plataforma: str, lugar: str, cleaner: TextCleaner, extractor: AIExtractor
) -> Optional[Dict]:
    texto_crudo = oferta.get("texto_crudo", "")
    titulo_oferta = oferta.get("titulo_puesto", "No especificado")
    if not texto_crudo or len(texto_crudo) < 50:
        return None

    try:
        texto_limpio = cleaner.limpiar_texto(texto_crudo)
        datos_extraidos = extractor.extraer_datos_oferta(texto_limpio)
        id_unico = hashlib.md5(
            f"{nombre_plataforma}_{oferta.get('link_oferta', '')}".encode()
        ).hexdigest()[:12]
        categoria_hoja = categoria_de(oferta.get("puesto_buscado", ""))

        reqs_raw = datos_extraidos.get("requisitos", [])
        reqs_text = [r.get("texto", "") for r in reqs_raw if r.get("texto")]
        requisitos_comprimidos = "; ".join(reqs_text[:8])

        bens_raw = datos_extraidos.get("beneficios", "")
        bens_list = [b.strip("• \n\r") for b in bens_raw.split("\n") if b.strip() and len(b.strip()) > 5]
        beneficios_comprimidos = "; ".join(bens_list[:5])

        empresa_nlp = datos_extraidos.get("empresa", "No especificada")
        empresa_scraper = oferta.get("empresa_extraida", "")

        if empresa_nlp in ["No especificada", titulo_oferta, ""] and empresa_scraper and len(empresa_scraper) > 3:
            empresa_final = empresa_scraper
        else:
            empresa_final = empresa_nlp

        return {
            "id_oferta": f"{nombre_plataforma[:3].upper()}-{id_unico}",
            "fecha_scraping": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "plataforma_origen": nombre_plataforma,
            "link_oferta": oferta.get("link_oferta", ""),
            "titulo_puesto": titulo_oferta if titulo_oferta else datos_extraidos.get("titulo_puesto", "No especificado"),
            "empresa": empresa_final,
            "modalidad": datos_extraidos.get("modalidad", "Presencial"),
            "disponible_hasta": "-",
            "horario": datos_extraidos.get("horario", "Tiempo Completo"),
            "departamento": lugar.capitalize(),
            "area_categoria": categoria_hoja,
            "descripcion_breve": texto_limpio[:2000],
            "requisitos": requisitos_comprimidos if requisitos_comprimidos else "No especificados",
            "beneficios": beneficios_comprimidos if beneficios_comprimidos else "No especificados",
        }
    except Exception as e:
        logger.error(f"❌ Error NLP: {e}")
        return None


def exportar_excel_corrida(ofertas: List[Dict]) -> Optional[str]:
    """
    Genera ofertas_latest.xlsx y ofertas_YYYYMMDD_HHMM.xlsx en el directorio de trabajo.
    Devuelve la ruta del archivo latest o None si no hay datos.
    """
    if not ofertas:
        logger.warning("⚠️ No hay ofertas para exportar a Excel en esta corrida.")
        return None

    df = pd.DataFrame(ofertas)
    # Orden de columnas estable (las que existan)
    cols = [c for c in DEST_COLUMNS if c in df.columns]
    extras = [c for c in df.columns if c not in cols]
    df = df[cols + extras]

    ts = datetime.now().strftime("%Y%m%d_%H%M")
    path_ts = f"ofertas_{ts}.xlsx"
    path_latest = "ofertas_latest.xlsx"

    df.to_excel(path_ts, index=False, engine="openpyxl")
    df.to_excel(path_latest, index=False, engine="openpyxl")
    logger.info(f"📁 Excel generado: {path_latest} y {path_ts} ({len(df)} filas)")
    return path_latest


async def procesar_portal(scraper, busquedas, limite, usar_nlp, cleaner, extractor, storage, candado) -> Dict:
    """Recorre todas las búsquedas de un portal y guarda sus ofertas en un solo envío."""
    portal = scraper.plataforma
    inicio = time.time()
    payloads: List[Dict] = []
    urls_vistas = set()
    reutilizadas = 0
    propio = isinstance(scraper, BaseScraper)  # Indeed conserva su flujo original
    if propio:
        scraper.conocidas = getattr(storage, "ofertas_previas", {})

    try:
        await scraper.iniciar_navegador(headless=propio)
        for busqueda in busquedas:
            puesto, lugar = busqueda["puesto"], busqueda["lugar"]
            try:
                if propio:
                    ofertas = await scraper.recolectar_ofertas(
                        limite_ofertas=limite, puesto=puesto, lugar=lugar,
                        filtro_relevancia_cb=es_titulo_relevante,
                        urls_existentes=urls_vistas, validador=validar_contenido_semantico,
                    )
                else:
                    ofertas = await scraper.recolectar_ofertas(
                        limite_ofertas=limite * 2, puesto=puesto, lugar=lugar,
                        filtro_relevancia_cb=es_titulo_relevante, urls_existentes=urls_vistas,
                    )
                    ofertas = [o for o in ofertas if validar_contenido_semantico(o, puesto)][:limite]
            except Exception as e:
                logger.error(f"❌ Fallo en {portal} para '{puesto}': {e}")
                continue

            nivel = "INFO" if ofertas else "WARNING"
            logger.log(nivel, f"{'✅' if ofertas else '⚠️'} {portal}: {len(ofertas)} ofertas para '{puesto}' en '{lugar}'")
            for oferta in ofertas if usar_nlp else []:
                oferta["puesto_buscado"] = puesto
                if "fila_previa" in oferta:
                    payload = reutilizar_oferta(oferta, puesto, lugar)
                    reutilizadas += 1
                else:
                    payload = procesar_oferta_con_nlp(oferta, portal, lugar, cleaner, extractor)
                if payload:
                    payloads.append(payload)
    except Exception as e:
        logger.error(f"💥 {portal} se detuvo: {e}")  # los demás portales siguen
    finally:
        await scraper.cerrar_navegador()

    async with candado:
        stats = await asyncio.to_thread(storage.guardar_ofertas, payloads)
    logger.info(f"🏁 {portal}: {len(payloads)} ofertas ({stats['guardadas']} guardadas, {reutilizadas} ya conocidas) en {time.time() - inicio:.0f}s")
    return {"payloads": payloads, "guardadas": stats["guardadas"], "errores": stats["errores"]}


async def _ejecutar_pipeline(limites_por_portal, usar, usar_nlp) -> Dict:
    logger.info("🏁 INICIANDO PIPELINE DE AUTOMATIZACIÓN - LABORAL AI")
    start_time = time.time()
    cleaner, extractor = TextCleaner(), AIExtractor()
    # spaCy tarda unos segundos en cargar: que lo haga mientras se navega
    precarga = asyncio.create_task(asyncio.to_thread(extractor.precargar)) if usar_nlp else None

    try:
        storage = await asyncio.to_thread(SheetsHandler)
    except Exception:
        storage = SheetsHandlerSimulado()

    busquedas = await asyncio.to_thread(storage.obtener_busquedas_activas)
    if not busquedas:
        return {"success": False, "error": "No hay búsquedas activas en Config_Busquedas", "total_ofertas": 0}
    logger.info(f"🎯 Se ejecutarán {len(busquedas)} búsqueda(s):")
    for i, b in enumerate(busquedas, 1):
        logger.info(f"   {i}. {b['puesto']} en {b['lugar']}")

    clases = [ComputrabajoScraper, BumeranScraper, LinkedInScraper, IndeedScraperPlaywright]
    scrapers = [clase() for clase, activo in zip(clases, usar) if activo]
    if not scrapers:
        return {"success": False, "error": "No hay portales activados", "total_ofertas": 0}

    # Todos los portales a la vez; dentro de cada uno, las búsquedas van en orden
    candado = asyncio.Lock()
    resultados = await asyncio.gather(*(
        procesar_portal(s, busquedas, limites_por_portal.get(s.plataforma, 20),
                        usar_nlp, cleaner, extractor, storage, candado)
        for s in scrapers
    ))
    if precarga:
        await precarga

    ofertas_corrida = [p for r in resultados for p in r["payloads"]]
    guardadas = sum(r["guardadas"] for r in resultados)
    await asyncio.to_thread(storage.actualizar_estados, busquedas)
    excel_path = exportar_excel_corrida(ofertas_corrida)

    logger.info(
        f"📊 RESUMEN FINAL: {guardadas} ofertas guardadas en Sheets | "
        f"{len(ofertas_corrida)} en Excel | ⏱️ Tiempo: {time.time() - start_time:.2f}s"
    )
    return {
        "success": bool(ofertas_corrida),
        "error": None if ofertas_corrida else "Ningún portal devolvió ofertas",
        "total_ofertas": guardadas,
        "total_excel": len(ofertas_corrida),
        "excel_path": excel_path,
    }


def ejecutar_pipeline(
    limites_por_portal: dict = None,
    usar_bumeran: bool = True,
    usar_computrabajo: bool = True,
    usar_linkedin: bool = True,
    usar_indeed: bool = True,
    usar_nlp: bool = True,
) -> Dict:
    return asyncio.run(_ejecutar_pipeline(
        limites_por_portal or {},
        (usar_computrabajo, usar_bumeran, usar_linkedin, usar_indeed),
        usar_nlp,
    ))


if __name__ == "__main__":
    logger.remove()
    logger.add(
        sys.stderr,
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{message}</cyan>",
        level="INFO",
    )

    limites_dinamicos = {
        "Computrabajo": 10,
        "Bumeran": 10,
        "LinkedIn": 10,
        "Indeed": 10,
    }

    resultados = ejecutar_pipeline(
        limites_por_portal=limites_dinamicos,
        usar_bumeran=True,
        usar_computrabajo=True,
        usar_linkedin=True,
        usar_indeed=False,
        usar_nlp=True,
    )

    if resultados["success"]:
        print(
            f"\n✅ Pipeline completado: {resultados['total_ofertas']} en Sheets | "
            f"{resultados.get('total_excel', 0)} en Excel"
        )
    else:
        print(f"\n❌ Error: {resultados.get('error')}")
        sys.exit(1)  # que GitHub Actions lo marque en rojo
