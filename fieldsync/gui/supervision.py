"""Panel local, cola, conflictos e historial de sincronización."""

from tkinter import messagebox

import customtkinter as ctk

from .componentes import (
    AMBAR, AZUL, PANEL, ROJO, SECUNDARIO, TEXTO, Pantalla, Tabla, boton, etiqueta, fecha, mostrar_texto,
)


class Resumen(Pantalla):
    def __init__(self, padre, app):
        super().__init__(padre, app)
        tarjetas = self.barra()
        tarjetas.grid_columnconfigure((0, 1, 2, 3, 4), weight=1, uniform="resumen")
        self.valores = {}
        indicadores = [
            ("tecnicos_activos", "Técnicos activos", AZUL), ("equipos_activos", "Equipos activos", AZUL),
            ("inspecciones_totales", "Inspecciones", AZUL),
            ("pendientes", "Pendientes", AMBAR), ("conflictos", "Conflictos", ROJO),
        ]
        for col, (clave, titulo, color) in enumerate(indicadores):
            tarjeta = ctk.CTkFrame(tarjetas, fg_color=PANEL, corner_radius=10, border_width=1, border_color="#dae4f0")
            tarjeta.grid(row=0, column=col, sticky="nsew", padx=(0, 8 if col < 4 else 0))
            ctk.CTkLabel(tarjeta, text=titulo, text_color=SECUNDARIO).pack(anchor="w", padx=13, pady=(12, 1))
            valor = ctk.CTkLabel(tarjeta, text="—", text_color=color, font=ctk.CTkFont(size=29, weight="bold"))
            valor.pack(anchor="w", padx=13, pady=(0, 10))
            self.valores[clave] = valor

        ctk.CTkLabel(self, text="Resultados de inspección", text_color=TEXTO,
                     font=ctk.CTkFont(size=17, weight="bold")).pack(anchor="w", pady=(7, 5))
        resultados = ctk.CTkFrame(self, corner_radius=10, fg_color=PANEL)
        resultados.pack(fill="x", pady=(0, 12))
        self.barras = {}
        self.fondo_barra = "#e6edf6"
        for clave, color in [("operativo", "#208253"), ("requiere_mantenimiento", "#c78224"),
                             ("fuera_de_servicio", "#b94551")]:
            fila = ctk.CTkFrame(resultados, fg_color="transparent")
            fila.pack(fill="x", padx=14, pady=4)
            ctk.CTkLabel(fila, text=etiqueta(clave), width=190, anchor="w").pack(side="left")
            barra = ctk.CTkProgressBar(fila, progress_color=self.fondo_barra, fg_color=self.fondo_barra, height=8)
            barra.pack(side="left", fill="x", expand=True, padx=12)
            barra.set(0)
            valor = ctk.CTkLabel(fila, text="0", width=33)
            valor.pack(side="left")
            self.barras[clave] = barra, valor, color

        acciones = self.barra()
        ctk.CTkLabel(acciones, text="Inspecciones recientes",
                     font=ctk.CTkFont(size=17, weight="bold")).pack(side="left")
        boton(acciones, "Ver inspecciones", lambda: app.abrir("Inspecciones"), secundario=True).pack(side="right")
        self.tabla = Tabla(self, [("Fecha local", 135), ("Equipo", 170), ("Técnico", 160), ("Resultado", 165)])
        self.tabla.pack(fill="both", expand=True)
        self.ultima = ctk.CTkLabel(self, text="", text_color=SECUNDARIO, anchor="w")
        self.ultima.pack(fill="x", pady=(7, 0))

    def recargar(self):
        datos = self.app.servicios.estadisticas()
        estado = self.app.estado
        for clave, item in self.valores.items():
            item.configure(text=str(estado[clave] if clave in estado else datos[clave]))
        total = datos["inspecciones_totales"]
        for clave, (barra, label, color) in self.barras.items():
            cantidad = datos["inspecciones_por_resultado"][clave]
            barra.configure(progress_color=color if cantidad else self.fondo_barra)
            barra.set(cantidad / max(total, 1))
            label.configure(text=str(cantidad))
        self.tabla.cargar((i.id, (fecha(i.inspeccionada_en), i.equipo.nombre, i.tecnico.nombre_completo,
                                  etiqueta(i.resultado))) for i in self.app.servicios.listar_inspecciones(limite=8))
        self.ultima.configure(text=f"Última sincronización exitosa · {fecha(estado['ultima_exitosa'])}")


