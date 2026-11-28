"""Rol de la aplicacion en parqueadero (seguridad S3b): la app entra como parqueadero_app y no puede
cambiar ni borrar la bitacora, borrar zonas ni puestos (se retiran, no se borran) ni escribir en
alembic_version; si pone y quita mantenimientos, que borran su bitacora. La migracion 0005 sube,
baja, vuelve a subir y falla sin POSTGRES_APP_PASSWORD. Requiere DATABASE_URL /
DATABASE_URL_MIGRACIONES en el entorno; la base de pruebas la prepara conftest."""

import os

import pytest

if not os.environ.get("DATABASE_URL"):
    pytest.skip("requiere DATABASE_URL de una BD de pruebas", allow_module_level=True)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from psycopg.errors import InsufficientPrivilege  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402

from app.db.session import SessionLocal, engine, engine_dueno  # noqa: E402
from tests.conftest import RAIZ  # noqa: E402
from tests.test_cupos import API, _espacio, admin, client, zona  # noqa: E402,F401

ROL_APP = "parqueadero_app"
ANTES = "0004_retirar_puestos"


# Corre la sentencia con la app y comprueba que Postgres la niega por permisos.
def _negado(sql: str) -> None:
    with SessionLocal() as db:
        with pytest.raises(ProgrammingError) as error:
            db.execute(text(sql))
        db.rollback()
    assert isinstance(error.value.orig, InsufficientPrivilege)


def test_la_app_no_es_la_duena_de_la_base():
    with SessionLocal() as db:
        assert db.execute(text("SELECT current_user")).scalar() == ROL_APP
        assert db.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar() is False


def test_la_app_no_cambia_la_bitacora():
    _negado("UPDATE auditoria_parqueadero SET motivo = motivo WHERE false")


def test_la_app_no_borra_la_bitacora():
    _negado("DELETE FROM auditoria_parqueadero WHERE false")


def test_la_app_no_borra_zonas():
    _negado("DELETE FROM zonas WHERE false")


def test_la_app_no_borra_puestos():
    _negado("DELETE FROM espacios WHERE false")


def test_la_app_no_escribe_en_alembic_version():
    _negado("INSERT INTO alembic_version (version_num) VALUES ('9999_falsa')")


def test_la_app_no_cambia_la_version_de_las_migraciones():
    _negado("UPDATE alembic_version SET version_num = version_num")


def test_la_app_pone_y_quita_mantenimientos(client, admin, zona):
    espacio = _espacio(client, admin, zona["id"], codigo="P-01")
    r = client.post(f"{API}/espacios/{espacio['id']}/mantenimiento", headers=admin, json={"motivo": "Prueba de permisos"})
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/espacios/{espacio['id']}/habilitar", headers=admin)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        quedan = db.execute(
            text("SELECT count(*) FROM mantenimientos WHERE espacio_id = :id"), {"id": espacio["id"]}
        ).scalar()
    assert quedan == 0


# --- Migracion 0005_rol_de_la_app ---


@pytest.fixture
def configuracion():
    """Configuracion de Alembic. Al terminar, la base vuelve a la ultima migracion aunque el test falle a medias."""
    configuracion = Config(str(RAIZ / "alembic.ini"))
    configuracion.set_main_option("script_location", str(RAIZ / "alembic"))
    engine.dispose()
    engine_dueno.dispose()
    yield configuracion
    engine.dispose()
    engine_dueno.dispose()
    command.upgrade(configuracion, "head")


# Con el dueno: por debajo de la 0005 la app no puede leer ni alembic_version.
def _escalares(sql: str, **parametros):
    with engine_dueno.connect() as conexion:
        return conexion.execute(text(sql), parametros).scalars().all()


def _permisos():
    esperados = {
        ("zonas", "UPDATE"): True,
        ("zonas", "DELETE"): False,
        ("espacios", "INSERT"): True,
        ("espacios", "UPDATE"): True,
        ("espacios", "DELETE"): False,
        ("mantenimientos", "DELETE"): True,
        ("auditoria_parqueadero", "SELECT"): True,
        ("auditoria_parqueadero", "INSERT"): True,
        ("auditoria_parqueadero", "UPDATE"): False,
        ("auditoria_parqueadero", "DELETE"): False,
        ("alembic_version", "SELECT"): True,
        ("alembic_version", "INSERT"): False,
        ("alembic_version", "UPDATE"): False,
    }
    reales = {
        (tabla, permiso): _escalares(
            "SELECT has_table_privilege(:rol, CAST(:tabla AS regclass), :permiso)", rol=ROL_APP, tabla=tabla, permiso=permiso
        )[0]
        for tabla, permiso in esperados
    }
    return reales, esperados


def test_0005_da_y_quita_los_permisos_del_rol_y_falla_sin_su_clave(configuracion, monkeypatch):
    reales, esperados = _permisos()
    assert reales == esperados

    command.downgrade(configuracion, ANTES)
    engine_dueno.dispose()
    reales, _ = _permisos()
    assert not any(reales.values())
    assert _escalares("SELECT count(*) FROM pg_roles WHERE rolname = :rol", rol=ROL_APP) == [1]  # el rol no se borra

    command.upgrade(configuracion, "0005_rol_de_la_app")
    engine_dueno.dispose()
    reales, esperados = _permisos()
    assert reales == esperados

    command.downgrade(configuracion, ANTES)
    engine_dueno.dispose()
    clave = os.environ["POSTGRES_APP_PASSWORD"]
    monkeypatch.delenv("POSTGRES_APP_PASSWORD")
    try:
        with pytest.raises(RuntimeError, match="Falta POSTGRES_APP_PASSWORD"):
            command.upgrade(configuracion, "head")
        engine_dueno.dispose()
        assert _escalares("SELECT version_num FROM alembic_version") == [ANTES]
    finally:
        os.environ["POSTGRES_APP_PASSWORD"] = clave
