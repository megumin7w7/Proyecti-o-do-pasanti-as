"""
Módulo: storage/sheets_handler.py
Maneja la conexión a Google Sheets y provee un fallback simulado.
Optimizado con Caché de IDs para evitar Rate Limiting (Error 429).
"""
import os
import json
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
from loguru import logger
from config.settings import GOOGLE_SHEET_NAME, CREDENTIALS_FILE, DEST_COLUMNS

# MODO_PRUEBA=true: lee la configuración pero no escribe nada en la hoja
SOLO_LECTURA = os.environ.get("MODO_PRUEBA", "").strip().lower() == "true"


FILAS_REUTILIZABLES = 2500  # cuántas ofertas recientes se traen para no volver a leerlas


def normalizar_link(link: str) -> str:
    """Quita el '#lc=...' de Computrabajo, que cambia según la posición en el listado."""
    return str(link or "").split("#")[0].strip()


class SheetsHandlerSimulado:
    def __init__(self):
        logger.warning("⚠️ Modo Simulación de Sheets activo (Sin conexión real).")

    def obtener_busquedas_activas(self) -> list:
        logger.info("📋 [Simulación] Usando búsqueda por defecto.")
        return [{"puesto": "practicante de datos", "lugar": "lima"}]

    def guardar_ofertas(self, ofertas: list) -> dict:
        logger.info(f"📊 [Simulación] {len(ofertas)} ofertas procesadas localmente (No enviadas a Sheets).")
        return {'guardadas': 0, 'duplicadas': 0, 'errores': 0}

    def actualizar_estados(self, busquedas: list):
        pass

