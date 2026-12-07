import os
from uuid import uuid4

import pytest
from sqlalchemy.schema import CreateSchema, DropSchema

from fieldsync.configuracion import url_postgres
from fieldsync.persistencia import (
    crear_motor_postgres,
    crear_motor_sqlite,
    inicializar_postgres,
    inicializar_sqlite,
)


@pytest.fixture
def sqlite(tmp_path):
    motor = crear_motor_sqlite(tmp_path / "datos" / "pruebas.db")
    try:
        inicializar_sqlite(motor)
        yield motor
    finally:
        motor.dispose()


@pytest.fixture(scope="session")
def postgres():
    if os.environ.get("FIELDSYNC_TEST_POSTGRES") != "1":
        pytest.skip("Activa PostgreSQL con FIELDSYNC_TEST_POSTGRES=1.")

    esquema = f"fieldsync_pruebas_{uuid4().hex}"
    url = url_postgres()
    control = crear_motor_postgres(url)
    motor = crear_motor_postgres(url.update_query_dict({"options": f"-csearch_path={esquema}"}))
    try:
        with control.begin() as conexion:
            conexion.execute(CreateSchema(esquema))
        try:
            inicializar_postgres(motor)
            yield motor
        finally:
            motor.dispose()
            with control.begin() as conexion:
                conexion.execute(DropSchema(esquema, cascade=True))
    finally:
        control.dispose()


@pytest.fixture(params=["sqlite", "postgres"])
def motor(request):
    return request.getfixturevalue(request.param)
