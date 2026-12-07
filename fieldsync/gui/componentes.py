"""Widgets y formatos compartidos de la interfaz de escritorio."""

from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from tkinter import ttk

import customtkinter as ctk
from PIL import Image, ImageOps, UnidentifiedImageError

from ..multimedia import MAX_BYTES_FOTO, verificar_fotografia
from ..servicios import ErrorNegocio

FONDO = "#eef3f8"
PANEL = "#ffffff"
TEXTO = "#172b42"
SECUNDARIO = "#506780"
AZUL = "#215baf"
OSCURO = "#10243f"
VERDE = "#197049"
AMBAR = "#9a580b"
ROJO = "#a32838"

ETIQUETAS = {
    "operativo": "Operativo", "requiere_mantenimiento": "Requiere mantenimiento",
    "fuera_de_servicio": "Fuera de servicio", "tecnicos": "Técnicos", "equipos": "Equipos",
    "inspecciones": "Inspecciones", "evidencias": "Evidencias", "alta": "Alta", "baja": "Baja",
    "actualizacion": "Edición", "restauracion": "Restauración", "pendiente": "Pendiente",
    "en_envio": "En envío", "en_conflicto": "En conflicto", "en_curso": "En curso",
    "completado": "Completado", "con_incidencias": "Con incidencias",
    "sin_conexion": "Sin conexión", "interrumpido": "Interrumpido",
    "unicidad": "Código o identidad duplicada", "referencia": "Referencia central inválida",
    "restriccion": "Restricción de datos", "integridad": "Error de integridad",
    "datos_invalidos": "Datos inválidos",
    "recibo_sin_huella": "Recibo anterior sin huella verificable",
    "recibo_incompatible": "El UUID del recibo corresponde a otro envío",
}


def etiqueta(valor):
    return ETIQUETAS.get(valor, valor) if valor else "—"


def fecha(valor):
    return valor.astimezone().strftime("%d/%m/%Y %H:%M") if valor else "—"


def fecha_visita(valor):
    try:
        instante = datetime.strptime(valor.strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        raise ErrorNegocio("Escribe la fecha y hora en formato AAAA-MM-DD HH:MM.") from None
    return instante.astimezone()


def fecha_filtro(valor, *, hasta=False):
    valor = valor.strip()
    if not valor:
        return None
    try:
        dia = date.fromisoformat(valor)
        if dia.isoformat() != valor:
            raise ValueError
        if hasta:
            dia += timedelta(days=1)
        return datetime.combine(dia, time.min).astimezone()
    except (ValueError, OverflowError, OSError):
        raise ErrorNegocio("Escribe las fechas de filtro en formato AAAA-MM-DD.") from None


def imagen_reducida(contenido, *, verificar=False):
    if not contenido:
        raise ErrorNegocio("La fotografía ya no está disponible.")
    try:
        if verificar:
            verificar_fotografia(bytes(contenido))
        with Image.open(BytesIO(contenido), formats=("JPEG", "PNG")) as original:
            original.draft("RGB", (1100, 800))
            imagen = ImageOps.exif_transpose(original)
            imagen.thumbnail((740, 460))
            return imagen.convert("RGB"), Image.MIME[original.format]
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError):
        raise ErrorNegocio("La fotografía está dañada o su formato no es JPEG o PNG.") from None


def leer_foto(ruta):
    try:
        with Path(ruta).open("rb") as archivo:
            contenido = archivo.read(MAX_BYTES_FOTO + 1)
    except OSError:
        raise ErrorNegocio("No se pudo leer el archivo seleccionado.") from None
    if len(contenido) > MAX_BYTES_FOTO:
        raise ErrorNegocio("La fotografía supera el límite de 5 MB.")
    try:
        mime = verificar_fotografia(contenido)
    except ValueError as error:
        raise ErrorNegocio(str(error)) from None
    return Path(ruta).name, mime, contenido


def configurar_tablas():
    estilo = ttk.Style()
    estilo.theme_use("clam")
    estilo.configure("Field.Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXTO,
                     borderwidth=0, rowheight=34, font=("DejaVu Sans", 10))
    estilo.configure("Field.Treeview.Heading", background="#e5edf7", foreground=TEXTO,
                     borderwidth=0, padding=(8, 10), font=("DejaVu Sans", 10, "bold"))
    estilo.map("Field.Treeview", background=[("selected", "#d6e7fc")],
               foreground=[("selected", OSCURO)])


def boton(padre, texto, accion, *, secundario=False, peligro=False):
    argumentos = {}
    if secundario:
        argumentos = dict(fg_color="#e5edf7", hover_color="#d7e3f1", text_color=TEXTO)
    if peligro:
        argumentos = dict(fg_color="#fbe8e9", hover_color="#f6d6da", text_color=ROJO)
    return ctk.CTkButton(padre, text=texto, command=accion, width=85, height=34, **argumentos)


