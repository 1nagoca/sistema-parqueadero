import { useCallback, useEffect, useRef, useState } from "react";

import ZoneCard from "@/components/map/ZoneCard";
import { useAuth } from "@/context/useAuth";
import { listarMisAccesos } from "@/services/api/accesos";
import { listarEspacios } from "@/services/api/espacios";
import { listarZonas } from "@/services/api/zonas";
import { useActualizacionesZona } from "@/services/realtime/useActualizacionesZona";
import type { Espacio, Zona } from "@/types/api";

// Mapa de cupos en tiempo real que ve cualquier usuario.
export default function ParkingMapPage() {
  const { usuario, cerrarSesion } = useAuth();
  const [zonas, setZonas] = useState<Zona[]>([]);
  const [espaciosPorZona, setEspaciosPorZona] = useState<Record<string, Espacio[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [actualizadoEn, setActualizadoEn] = useState<Date | null>(null);
  // Puestos donde estan las motos del estudiante; undefined: sin marca (otro rol o la consulta fallo).
  const [misEspacios, setMisEspacios] = useState<Set<string>>();
  // Numero de la ultima consulta: una respuesta vieja que llega tarde no pisa a la nueva.
  const ultimaConsulta = useRef(0);
  const esEstudiante = usuario?.rol === "estudiante";

  // Trae las zonas y los espacios de cada una.
  const cargar = useCallback(async () => {
    try {
      const datosZonas = await listarZonas();
      setZonas(datosZonas);

      const listas = await Promise.all(datosZonas.map((zona) => listarEspacios(zona.id)));
      const mapa: Record<string, Espacio[]> = {};
      datosZonas.forEach((zona, indice) => {
        mapa[zona.id] = listas[indice];
      });
      setEspaciosPorZona(mapa);
      setActualizadoEn(new Date());
      setError(null);
    } catch {
      setError("No se pudo cargar el mapa de cupos");
    }
  }, []);

  // Solo el estudiante pregunta por sus motos. Va aparte del mapa: si falla, el mapa sigue igual y sin la marca.
  const cargarMisEspacios = useCallback(async () => {
    if (!esEstudiante) return;
    const consulta = ++ultimaConsulta.current;
    let ids: Set<string> | undefined;
    try {
      const accesos = await listarMisAccesos();
      ids = new Set(accesos.flatMap((acceso) => acceso.espacio_id ?? []));
    } catch {
      ids = undefined;
    }
    if (consulta === ultimaConsulta.current) setMisEspacios(ids);
  }, [esEstudiante]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  useEffect(() => {
    cargarMisEspacios();
  }, [cargarMisEspacios]);

  // El mapa se refresca solo cuando backend-parqueadero avisa por /ws/zonas (tras cada entrada/salida),
  // sin necesidad de polling; con el mismo aviso se refrescan los puestos del estudiante.
  useActualizacionesZona(() => {
    cargar();
    cargarMisEspacios();
  });

  return (
    <div className="min-h-screen bg-gray-100 p-4 pb-24 sm:p-6">
      <header className="mb-6 flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900 sm:text-2xl">Mapa de Parqueadero</h1>
          {usuario && <p className="text-sm text-gray-500">{usuario.nombre_completo}</p>}
        </div>
        <button onClick={cerrarSesion} className="text-sm text-gray-500 underline">
          Cerrar sesion
        </button>
      </header>

      {actualizadoEn && (
        <p className="mb-4 text-right text-xs text-gray-400">
          Actualizado {actualizadoEn.toLocaleTimeString("es-CO")}
        </p>
      )}

      {error && <p className="mb-4 rounded-xl bg-red-100 p-3 text-red-800">{error}</p>}

      <div className="space-y-4">
        {zonas.map((zona) => (
          <ZoneCard
            key={zona.id}
            zona={zona}
            espacios={espaciosPorZona[zona.id] ?? []}
            misEspacios={misEspacios}
          />
        ))}
        {zonas.length === 0 && !error && <p className="text-center text-gray-400">Cargando zonas...</p>}
      </div>
    </div>
  );
}