class SheetsHandler:
    def __init__(self):
        self.client = None
        self.sheet = None
        self.ids_cacheados = set()
        self.links_cacheados = set()
        self.ofertas_previas = {}
        self._conectar_google_api()
        self._cargar_cache_ids()

    def _conectar_google_api(self):
        scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
        creds_json = os.environ.get("GOOGLE_CREDENTIALS_JSON")
        if creds_json:
            try:
                logger.info("🔑 Conectando con Google Sheets (desde Entorno)...")
                creds_dict = json.loads(creds_json)
                creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
                self.client = gspread.authorize(creds)
                self._abrir_o_crear_sheet()
                return
            except Exception as e:
                logger.error(f"❌ Error al autenticar con GOOGLE_CREDENTIALS_JSON: {e}")

        if os.path.exists(CREDENTIALS_FILE):
            try:
                logger.info(f"🔑 Conectando con Google Sheets (desde {CREDENTIALS_FILE})...")
                creds = Credentials.from_service_account_file(CREDENTIALS_FILE, scopes=scopes)
                self.client = gspread.authorize(creds)
                self._abrir_o_crear_sheet()
                return
            except Exception as e:
                logger.error(f"❌ Error al abrir archivo local: {e}")

        logger.warning("⚠️ No se encontraron credenciales válidas.")

    def _abrir_o_crear_sheet(self):
        try:
            self.sheet = self.client.open(GOOGLE_SHEET_NAME)
            logger.info(f"✅ Conectado a Google Sheet: '{GOOGLE_SHEET_NAME}'")
        except gspread.SpreadsheetNotFound:
            try:
                logger.info(f"📄 No existe '{GOOGLE_SHEET_NAME}'. Creando...")
                self.sheet = self.client.create(GOOGLE_SHEET_NAME)
                self._inicializar_estructura_hojas()
            except Exception as e:
                logger.error(f"❌ Error al crear hoja: {e}")
        except Exception as e:
            logger.error(f"❌ Error al acceder a la hoja: {e}")

    def _inicializar_estructura_hojas(self):
        if not self.sheet: return
        try:
            worksheet_config = self.sheet.get_worksheet(0)
            worksheet_config.update_title("Config_Busquedas")
            worksheet_config.clear()
            worksheet_config.append_row(["Puesto", "Lugar", "Activo", "Ultima_Ejecucion"])
            worksheet_config.append_row(["practicante de datos", "lima", "SI", "-"])
            
            try:
                worksheet_ofertas = self.sheet.worksheet("Ofertas_Extraidas")
            except gspread.WorksheetNotFound:
                worksheet_ofertas = self.sheet.add_worksheet(title="Ofertas_Extraidas", rows="1000", cols="14")
            
            worksheet_ofertas.clear()
            worksheet_ofertas.append_row([
                "id_oferta", "fecha_scraping", "plataforma_origen", "link_oferta", 
                "titulo_puesto", "empresa", "modalidad", "disponible_hasta", 
                "horario", "departamento", "area_categoria", 
                "descripcion_breve", "requisitos", "beneficios"
            ])
        except Exception as e:
            logger.error(f"❌ Error estructurando pestañas: {e}")

    def _cargar_cache_ids(self):
        if not self.sheet: return
        try:
            hoja = self.sheet.worksheet("Ofertas_Extraidas")
            ids, links = hoja.batch_get(["A2:A", "D2:D"], major_dimension="COLUMNS")
            self.ids_cacheados = set(ids[0]) if ids else set()
            self.links_cacheados = {normalizar_link(l) for l in links[0] if l} if links else set()
            self._cargar_ofertas_previas(hoja, len(ids[0]) + 1 if ids else 1)
            logger.info(f"⚡ Caché de base de datos cargada: {len(self.ids_cacheados)} ofertas.")
        except Exception as e:
            logger.warning(f"No se pudo cargar la caché de IDs (quizás esté vacía): {e}")

    def _cargar_ofertas_previas(self, hoja, ultima_fila: int):
        """link -> fila guardada, solo si está completa (las demás se vuelven a leer)."""
        if ultima_fila < 2:
            return
        primera = max(2, ultima_fila - FILAS_REUTILIZABLES + 1)
        ancho = len(DEST_COLUMNS)
        for fila in hoja.get(f"A{primera}:N{ultima_fila}"):
            oferta = dict(zip(DEST_COLUMNS, list(fila) + [""] * (ancho - len(fila))))
            link = normalizar_link(oferta["link_oferta"])
            completa = len(oferta["descripcion_breve"]) >= 300 and oferta["requisitos"] not in ("", "No especificados")
            if link and completa:
                self.ofertas_previas[link] = {**oferta, "link_oferta": link}

    def obtener_busquedas_activas(self) -> list:
        if not self.sheet: return [{"puesto": "practicante de datos", "lugar": "lima"}]
        try:
            try:
                worksheet = self.sheet.worksheet("Config_Busquedas")
            except gspread.WorksheetNotFound:
                self._inicializar_estructura_hojas()
                worksheet = self.sheet.worksheet("Config_Busquedas")
                
            registros = worksheet.get_all_records()
            busquedas_activas = []
            for reg in registros:
                puesto = str(reg.get("Puesto", "")).strip()
                lugar = str(reg.get("Lugar", "lima")).strip().lower().replace(" ", "-")
                activo = str(reg.get("Activo", "")).strip().upper()
                if puesto and activo == "SI":
                    busquedas_activas.append({"puesto": puesto, "lugar": lugar if lugar else "lima"})
            
            return busquedas_activas if busquedas_activas else [{"puesto": "practicante de datos", "lugar": "lima"}]
        except Exception as e:
            logger.error(f"❌ Error leyendo configuración: {e}")
            return [{"puesto": "practicante de datos", "lugar": "lima"}]

    def guardar_ofertas(self, ofertas: list) -> dict:
        """Inserta en un solo envío las ofertas que aún no están en la hoja."""
        if not ofertas:
            return {'guardadas': 0, 'duplicadas': 0, 'errores': 0}
        if not self.sheet:
            return {'guardadas': 0, 'duplicadas': 0, 'errores': len(ofertas)}

        nuevas = []
        for oferta in ofertas:
            link = normalizar_link(oferta.get("link_oferta", ""))
            if oferta["id_oferta"] in self.ids_cacheados or link in self.links_cacheados:
                continue
            self.ids_cacheados.add(oferta["id_oferta"])
            self.links_cacheados.add(link)
            nuevas.append([oferta.get(columna) for columna in DEST_COLUMNS])
        duplicadas = len(ofertas) - len(nuevas)

        if SOLO_LECTURA:
            logger.info(f"🧪 Modo prueba: {len(nuevas)} ofertas nuevas NO escritas en Sheets.")
            return {'guardadas': 0, 'duplicadas': duplicadas, 'errores': 0}
        try:
            if nuevas:
                self.sheet.worksheet("Ofertas_Extraidas").append_rows(nuevas, value_input_option="RAW")
                logger.info(f"💾 {len(nuevas)} filas nuevas insertadas en Sheets.")
            return {'guardadas': len(nuevas), 'duplicadas': duplicadas, 'errores': 0}
        except Exception as e:
            logger.error(f"❌ Error crítico guardando en Sheets: {e}")
            return {'guardadas': 0, 'duplicadas': duplicadas, 'errores': len(nuevas)}

    def actualizar_estados(self, busquedas: list):
        """Marca Ultima_Ejecucion de todas las búsquedas en un solo envío."""
        if not self.sheet or SOLO_LECTURA:
            return
        try:
            hoja = self.sheet.worksheet("Config_Busquedas")
            ejecutadas = {(b["puesto"].lower(), b["lugar"].lower()) for b in busquedas}
            ahora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cambios = []
            for i, fila in enumerate(hoja.get_all_values(), 1):
                if i == 1 or len(fila) < 2:
                    continue
                lugar = fila[1].strip().lower().replace(" ", "-") or "lima"
                if (fila[0].strip().lower(), lugar) in ejecutadas:
                    cambios.append({"range": f"D{i}", "values": [[ahora]]})
            if cambios:
                hoja.batch_update(cambios)
        except Exception as e:
            logger.warning(f"No se pudo actualizar Ultima_Ejecucion: {e}")