class Tabla(ctk.CTkFrame):
    def __init__(self, padre, columnas):
        super().__init__(padre, fg_color=PANEL)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        claves = list(range(len(columnas)))
        self.lista = ttk.Treeview(self, columns=claves, show="headings", selectmode="browse",
                                  style="Field.Treeview", height=5)
        for clave, (titulo, ancho) in zip(claves, columnas):
            self.lista.heading(clave, text=titulo, anchor="w")
            self.lista.column(clave, width=ancho, minwidth=ancho, anchor="w")
        vertical = ttk.Scrollbar(self, orient="vertical", command=self.lista.yview)
        horizontal = ttk.Scrollbar(self, orient="horizontal", command=self.lista.xview)
        self.lista.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.lista.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.lista.tag_configure("alterno", background="#f5f8fc")
        self._filas = None

    def cargar(self, filas):
        filas = [(str(clave), tuple(valores)) for clave, valores in filas]
        if self._filas == filas:
            return
        self._filas = filas
        anterior = self.seleccion()
        posicion = self.lista.yview()[0]
        hijos = self.lista.get_children()
        if hijos:
            self.lista.delete(*hijos)
        for index, (clave, valores) in enumerate(filas):
            self.lista.insert("", "end", iid=clave, values=valores, tags=("alterno",) if index % 2 else ())
        if anterior and self.lista.exists(anterior):
            self.lista.selection_set(anterior)
        self.lista.yview_moveto(posicion)

    def seleccion(self):
        seleccion = self.lista.selection()
        return seleccion[0] if seleccion else None


class Formulario(ctk.CTkToplevel):
    def __init__(self, app, titulo, campos, guardar):
        super().__init__(app)
        self.app = app
        self.title(titulo)
        self.transient(app)
        self.grid_columnconfigure(0, weight=1)
        self.minsize(460, 300)
        self.entradas = {}
        ctk.CTkLabel(self, text=titulo, font=ctk.CTkFont(size=23, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=24, pady=(18, 8))
        for fila, (clave, nombre, valor, opciones) in enumerate(campos, 1):
            marco = ctk.CTkFrame(self, fg_color="transparent")
            marco.grid(row=fila, column=0, sticky="ew", padx=24, pady=4)
            ctk.CTkLabel(marco, text=nombre, anchor="w").pack(fill="x")
            if opciones is None:
                campo = ctk.CTkEntry(marco, height=34)
                campo.insert(0, valor)
            elif opciones == "multilinea":
                campo = ctk.CTkTextbox(marco, height=92, border_width=1, border_color="#aebed0")
                campo.insert("1.0", valor)
            else:
                campo = ctk.CTkOptionMenu(marco, values=opciones)
                campo.set(valor or opciones[0])
            campo.pack(fill="x")
            self.entradas[clave] = campo
        acciones = ctk.CTkFrame(self, fg_color="transparent")
        acciones.grid(row=len(campos) + 1, column=0, sticky="e", padx=24, pady=20)
        boton(acciones, "Cancelar", self.destroy, secundario=True).pack(side="left", padx=6)
        boton(acciones, "Guardar", self.guardar).pack(side="left")
        self.enviar = guardar
        if self.winfo_viewable():
            self.grab_set()
        else:
            self.bind("<Visibility>", self._activar_modalidad)

    def _activar_modalidad(self, evento):
        if evento.widget is self and self.winfo_viewable():
            self.grab_set()
            self.unbind("<Visibility>")

    def guardar(self):
        datos = {k: w.get("1.0", "end-1c") if isinstance(w, ctk.CTkTextbox) else w.get()
                 for k, w in self.entradas.items()}
        if self.app.proteger(lambda: self.enviar(datos), padre=self):
            self.destroy()
            self.app.actualizar()


class Pantalla(ctk.CTkFrame):
    def __init__(self, padre, app):
        super().__init__(padre, fg_color="transparent")
        self.app = app

    def barra(self):
        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.pack(fill="x", pady=(0, 9))
        return barra


def mostrar_texto(app, titulo, contenido):
    ventana = ctk.CTkToplevel(app)
    ventana.title(titulo)
    ventana.transient(app)
    ventana.geometry("650x410")
    ctk.CTkLabel(ventana, text=titulo, font=ctk.CTkFont(size=20, weight="bold")).pack(
        anchor="w", padx=20, pady=(14, 6))
    cuadro = ctk.CTkTextbox(ventana, wrap="word")
    cuadro.insert("1.0", contenido)
    cuadro.configure(state="disabled")
    cuadro.pack(fill="both", expand=True, padx=20, pady=10)
    return ventana
