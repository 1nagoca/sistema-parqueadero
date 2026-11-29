"""Zonas, espacios y cupos (RN-01 y RN-02). Requiere DATABASE_URL / SECRET_KEY en el entorno;
la base de pruebas la prepara conftest."""

import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

if not os.environ.get("DATABASE_URL"):
    pytest.skip("requiere DATABASE_URL de una BD de pruebas", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402
from jose import jwt  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402

API = settings.API_V1_PREFIX


def _token(rol: str | None) -> dict:
    payload = {"sub": str(uuid.uuid4()), "exp": datetime.now(timezone.utc) + timedelta(minutes=5)}
    if rol is not None:
        payload["rol"] = rol
    return {"Authorization": f"Bearer {jwt.encode(payload, settings.SECRET_KEY, algorithm='HS256')}"}


# La clave interna, como la manda accesos en cada llamada.
CLAVE = {"X-Clave-Interna": settings.CLAVE_INTERNA}


@pytest.fixture
def client():
    return TestClient(app, headers=CLAVE)


@pytest.fixture
def admin():
    return _token("admin")


@pytest.fixture
def zona(client, admin):
    r = client.post(
        f"{API}/zonas", headers=admin, json={"nombre": f"Zona {uuid.uuid4().hex[:8]}", "capacidad_total": 2}
    )
    assert r.status_code == 201, r.text
    return r.json()


def _espacio(client, admin, zona_id, codigo="A1"):
    r = client.post(f"{API}/espacios", headers=admin, json={"zona_id": zona_id, "codigo": codigo})
    assert r.status_code == 201, r.text
    return r.json()


def _cupos(client, admin, zona_id):
    return next(z for z in client.get(f"{API}/zonas", headers=admin).json() if z["id"] == zona_id)[
        "cupos_disponibles"
    ]


def test_autenticacion_y_roles_salen_del_token(client, zona):
    assert client.get(f"{API}/zonas").status_code == 401
    assert client.get(f"{API}/zonas", headers=_token(None)).status_code == 401  # token sin rol
    assert client.get(f"{API}/zonas", headers=_token("estudiante")).status_code == 200

    nueva = {"nombre": f"Zona {uuid.uuid4().hex[:8]}", "capacidad_total": 3}
    assert client.post(f"{API}/zonas", headers=_token("vigilante"), json=nueva).status_code == 403
    assert client.get(f"{API}/reportes/ocupacion", headers=_token("vigilante")).status_code == 403


def test_ocupar_descuenta_hasta_agotar_y_liberar_devuelve(client, admin, zona):
    solicitud = {"zona_id": zona["id"]}

    assert client.post("/interno/cupos/ocupar", json=solicitud).json()["cupos_disponibles"] == 1
    assert client.post("/interno/cupos/ocupar", json=solicitud).json()["cupos_disponibles"] == 0
    assert client.post("/interno/cupos/ocupar", json=solicitud).status_code == 409  # RN-01
    assert _cupos(client, admin, zona["id"]) == 0

    assert client.post("/interno/cupos/liberar", json=solicitud).json()["cupos_disponibles"] == 1
    assert client.post("/interno/cupos/liberar", json=solicitud).json()["cupos_disponibles"] == 2
    assert client.post("/interno/cupos/liberar", json=solicitud).status_code == 409  # ya en capacidad total


def test_arranque_y_movimientos_de_puesto_quedan_en_la_consola(client, admin, zona, caplog):
    caplog.set_level(logging.INFO)
    with TestClient(app):
        pass
    assert "Parqueadero: base de datos" in caplog.text and "conectada" in caplog.text

    espacio = _espacio(client, admin, zona["id"], codigo="L1")
    solicitud = {"zona_id": zona["id"], "espacio_id": espacio["id"]}
    assert client.post("/interno/cupos/ocupar", json=solicitud).status_code == 200
    assert f"puesto L1 ocupado en {zona['nombre']}; quedan 1 de 2 cupos" in caplog.text
    assert client.post("/interno/cupos/liberar", json=solicitud).status_code == 200
    assert f"puesto L1 liberado en {zona['nombre']}; quedan 2 de 2 cupos" in caplog.text


def test_espacio_ocupado_no_descuenta_el_cupo(client, admin, zona):
    espacio = _espacio(client, admin, zona["id"])
    solicitud = {"zona_id": zona["id"], "espacio_id": espacio["id"]}

    assert client.post("/interno/cupos/ocupar", json=solicitud).status_code == 200
    # El espacio ya no esta libre: se rechaza y el cupo de la zona no se pierde.
    assert client.post("/interno/cupos/ocupar", json=solicitud).status_code == 409
    assert _cupos(client, admin, zona["id"]) == 1

    estados = {e["id"]: e["estado"] for e in client.get(f"{API}/espacios", headers=admin).json()}
    assert estados[espacio["id"]] == "ocupado"

    assert client.post("/interno/cupos/liberar", json=solicitud).status_code == 200
    estados = {e["id"]: e["estado"] for e in client.get(f"{API}/espacios", headers=admin).json()}
    assert estados[espacio["id"]] == "libre"

    codigos = client.get("/interno/espacios", params={"id": [espacio["id"]]}).json()
    assert codigos == [{"id": espacio["id"], "codigo": "A1"}]


def test_entradas_simultaneas_no_sobrevenden_cupos(client, zona):
    """RN-01 bajo concurrencia: 10 entradas a la vez sobre 2 cupos, solo 2 pasan."""
    solicitud = {"zona_id": zona["id"]}
    with ThreadPoolExecutor(max_workers=10) as hilos:
        codigos = list(
            hilos.map(lambda _: client.post("/interno/cupos/ocupar", json=solicitud).status_code, range(10))
        )
    assert codigos.count(200) == 2
    assert codigos.count(409) == 8


def test_espacio_de_otra_zona_no_se_ocupa(client, admin, zona):
    otra = client.post(
        f"{API}/zonas", headers=admin, json={"nombre": f"Zona {uuid.uuid4().hex[:8]}", "capacidad_total": 2}
    ).json()
    espacio = _espacio(client, admin, otra["id"])

    r = client.post("/interno/cupos/ocupar", json={"zona_id": zona["id"], "espacio_id": espacio["id"]})
    assert r.status_code == 409
    assert _cupos(client, admin, zona["id"]) == 2
    estados = {e["id"]: e["estado"] for e in client.get(f"{API}/espacios", headers=admin).json()}
    assert estados[espacio["id"]] == "libre"


def test_interno_exige_la_clave_interna(client, admin, zona):
    sin_clave = TestClient(app)

    r = sin_clave.get("/interno/espacios")
    assert r.status_code == 401
    assert r.json()["detail"] == "Clave interna invalida"
    assert sin_clave.get("/interno/espacios", headers={"X-Clave-Interna": "otra-clave"}).status_code == 401
    assert sin_clave.get("/interno/espacios", headers=CLAVE).status_code == 200
    # sin clave no se toca el cupo
    assert sin_clave.post("/interno/cupos/ocupar", json={"zona_id": zona["id"]}).status_code == 401
    assert _cupos(client, admin, zona["id"]) == 2


# Estado de un puesto segun GET /espacios.
def _estado(client, admin, espacio):
    lista = client.get(f"{API}/espacios", headers=admin, params={"zona_id": espacio["zona_id"]}).json()
    return next(e["estado"] for e in lista if e["id"] == espacio["id"])


def test_liberar_dos_veces_el_mismo_puesto_suma_un_solo_cupo(client, admin, zona):
    espacio = _espacio(client, admin, zona["id"])
    solicitud = {"zona_id": zona["id"], "espacio_id": espacio["id"]}
    assert client.post("/interno/cupos/ocupar", json=solicitud).json()["cupos_disponibles"] == 1

    assert client.post("/interno/cupos/liberar", json=solicitud).json()["cupos_disponibles"] == 2
    # el reintento de una compensacion no cuenta doble
    r = client.post("/interno/cupos/liberar", json=solicitud)
    assert r.status_code == 200 and r.json()["cupos_disponibles"] == 2
    assert _cupos(client, admin, zona["id"]) == 2
    assert _estado(client, admin, espacio) == "libre"



def test_liberar_un_puesto_ya_libre_no_avisa_ni_anota_liberado(client, admin, zona, monkeypatch, caplog):
    from app.services import realtime_service

    avisos = []
    monkeypatch.setattr(realtime_service, "broadcast_actualizacion_zona", lambda zona_id, cupos: avisos.append(cupos))
    caplog.set_level(logging.INFO, logger="app.api.v1.routers.cupos")
    espacio = _espacio(client, admin, zona["id"])
    solicitud = {"zona_id": zona["id"], "espacio_id": espacio["id"]}
    assert client.post("/interno/cupos/ocupar", json=solicitud).status_code == 200

    caplog.clear()
    primera = client.post("/interno/cupos/liberar", json=solicitud)
    assert primera.status_code == 200 and primera.json()["cupos_disponibles"] == 2
    assert avisos == [1, 2] and "liberado" in caplog.text

    # el reintento responde igual, pero sin aviso al mapa ni linea de "liberado"
    caplog.clear()
    segunda = client.post("/interno/cupos/liberar", json=solicitud)
    assert segunda.status_code == 200 and segunda.json() == primera.json()
    assert avisos == [1, 2] and "liberado" not in caplog.text
    assert _cupos(client, admin, zona["id"]) == 2

def test_liberar_un_puesto_libre_o_de_otra_zona_no_cambia_el_contador(client, admin, zona):
    libre = _espacio(client, admin, zona["id"])
    otra = client.post(f"{API}/zonas", headers=admin, json={"nombre": f"Zona {uuid.uuid4().hex[:8]}", "capacidad_total": 2})
    ajeno = _espacio(client, admin, otra.json()["id"], codigo="B1")
    assert client.post("/interno/cupos/ocupar", json={"zona_id": otra.json()["id"], "espacio_id": ajeno["id"]}).status_code == 200
    assert client.post("/interno/cupos/ocupar", json={"zona_id": zona["id"]}).json()["cupos_disponibles"] == 1

    r = client.post("/interno/cupos/liberar", json={"zona_id": zona["id"], "espacio_id": libre["id"]})
    assert r.status_code == 200 and r.json()["cupos_disponibles"] == 1
    r = client.post("/interno/cupos/liberar", json={"zona_id": zona["id"], "espacio_id": ajeno["id"]})
    assert r.status_code == 200 and r.json()["cupos_disponibles"] == 1
    assert _cupos(client, admin, zona["id"]) == 1
    # el puesto de la otra zona sigue ocupado
    assert _estado(client, admin, ajeno) == "ocupado"


def test_liberar_un_puesto_con_la_zona_en_capacidad_total_da_409_y_no_lo_libera(client, admin, zona):
    espacio = _espacio(client, admin, zona["id"])
    assert client.post("/interno/cupos/ocupar", json={"zona_id": zona["id"], "espacio_id": espacio["id"]}).status_code == 200
    # la zona se llena por otro lado y el puesto sigue ocupado
    assert client.post("/interno/cupos/liberar", json={"zona_id": zona["id"]}).json()["cupos_disponibles"] == 2

    r = client.post("/interno/cupos/liberar", json={"zona_id": zona["id"], "espacio_id": espacio["id"]})
    assert r.status_code == 409
    assert _cupos(client, admin, zona["id"]) == 2
    assert _estado(client, admin, espacio) == "ocupado"
