"""Rol de la aplicacion en parqueadero (seguridad S3b): la app deja de conectarse como duena de la
base. Crea parqueadero_app en esta instancia de Postgres (o le pone la contrasena de
POSTGRES_APP_PASSWORD si ya existe), le da lectura y escritura en las tablas y le quita lo que no
debe hacer: UPDATE y DELETE en auditoria_parqueadero, DELETE en zonas y espacios (los puestos se
retiran, no se borran; punto 5) y escribir en alembic_version. mantenimientos conserva DELETE:
habilitar un puesto borra su bitacora. Corre con el dueno (DATABASE_URL_MIGRACIONES); el downgrade
quita los permisos pero no borra el rol, que es de toda la instancia (lo usa tambien la base _test).

Revision ID: 0005_rol_de_la_app
Revises: 0004_retirar_puestos
Create Date: 2026-11-28

"""
import os
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# Identificadores de Alembic: esta es la 0005 y va despues de la 0004.
revision: str = "0005_rol_de_la_app"
down_revision: Union[str, None] = "0004_retirar_puestos"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROL = "parqueadero_app"


# Crea el rol o le cambia la contrasena: al servidor solo llega el verificador SCRAM, nunca la clave, y los errores no la muestran.
def _crear_o_actualizar_rol(clave: str) -> None:
    conexion = op.get_bind()
    existe = conexion.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :rol"), {"rol": ROL}).scalar()
    accion = "ALTER" if existe else "CREATE"
    try:
        pgconn = conexion.connection.dbapi_connection.pgconn
        verificador = pgconn.encrypt_password(clave.encode(), ROL.encode(), b"scram-sha-256").decode()
        sentencia = conexion.execute(
            sa.text("SELECT format(CAST(:plantilla AS text), CAST(:rol AS text), CAST(:verificador AS text))"),
            {
                "plantilla": f"{accion} ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L",
                "rol": ROL,
                "verificador": verificador,
            },
        ).scalar()
        conexion.exec_driver_sql(sentencia)
    except Exception:
        raise RuntimeError(f"No se pudo crear o actualizar el rol {ROL} (el detalle se oculta porque lleva la clave)") from None


# Aplica la migracion: rol, permisos de lectura y escritura y, al final, lo que se le quita.
def upgrade() -> None:
    clave = os.environ.get("POSTGRES_APP_PASSWORD")
    if not clave:
        raise RuntimeError("Falta POSTGRES_APP_PASSWORD: la clave del rol parqueadero_app va en el .env")
    _crear_o_actualizar_rol(clave)

    # Conexion a esta base y privilegios por defecto para las tablas que cree el dueno mas adelante.
    op.execute(
        sa.text(
            f"""
            DO $$
            BEGIN
                EXECUTE format('GRANT CONNECT ON DATABASE %I TO {ROL}', current_database());
                EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                               'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {ROL}', current_user);
                EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                               'GRANT USAGE, SELECT ON SEQUENCES TO {ROL}', current_user);
            END
            $$
            """
        )
    )
    op.execute(sa.text(f"GRANT USAGE ON SCHEMA public TO {ROL}"))
    op.execute(sa.text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {ROL}"))
    op.execute(sa.text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {ROL}"))

    # La bitacora solo se agrega, zonas y puestos nunca se borran y la app no cambia la version de las migraciones.
    op.execute(sa.text(f"REVOKE UPDATE, DELETE ON auditoria_parqueadero FROM {ROL}"))
    op.execute(sa.text(f"REVOKE DELETE ON zonas, espacios FROM {ROL}"))
    op.execute(sa.text(f"REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM {ROL}"))


# Deshace la migracion: quita los permisos y los privilegios por defecto en esta base, sin borrar el rol.
def downgrade() -> None:
    op.execute(
        sa.text(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROL}') THEN
                    EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {ROL}';
                    EXECUTE 'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {ROL}';
                    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                                   'REVOKE ALL ON TABLES FROM {ROL}', current_user);
                    EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                                   'REVOKE ALL ON SEQUENCES FROM {ROL}', current_user);
                    EXECUTE 'REVOKE USAGE ON SCHEMA public FROM {ROL}';
                    EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM {ROL}', current_database());
                END IF;
            END
            $$
            """
        )
    )
