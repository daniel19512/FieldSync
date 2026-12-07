"""Técnicos, equipos, inspecciones y fotografías mediante los servicios locales."""

from datetime import datetime
from tkinter import filedialog, messagebox

import customtkinter as ctk

from ..servicios import ErrorNegocio, RESULTADOS
from .componentes import (
    Formulario, Pantalla, Tabla, boton, etiqueta, fecha, fecha_filtro, fecha_visita,
    imagen_reducida, leer_foto, mostrar_texto,
)


RESULTADO_POR_LABEL = {etiqueta(r): r for r in RESULTADOS}


def opciones_personas(tecnicos):
    return {f"{t.nombre_completo} · {str(t.id)[:8]}": t.id for t in tecnicos}


def opciones_equipos(equipos):
    return {f"{e.codigo_inventario} · {e.nombre}": e.id for e in equipos}


class Selector(ctk.CTkOptionMenu):
    def __init__(self, padre, todos, accion, width=170):
        self.todos = todos
        self.opciones = {}
        super().__init__(padre, values=[todos], command=lambda _: accion(), width=width)
        self.set(todos)

    def identificador(self):
        return self.opciones.get(self.get())

    def cargar(self, opciones, elegido=None):
        if elegido is None:
            elegido = self.identificador()
        if list(self.opciones.items()) != list(opciones.items()):
            self.opciones = opciones
            self.configure(values=[self.todos, *opciones])
        self.set(next((label for label, ident in opciones.items() if str(ident) == str(elegido)), self.todos))


class Registros(Pantalla):
    def __init__(self, padre, app, entidad):
        super().__init__(padre, app)
        self.entidad = entidad
        self.s = app.servicios
        self.datos = {}
        filtros = self.barra()
        pista = "Buscar por nombre" if entidad == "tecnicos" else "Buscar código, nombre o ubicación"
        self.busqueda = ctk.CTkEntry(filtros, placeholder_text=pista, width=295)
        self.busqueda.pack(side="left", padx=(0, 8))
        self.busqueda.bind("<Return>", lambda _: self.filtrar())
        self.estado = ctk.CTkOptionMenu(filtros, values=["Activos", "De baja", "Todos"],
                                      command=lambda _: self.filtrar(), width=120)
        self.estado.pack(side="left", padx=(0, 8))
        boton(filtros, "Buscar", self.filtrar, secundario=True).pack(side="left")
        acciones = self.barra()
        for texto, accion in (("Registrar", lambda: self.formulario()), ("Editar", self.editar),
                              ("Dar de baja", self.baja)):
            boton(acciones, texto, lambda f=accion: app.proteger(f), secundario=texto == "Editar",
                  peligro=texto == "Dar de baja").pack(side="left", padx=(0, 8))
        es_equipo = entidad == "equipos"
        if es_equipo:
            boton(acciones, "Ver inspecciones", lambda: app.proteger(self.historial), secundario=True).pack(side="left")
        columnas = [("Código", 125), ("Equipo", 230), ("Ubicación", 230)] if es_equipo else [("Nombre", 310)]
        self.tabla = Tabla(self, [*columnas, ("Estado administrativo", 150)])
        self.tabla.pack(fill="both", expand=True)
        self.tabla.lista.bind("<Double-1>", lambda _: app.proteger(self.editar))
        self.recargar()

    def filtrar(self):
        self.app.proteger(self.recargar)

    def recargar(self):
        estado = self.estado.get()
        if self.entidad == "equipos":
            registros = self.s.listar_equipos(busqueda=self.busqueda.get(),
                estado={"Activos": "activo", "De baja": "de_baja", "Todos": "todos"}[estado])
        else:
            registros = self.s.listar_tecnicos(busqueda=self.busqueda.get(), incluir_bajas=estado != "Activos")
            if estado == "De baja":
                registros = [t for t in registros if t.eliminado_en]
        filas = []
        for dato in registros:
            valores = (dato.codigo_inventario, dato.nombre, dato.ubicacion) if self.entidad == "equipos" else (dato.nombre_completo,)
            filas.append((dato.id, (*valores, "De baja" if dato.eliminado_en else "Activo")))
        self.tabla.cargar(filas)

    def seleccionar(self):
        return self.app.seleccion(self.tabla)

    def editar(self):
        registro, revision = self.s.leer_para_edicion(self.entidad, self.seleccionar())
        self.formulario(registro, revision)

    def formulario(self, registro=None, revision=None):
        if self.entidad == "tecnicos":
            campos = [("nombre", "Nombre completo", registro.nombre_completo if registro else "", None)]
            def guardar(datos):
                if registro:
                    self.s.actualizar_tecnico(registro.id, datos["nombre"], revision_esperada=revision)
                else:
                    self.s.crear_tecnico(datos["nombre"])
            titulo = "Editar técnico" if registro else "Registrar técnico"
        else:
            campos = [
                ("nombre", "Nombre del equipo", registro.nombre if registro else "", None),
                ("ubicacion", "Ubicación", registro.ubicacion if registro else "", None),
            ]
            if registro is None:
                campos.insert(0, ("codigo", "Código de inventario", "", None))
            def guardar(datos):
                if registro:
                    self.s.actualizar_equipo(registro.id, datos["nombre"], datos["ubicacion"],
                                             revision_esperada=revision)
                else:
                    self.s.crear_equipo(datos["codigo"], datos["nombre"], datos["ubicacion"])
            titulo = f"Editar equipo {registro.codigo_inventario}" if registro else "Registrar equipo"
        return Formulario(self.app, titulo, campos, guardar)

    def baja(self):
        identificador = self.seleccionar()
        if messagebox.askyesno("Confirmar baja", "¿Dar de baja el registro? Su historial se conservará.", parent=self.app):
            eliminar = self.s.eliminar_equipo if self.entidad == "equipos" else self.s.eliminar_tecnico
            eliminar(identificador)
            self.app.actualizar()

    def historial(self):
        self.app.abrir("Inspecciones", equipo_id=self.seleccionar())