CAMPOS = {
    "id": "UUID", "version": "Versión", "nombre_completo": "Nombre completo",
    "nombre": "Nombre", "ubicacion": "Ubicación", "codigo_inventario": "Código de inventario",
    "resultado": "Resultado", "observaciones": "Observaciones", "inspeccionada_en": "Fecha de inspección",
    "tecnico_id": "UUID del técnico", "equipo_id": "UUID del equipo", "inspeccion_id": "UUID de inspección",
    "nombre_archivo": "Nombre del archivo", "tipo_mime": "Formato", "tamano_bytes": "Tamaño en bytes",
    "creado_en": "Creación", "modificado_en": "Modificación", "eliminado_en": "Baja",
}


class Conflicto(ctk.CTkToplevel):
    def __init__(self, app, detalle):
        super().__init__(app)
        self.title("Revisar conflicto")
        self.transient(app)
        self.geometry("830x505")
        self.minsize(630, 370)
        central = detalle.get("central")
        alternativo = detalle.get("equipo_con_el_mismo_codigo")
        motivo = detalle.get("error_consulta_central") or etiqueta(detalle["motivo"])
        if alternativo and not central:
            motivo = "El código ya pertenece a otro equipo central. Revisa la identidad del activo para continuar."
        elif not central and not detalle.get("error_consulta_central"):
            motivo = f"{motivo}. El UUID local está ausente en PostgreSQL. El conflicto sigue pendiente."

        ctk.CTkLabel(self, text=f"{etiqueta(detalle['entidad'])} · {detalle['registro_id']}",
                     font=ctk.CTkFont(size=16, weight="bold")).pack(anchor="w", padx=18, pady=(16, 0))
        ctk.CTkLabel(self, text=motivo, wraplength=580, justify="left", text_color=ROJO).pack(
            anchor="w", padx=18, pady=(4, 10))
        comparacion = Tabla(self, [("Campo", 142), ("Copia local", 226),
                                    ("Otro equipo central" if alternativo else "Copia central", 226)])
        comparacion.pack(fill="both", expand=True, padx=18)
        local = detalle.get("local") or {}
        fila_central = central or alternativo or {}
        campos = [k for k in CAMPOS if k in local or k in fila_central]

        def presentar(datos, campo):
            valor = datos.get(campo)
            if campo.endswith("_en"):
                return fecha(valor)
            if campo == "resultado":
                return etiqueta(valor)
            if valor is None:
                return "—"
            return str(valor)

        comparacion.cargar((k, (CAMPOS[k], presentar(local, k).replace("\n", " "),
                               presentar(fila_central, k).replace("\n", " "))) for k in campos)

        def ver_campo():
            campo = comparacion.seleccion()
            if campo:
                mostrar_texto(self, CAMPOS[campo],
                              f"Copia local\n{presentar(local, campo)}\n\n"
                              f"Copia central\n{presentar(fila_central, campo)}")

        comparacion.lista.bind("<Double-1>", lambda _: ver_campo())

        acciones = ctk.CTkFrame(self, fg_color="transparent")
        acciones.pack(fill="x", padx=18, pady=13)
        boton(acciones, "Cerrar", self.destroy, secundario=True).pack(side="right")
        boton(acciones, "Ver campo completo", ver_campo, secundario=True).pack(side="right", padx=(0, 8))
        if central:
            for preferencia, texto in (("central", "Adoptar copia central"), ("local", "Conservar copia local")):
                boton(acciones, texto, lambda p=preferencia: self.resolver(p), secundario=preferencia == "central",
                      peligro=preferencia == "central").pack(side="left", padx=(0, 8))
        self.app = app
        self.detalle = detalle

    def resolver(self, preferencia):
        d = self.detalle
        if preferencia == "central":
            pregunta = (f"¿Adoptar la copia central? Se descartarán {len(d['afectadas'])} "
                        "operaciones pendientes de este registro.")
        else:
            pregunta = "¿Conservar la copia local sobre la versión central revisada?"
            if d["central"].get("eliminado_en") and not d["local"].get("eliminado_en"):
                pregunta += " La operación solicitará restaurar el registro central."
        if messagebox.askyesno("Confirmar resolución", pregunta, parent=self):
            def listo(_):
                if self.winfo_exists():
                    self.destroy()
                self.app.aviso("Resolución registrada.")
            self.app.en_segundo_plano(
                lambda: self.app.sync.resolver(d["operacion_id"], preferencia, d["central"]["version"]), listo,
            )


