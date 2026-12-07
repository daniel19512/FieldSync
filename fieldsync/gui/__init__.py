"""Aplicación de escritorio de FieldSync para WSL."""

import argparse
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from tkinter import TclError, messagebox

import customtkinter as ctk
from sqlalchemy.exc import SQLAlchemyError

from ..configuracion import intervalo_sincronizacion
from ..persistencia import crear_motor_sqlite
from ..servicios import ErrorNegocio, ServiciosLocales
from ..sincronizacion import MotorSincronizacion
from .componentes import (
    AMBAR, AZUL, FONDO, OSCURO, PANEL, ROJO, SECUNDARIO, TEXTO, VERDE, configurar_tablas, etiqueta,
)
from .registros import Evidencias, Inspecciones, Registros
from .supervision import Cola, Historial, Resumen


MODULOS = ("Resumen", "Inspecciones", "Evidencias", "Equipos", "Técnicos", "Sincronización", "Conflictos", "Historial")


class Aplicacion(ctk.CTk):
    def __init__(self, motor, sync):
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=FONDO)
        self.motor = motor
        self.sync = sync
        self.servicios = ServiciosLocales(motor)
        self.intervalo = None
        self.error_inicio = None
        self.trabajo = None
        self._ejecutor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="FieldSync interfaz")
        self._cancelar = Event()
        self._cerrando = False
        self._cierre = None
        self._lectura_cambios = motor.raw_connection()
        self._version_local = None
        self._pulso = None
        self.pagina = None

        ruta = Path(motor.url.database).resolve()
        self.title(f"FieldSync · {ruta.name}")
        self.geometry("1190x790+40+40")
        self.minsize(940, 640)
        self.protocol("WM_DELETE_WINDOW", self.cerrar)
        configurar_tablas()
        self._distribuir(ruta)
        self.estado = self.sync.estado()
        self.abrir("Resumen")
        try:
            intervalo = intervalo_sincronizacion()
            self.sync.iniciar(intervalo)
            self.intervalo = intervalo
        except ValueError:
            self.error_inicio = "Revisa el intervalo de sincronización configurado."
        self._actualizar_estado()
        self._pulso = self.after(200, self._actualizar_periodicamente)

    def _distribuir(self, ruta):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        lateral = ctk.CTkFrame(self, width=206, corner_radius=0, fg_color=OSCURO)
        lateral.grid(row=0, column=0, sticky="ns")
        lateral.pack_propagate(False)
        ctk.CTkLabel(lateral, text="FieldSync", text_color="#ffffff",
                     font=ctk.CTkFont(size=27, weight="bold")).pack(anchor="w", padx=20, pady=(21, 0))
        ctk.CTkLabel(lateral, text="Inspecciones industriales", text_color="#b6cbe4").pack(
            anchor="w", padx=20, pady=(1, 20))
        self.navegacion = {}
        for nombre in MODULOS:
            boton = ctk.CTkButton(lateral, text=nombre, anchor="w", height=37, corner_radius=7,
                                  fg_color="transparent", hover_color="#233d60", text_color="#f0f5fc",
                                  command=lambda n=nombre: self.abrir(n))
            boton.pack(fill="x", padx=13, pady=2)
            self.navegacion[nombre] = boton
        dispositivo = ctk.CTkFrame(lateral, fg_color="#193350", corner_radius=8)
        dispositivo.pack(side="bottom", fill="x", padx=12, pady=15)
        ctk.CTkLabel(dispositivo, text="Archivo SQLite", text_color="#b6cbe4").pack(anchor="w", padx=10, pady=(7, 0))
        ctk.CTkLabel(dispositivo, text=ruta.name, wraplength=151, justify="left", text_color="#ffffff",
                     font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(0, 7))

        principal = ctk.CTkFrame(self, fg_color="transparent")
        principal.grid(row=0, column=1, sticky="nsew")
        principal.grid_columnconfigure(0, weight=1)
        principal.grid_rowconfigure(2, weight=1)
        barra = ctk.CTkFrame(principal, fg_color=PANEL, corner_radius=0)
        barra.grid(row=0, column=0, sticky="ew")
        self.indicadores = {}
        for clave in ("postgres", "sqlite", "pendientes", "ciclo"):
            badge = ctk.CTkLabel(barra, text="", padx=10, pady=2, corner_radius=8, height=27,
                                 font=ctk.CTkFont(size=12, weight="bold"))
            badge.pack(side="left", padx=(8 if self.indicadores else 20, 0), pady=12)
            self.indicadores[clave] = badge
        self.titulo = ctk.CTkLabel(principal, text="", text_color=TEXTO, font=ctk.CTkFont(size=31, weight="bold"))
        self.titulo.grid(row=1, column=0, sticky="w", padx=22, pady=(15, 11))
        self.contenido = ctk.CTkFrame(principal, fg_color="transparent")
        self.contenido.grid(row=2, column=0, padx=22, sticky="nsew")
        self.pie = ctk.CTkLabel(principal, text="", anchor="w", text_color=SECUNDARIO)
        self.pie.grid(row=3, column=0, sticky="ew", padx=22, pady=(4, 6))
        self.ruta = str(ruta)
        self.aviso(self.ruta)

    def aviso(self, mensaje):
        self.pie.configure(text=mensaje)

    def abrir(self, nombre, **contexto):
        if self._cerrando:
            return
        def crear():
            if nombre in ("Técnicos", "Equipos"):
                entidad = "tecnicos" if nombre == "Técnicos" else "equipos"
                return Registros(self.contenido, self, entidad)
            if nombre in ("Sincronización", "Conflictos"):
                return Cola(self.contenido, self, conflictos=nombre == "Conflictos")
            clase = {"Resumen": Resumen, "Inspecciones": Inspecciones,
                     "Evidencias": Evidencias, "Historial": Historial}[nombre]
            return clase(self.contenido, self, **contexto)
        try:
            pagina = crear()
            pagina.recargar()
        except (ErrorNegocio, SQLAlchemyError) as error:
            self._mostrar_error(error)
            return
        if self.pagina is not None:
            self.pagina.destroy()
        self.pagina = pagina
        self.pagina.pack(fill="both", expand=True)
        self.titulo.configure(text=nombre)
        for texto, boton in self.navegacion.items():
            boton.configure(fg_color=AZUL if texto == nombre else "transparent")

    @staticmethod
    def seleccion(tabla):
        identificador = tabla.seleccion()
        if identificador is None:
            raise ErrorNegocio("Selecciona un registro de la tabla.")
        return identificador

    def _mostrar_error(self, error, padre=None):
        mensaje = str(error) if isinstance(error, ErrorNegocio) else "La operación no pudo completarse. Revisa el estado de las bases."
        messagebox.showerror("FieldSync", mensaje, parent=padre or self)

    def proteger(self, funcion, *, padre=None):
        try:
            funcion()
        except (ErrorNegocio, SQLAlchemyError, OSError) as error:
            self._mostrar_error(error, padre)
            return False
        return True

    def _badge(self, clave, texto, color, fondo):
        self.indicadores[clave].configure(text=texto, text_color=color, fg_color=fondo)

    def _actualizar_estado(self):
        self.estado = self.sync.estado()
        estado = self.estado
        conexion = estado["ultima_conectividad"]
        if conexion == "online":
            self._badge("postgres", "PostgreSQL disponible", VERDE, "#dff2e7")
        elif conexion == "offline":
            self._badge("postgres", "PostgreSQL sin conexión", AMBAR, "#fff0d3")
        elif self.error_inicio or estado["resultado_ultimo_ciclo"] == "con_incidencias":
            self._badge("postgres", "PostgreSQL requiere revisión", ROJO, "#fbe7ea")
        else:
            self._badge("postgres", "PostgreSQL por verificar", SECUNDARIO, "#e7eef7")
        self._badge("sqlite", "SQLite disponible", VERDE, "#dff2e7")
        n = estado["pendientes"]
        self._badge("pendientes", f"{n} pendientes", AMBAR if n else SECUNDARIO, "#fff0d3" if n else "#e7eef7")
        if self.error_inicio:
            self._badge("ciclo", "Sincronización detenida", ROJO, "#fbe7ea")
            self.aviso(self.error_inicio)
        elif estado["en_curso"]:
            self._badge("ciclo", "Sincronizando", AZUL, "#e3efff")
        elif estado["conflictos"]:
            self._badge("ciclo", f"{estado['conflictos']} conflictos", ROJO, "#fbe7ea")
        else:
            self._badge("ciclo", etiqueta(estado["resultado_ultimo_ciclo"]) if estado["resultado_ultimo_ciclo"]
                        else "En espera", SECUNDARIO, "#e7eef7")

    def actualizar(self):
        self._actualizar_estado()
        if self.pagina is not None:
            self.pagina.recargar()

    def _actualizar_periodicamente(self):
        self._pulso = None
        if self._cerrando:
            return
        try:
            if self.trabajo and self.trabajo[0].done():
                futuro, al_terminar = self.trabajo
                self.trabajo = None
                try:
                    al_terminar(futuro.result())
                except (ErrorNegocio, OSError, SQLAlchemyError, ValueError) as error:
                    self._mostrar_error(error)
            if self._cerrando:
                return
            cursor = self._lectura_cambios.cursor()
            try:
                version, = cursor.execute("PRAGMA data_version").fetchone()
            finally:
                cursor.close()
            self._actualizar_estado()
            if self.pagina is not None and version != self._version_local:
                self.pagina.recargar()
                self._version_local = version
            if isinstance(self.pagina, Cola):
                self.pagina.actualizar_controles()
        except (ErrorNegocio, OSError, sqlite3.Error, SQLAlchemyError):
            self._badge("sqlite", "SQLite requiere revisión", ROJO, "#fbe7ea")
        finally:
            if not self._cerrando:
                self._pulso = self.after(950, self._actualizar_periodicamente)

    def en_segundo_plano(self, operacion, al_terminar):
        if self._cerrando:
            return
        if self.trabajo:
            self.aviso("Ya hay una consulta o sincronización solicitada.")
            return
        self.trabajo = (self._ejecutor.submit(operacion), al_terminar)
        if isinstance(self.pagina, Cola):
            self.pagina.actualizar_controles()
        self.aviso("Procesando solicitud…")

    def sincronizar(self):
        if self.sync.estado()["en_curso"]:
            self.aviso("La sincronización automática está en curso.")
            return
        self.en_segundo_plano(lambda: self.sync.ciclo(self._cancelar),
                               lambda estado: self.aviso(f"Resultado del ciclo · {etiqueta(estado)}"))

    def cerrar(self):
        if self._cerrando:
            return
        self._cerrando = True
        self._cancelar.set()
        if self._pulso is not None:
            self.after_cancel(self._pulso)
        self.aviso("Finalizando la sincronización…")
        self._cierre = self._ejecutor.submit(self._liberar)
        self.after(50, self._comprobar_cierre)

    def _liberar(self):
        while True:
            try:
                self.sync.cerrar()
                return
            except ErrorNegocio:
                # Mantener la ventana receptiva mientras termina la llamada central.
                continue

    def _comprobar_cierre(self):
        if not self._cierre.done():
            self.after(80, self._comprobar_cierre)
            return
        self._ejecutor.shutdown(wait=False)
        self._lectura_cambios.close()
        self.motor.dispose()
        self.destroy()


def ejecutar(argumentos):
    parser = argparse.ArgumentParser(prog="python -m fieldsync gui", description="Abre FieldSync en el entorno gráfico.")
    parser.parse_args(argumentos)
    motor = None
    try:
        motor = crear_motor_sqlite()
        sync = MotorSincronizacion(motor)
        app = Aplicacion(motor, sync)
        app.mainloop()
    except TclError as error:
        print(f"No se pudo abrir la interfaz de Tk: {error}", file=sys.stderr)
        return 1
    except (ErrorNegocio, OSError, SQLAlchemyError):
        print("No se pudo abrir la base SQLite local. Revisa SQLITE_PATH.", file=sys.stderr)
        return 1
    finally:
        if motor is not None:
            motor.dispose()
    return 0