class Inspecciones(Pantalla):
    def __init__(self, padre, app, equipo_id=None):
        super().__init__(padre, app)
        self.s = app.servicios
        filtros = self.barra()
        self.tecnico = Selector(filtros, "Todos los técnicos", self.filtrar)
        self.equipo = Selector(filtros, "Todos los equipos", self.filtrar)
        self.resultado = ctk.CTkOptionMenu(filtros, values=["Todos los resultados", *RESULTADO_POR_LABEL],
                                           command=lambda _: self.filtrar(), width=180)
        for widget in (self.tecnico, self.equipo, self.resultado):
            widget.pack(side="left", padx=(0, 8))
        fechas = self.barra()
        self.desde = ctk.CTkEntry(fechas, placeholder_text="AAAA-MM-DD", width=125)
        self.hasta = ctk.CTkEntry(fechas, placeholder_text="AAAA-MM-DD", width=125)
        for nombre, campo in (("Desde", self.desde), ("Hasta", self.hasta)):
            ctk.CTkLabel(fechas, text=nombre).pack(side="left", padx=(0, 5))
            campo.pack(side="left", padx=(0, 8))
            campo.bind("<Return>", lambda _: self.filtrar())
        self.historicas = ctk.CTkCheckBox(fechas, text="Incluir bajas", command=self.filtrar)
        self.historicas.pack(side="left", padx=(0, 8))
        boton(fechas, "Filtrar", self.filtrar, secundario=True).pack(side="left")
        if equipo_id:
            self.historicas.select()
            self.equipo.cargar(opciones_equipos(self.s.listar_equipos(estado="todos")), equipo_id)
        acciones = self.barra()
        for texto, accion in (("Nueva inspección", self.formulario), ("Detalle", self.detalle),
                              ("Editar", self.editar), ("Fotografías", self.fotos), ("Dar de baja", self.baja)):
            boton(acciones, texto, lambda f=accion: app.proteger(f), secundario=texto != "Nueva inspección",
                  peligro=texto == "Dar de baja").pack(side="left", padx=(0, 8))
        self.tabla = Tabla(self, [("Fecha local", 133), ("Equipo", 160), ("Técnico", 145),
                                  ("Resultado", 175), ("Registro", 75), ("Sincronización", 110)])
        self.tabla.pack(fill="both", expand=True)
        self.tabla.lista.bind("<Double-1>", lambda _: app.proteger(self.detalle))
        self.filtros = {}
        self.recargar()

    def filtrar(self):
        def aplicar():
            filtros = dict(desde=fecha_filtro(self.desde.get()), hasta=fecha_filtro(self.hasta.get(), hasta=True))
            if filtros["desde"] and filtros["hasta"] and filtros["desde"] >= filtros["hasta"]:
                raise ErrorNegocio("La fecha inicial debe ser anterior o igual a la final.")
            self.filtros = filtros
            self.recargar()
        self.app.proteger(aplicar)

    def recargar(self):
        self.tecnico.cargar(opciones_personas(self.s.listar_tecnicos(incluir_bajas=True)))
        self.equipo.cargar(opciones_equipos(self.s.listar_equipos(estado="todos")))
        filas = self.s.listar_inspecciones(tecnico_id=self.tecnico.identificador(), equipo_id=self.equipo.identificador(),
                                          resultado=RESULTADO_POR_LABEL.get(self.resultado.get()),
                                          incluir_bajas=bool(self.historicas.get()), **self.filtros)
        estados = {}
        for op in self.app.sync.pendientes():
            if op["entidad"] == "inspecciones":
                estados.setdefault(op["registro_id"], etiqueta(op["estado"]))
        self.tabla.cargar((i.id, (fecha(i.inspeccionada_en), i.equipo.codigo_inventario, i.tecnico.nombre_completo,
                                  etiqueta(i.resultado), "De baja" if i.eliminado_en else "Activa",
                                  estados.get(i.id, "Confirmada" if i.version else "Solo local"))) for i in filas)

    def editar(self):
        i, revision = self.s.leer_para_edicion("inspecciones", self.app.seleccion(self.tabla))
        return self.formulario(i, revision)

    def formulario(self, registro=None, revision=None):
        campos = [("resultado", "Resultado técnico", etiqueta(registro.resultado) if registro else "",
                   list(RESULTADO_POR_LABEL)),
                  ("observaciones", "Observaciones", (registro.observaciones or "") if registro else "", "multilinea")]
        if registro is None:
            tecnicos = opciones_personas(self.s.listar_tecnicos())
            equipos = opciones_equipos(self.s.listar_equipos())
            if not tecnicos or not equipos:
                raise ErrorNegocio("Registra al menos un técnico y un equipo activos antes de crear una inspección.")
            campos[:0] = [("tecnico", "Técnico", "", list(tecnicos)), ("equipo", "Equipo", "", list(equipos)),
                          ("fecha", "Fecha local · AAAA-MM-DD HH:MM", datetime.now().strftime("%Y-%m-%d %H:%M"), None)]

        def guardar(datos):
            resultado = RESULTADO_POR_LABEL[datos["resultado"]]
            observaciones = datos["observaciones"].strip() or None
            if registro:
                self.s.actualizar_inspeccion(registro.id, resultado, observaciones, revision_esperada=revision)
            else:
                self.s.registrar_inspeccion(tecnicos[datos["tecnico"]], equipos[datos["equipo"]],
                                            fecha_visita(datos["fecha"]), resultado, observaciones)

        return Formulario(self.app, "Editar inspección" if registro else "Nueva inspección", campos, guardar)

    def detalle(self):
        i = self.s.consultar_inspeccion(self.app.seleccion(self.tabla), incluir_bajas=True)
        if i is None:
            raise ErrorNegocio("La inspección ya no está disponible.")
        texto = (f"{i.equipo.codigo_inventario} · {i.equipo.nombre}\n"
                 f"Técnico: {i.tecnico.nombre_completo}\nFecha: {fecha(i.inspeccionada_en)}\n"
                 f"Resultado: {etiqueta(i.resultado)}\nVersión central conocida: {i.version}\n"
                 f"Registro: {i.id}\nBaja: {fecha(i.eliminado_en)}\n\n{i.observaciones or 'Sin observaciones.'}")
        ventana = mostrar_texto(self.app, "Detalle de inspección", texto)
        boton(ventana, "Ver fotografías", lambda: (ventana.destroy(), self.app.abrir("Evidencias", inspeccion_id=i.id))).pack(
            anchor="e", padx=20, pady=(0, 12))

    def fotos(self):
        self.app.abrir("Evidencias", inspeccion_id=self.app.seleccion(self.tabla))

    def baja(self):
        identificador = self.app.seleccion(self.tabla)
        if messagebox.askyesno("Confirmar baja", "¿Dar de baja la inspección y ocultarla de la vista activa?", parent=self.app):
            self.s.eliminar_inspeccion(identificador)
            self.app.actualizar()