class Cola(Pantalla):
    def __init__(self, padre, app, conflictos=False):
        super().__init__(padre, app)
        self.conflictos = conflictos
        acciones = self.barra()
        if conflictos:
            boton(acciones, "Comparar copias", self.comparar).pack(side="left")
        else:
            self.manual = boton(acciones, "Sincronizar ahora", app.sincronizar)
            self.manual.pack(side="left")
            self.detalle_estado = ctk.CTkLabel(self, text="", anchor="w", justify="left", text_color=SECUNDARIO)
            self.detalle_estado.pack(fill="x", pady=(0, 8))
        self.tabla = Tabla(self, [("Entidad", 96), ("UUID del registro", 270), ("Operación", 85),
                                  ("Base", 55), ("Intentos", 56), ("Estado", 92), ("Motivo", 160)])
        self.tabla.pack(fill="both", expand=True)
        if conflictos:
            self.tabla.lista.bind("<Double-1>", lambda _: self.comparar())
        self.error = ctk.CTkLabel(self, text="", anchor="w", text_color=ROJO, wraplength=690, justify="left")
        self.error.pack(fill="x", pady=(5, 0))

    def comparar(self):
        def iniciar():
            identificador = self.app.seleccion(self.tabla)
            self.app.en_segundo_plano(lambda: self.app.sync.consultar_conflicto(identificador),
                                      lambda detalle: Conflicto(self.app, detalle))
        self.app.proteger(iniciar)

    def actualizar_controles(self):
        if not self.conflictos:
            ocupado = self.app.estado["en_curso"] or self.app.trabajo
            self.manual.configure(state="disabled" if ocupado else "normal")

    def recargar(self):
        datos = self.app.estado
        if not self.conflictos:
            self.detalle_estado.configure(text=(
                f"{datos['pendientes']} pendientes   •   {datos['confirmadas']} confirmadas   •   "
                f"{datos['conflictos']} conflictos\nÚltimo ciclo exitoso · {fecha(datos['ultima_exitosa'])}"
                f"    |    Intervalo automático · {self.app.intervalo:g} s"
                if self.app.intervalo is not None else
                f"{datos['pendientes']} pendientes   •   {datos['confirmadas']} confirmadas   •   "
                f"{datos['conflictos']} conflictos\nÚltimo ciclo exitoso · {fecha(datos['ultima_exitosa'])}"
                "    |    Intervalo automático no válido"
            ))
        self.actualizar_controles()
        filas = self.app.sync.pendientes(conflictos=self.conflictos)
        self.tabla.cargar((o["operacion_id"], (etiqueta(o["entidad"]), str(o["registro_id"]), etiqueta(o["tipo"]),
                           "—" if o["base"] is None else o["base"], o["intentos"], etiqueta(o["estado"]),
                           etiqueta(o["error"]))) for o in filas)
        self.error.configure(text=f"Último error registrado · {etiqueta(datos['ultimo_error'])}"
                             if datos["ultimo_error"] else "")


class Historial(Pantalla):
    def __init__(self, padre, app):
        super().__init__(padre, app)
        barra = self.barra()
        self.filtro = ctk.CTkOptionMenu(barra, values=["Todos", "Con incidencias", "Sin conexión", "Resoluciones"],
                                       command=lambda _: app.proteger(self.recargar))
        self.filtro.pack(side="left", padx=(0, 8))
        boton(barra, "Ver detalle", lambda: app.proteger(self.detalle), secundario=True).pack(side="left")
        self.tabla = Tabla(self, [("Inicio", 131), ("Fin", 131), ("Resultado", 118), ("Enviadas", 70),
                                  ("Recibidas", 76), ("Conflictos", 75), ("Diferidas", 68), ("Error", 130)])
        self.tabla.pack(fill="both", expand=True)
        self.tabla.lista.bind("<Double-1>", lambda _: app.proteger(self.detalle))
        self.filas = {}

    def recargar(self):
        filtro = self.filtro.get()
        filas = self.app.sync.historial()
        if filtro == "Resoluciones":
            filas = [f for f in filas if f.detalle_resolucion]
        elif filtro != "Todos":
            filas = [f for f in filas if etiqueta(f.estado) == filtro]
        self.filas = {str(f.id): f for f in filas}
        self.tabla.cargar((f.id, (fecha(f.iniciado_en), fecha(f.finalizado_en),
                                 "Resolución" if f.detalle_resolucion else etiqueta(f.estado), f.confirmadas,
                                 f.descargadas, f.conflictos, f.descargas_diferidas, etiqueta(f.ultimo_error))) for f in filas)

    def detalle(self):
        fila = self.filas[self.app.seleccion(self.tabla)]
        mostrar_texto(self.app, "Detalle del historial",
                      f"Inicio: {fecha(fila.iniciado_en)}\nFin: {fecha(fila.finalizado_en)}\n"
                      f"Resultado: {etiqueta(fila.estado)}\nEnviadas: {fila.confirmadas}\n"
                      f"Recibidas: {fila.descargadas}\nConflictos: {fila.conflictos}\n"
                      f"Descargas diferidas: {fila.descargas_diferidas}\n"
                      f"Error: {etiqueta(fila.ultimo_error)}\n\n{fila.detalle_resolucion or ''}")