class Evidencias(Pantalla):
    def __init__(self, padre, app, inspeccion_id=None):
        super().__init__(padre, app)
        self.s = app.servicios
        filtros = self.barra()
        self.inspeccion = Selector(filtros, "Selecciona una inspección", self.recargar, width=350)
        self.inspeccion.pack(side="left", padx=(0, 10))
        self.historicas = ctk.CTkCheckBox(filtros, text="Incluir bajas", command=self.recargar)
        self.historicas.pack(side="left")
        if inspeccion_id:
            visita = self.s.consultar_inspeccion(inspeccion_id, incluir_bajas=True)
            if visita and visita.eliminado_en:
                self.historicas.select()
        acciones = self.barra()
        for texto, accion in (("Adjuntar foto", self.adjuntar), ("Ver fotografía", self.ver),
                              ("Sustituir", self.sustituir), ("Dar de baja", self.baja)):
            boton(acciones, texto, lambda f=accion: app.proteger(f), secundario=texto != "Adjuntar foto",
                  peligro=texto == "Dar de baja").pack(side="left", padx=(0, 8))
        self.tabla = Tabla(self, [("Archivo", 245), ("Formato", 100), ("Tamaño en bytes", 125), ("Estado", 105)])
        self.tabla.pack(fill="both", expand=True)
        self.tabla.lista.bind("<Double-1>", lambda _: app.proteger(self.ver))
        self.recargar(inspeccion_id)

    def recargar(self, inspeccion_id=None):
        incluir = bool(self.historicas.get())
        visitas = self.s.listar_inspecciones(incluir_bajas=incluir)
        self.inspeccion.cargar({f"{i.equipo.codigo_inventario} · {fecha(i.inspeccionada_en)} · {str(i.id)[:8]}": i.id
                                for i in visitas}, inspeccion_id)
        elegida = self.inspeccion.identificador()
        fotos = self.s.listar_evidencias(elegida, incluir_bajas=incluir) if elegida else []
        self.tabla.cargar((e.id, (e.nombre_archivo, e.tipo_mime, f"{e.tamano_bytes:,}".replace(",", " "),
                                 "De baja" if e.eliminado_en else "Registrada")) for e in fotos)

    def elegir_archivo(self):
        ruta = filedialog.askopenfilename(parent=self.app, title="Seleccionar fotografía",
                                          filetypes=[("Fotografías JPEG y PNG", "*.jpeg *.jpg *.png *.JPEG *.JPG *.PNG")])
        return leer_foto(ruta) if ruta else None

    def adjuntar(self):
        identificador = self.inspeccion.identificador()
        if identificador is None:
            raise ErrorNegocio("Selecciona una inspección.")
        foto = self.elegir_archivo()
        if foto:
            self.s.adjuntar_evidencia(identificador, *foto)
            self.app.actualizar()

    def ver(self):
        contenido = self.s.recuperar_fotografia(self.app.seleccion(self.tabla), incluir_bajas=bool(self.historicas.get()))
        imagen, _ = imagen_reducida(contenido)
        ventana = ctk.CTkToplevel(self.app)
        ventana.title("Fotografía de inspección")
        ventana.transient(self.app)
        ventana.imagen = ctk.CTkImage(light_image=imagen, size=imagen.size)
        ctk.CTkLabel(ventana, text="", image=ventana.imagen).pack(padx=20, pady=20)
        return ventana

    def sustituir(self):
        identificador = self.app.seleccion(self.tabla)
        foto = self.elegir_archivo()
        if foto and messagebox.askyesno("Sustituir fotografía", "¿Registrar la nueva foto y dar de baja la anterior?",
                                       parent=self.app):
            self.s.sustituir_evidencia(identificador, *foto)
            self.app.actualizar()

    def baja(self):
        identificador = self.app.seleccion(self.tabla)
        if messagebox.askyesno("Confirmar baja", "¿Dar de baja la fotografía seleccionada?", parent=self.app):
            self.s.eliminar_evidencia(identificador)
            self.app.actualizar()
