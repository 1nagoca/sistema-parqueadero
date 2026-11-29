// Tipos de TypeScript con la forma de los datos de la API (copian los schemas de los backends).

// Valores fijos (coinciden con los enums de los backends).
export type RolUsuario = "estudiante" | "docente" | "administrativo" | "vigilante" | "admin";
export type TipoVehiculo = "carro" | "moto" | "bicicleta" | "otro";
export type EstadoEspacio = "libre" | "ocupado" | "mantenimiento";
export type TipoAcceso = "normal" | "visitante";
export type EstadoVerificacion = "pendiente" | "aprobado" | "rechazado";
export type TipoDocumento = "carnet" | "foto_placa" | "tarjeta_propiedad" | "foto_serial";
export type AccionAuditoria = "creacion" | "actualizacion" | "eliminacion";

// Usuario (identidad).
export interface Usuario {
  id: string;
  nombre_completo: string;
  correo_institucional: string;
  documento_identidad: string;
  telefono: string | null;
  rol: RolUsuario;
  universidad: string | null;
  estado_verificacion: EstadoVerificacion;
  motivo_rechazo: string | null;
  activo: boolean;
  creado_en: string;
  actualizado_en: string;
}

// Vehiculo (identidad); la moto electrica no tiene placa y va por su numero de serie.
export interface Vehiculo {
  id: string;
  placa: string | null;
  tipo_vehiculo: TipoVehiculo;
  marca: string | null;
  modelo: string | null;
  color: string | null;
  usuario_id: string | null;
  es_visitante: boolean;
  es_electrica: boolean;
  numero_serie: string | null;
  estado_verificacion: EstadoVerificacion;
  motivo_rechazo: string | null;
  creado_en: string;
}

// La moto que busca el vigilante: por su placa o, si es electrica, por su numero de serie.
export type MotoBuscada = { placa: string } | { numeroSerie: string };

// Moto con placa: la que devuelven la busqueda por placa y el registro de visitantes.
export interface VehiculoConPlaca extends Vehiculo {
  placa: string;
}

// Lo que ve el vigilante del dueno de una moto (RN-09).
export interface PropietarioVigilante {
  nombre_completo: string;
  tiene_carnet: boolean;
}

// Documento subido, sin la ruta del archivo.
export interface Documento {
  id: string;
  tipo: TipoDocumento;
  content_type: string;
  tamano_bytes: number;
  creado_en: string;
}

// Vehiculo o usuario junto con sus documentos.
export interface VehiculoConDocumentos extends Vehiculo {
  documentos: Documento[];
}

export interface UsuarioConDocumentos extends Usuario {
  documentos: Documento[];
}

// Item de la bandeja de verificacion del admin.
export interface SolicitudVerificacion {
  usuario: UsuarioConDocumentos;
  vehiculos: VehiculoConDocumentos[];
}

// Lo que envia el estudiante al registrarse.
export interface RegistroEstudiantePayload {
  nombre_completo: string;
  correo_institucional: string;
  documento_identidad: string;
  telefono?: string | null;
  password: string;
  acepta_tratamiento_datos: boolean;
}

// Zona (parqueadero).
export interface Zona {
  id: string;
  nombre: string;
  ubicacion_descripcion: string | null;
  capacidad_total: number;
  cupos_disponibles: number;
  activa: boolean;
  creado_en: string;
  actualizado_en: string;
}

// Espacio (parqueadero).
export interface Espacio {
  id: string;
  zona_id: string;
  codigo: string;
  estado: EstadoEspacio;
  tipo_espacio: string | null;
  creado_en: string;
  actualizado_en: string;
}

// Puesto que esta en mantenimiento ahora (bitacora del servicio de parqueadero).
export interface MantenimientoActivo {
  espacio_id: string;
  codigo: string;
  zona_id: string;
  motivo: string;
  inicio: string;
  iniciado_por_id: string;
}

// Acceso (accesos).
export interface Acceso {
  id: string;
  vehiculo_id: string;
  usuario_id: string | null;
  zona_id: string;
  espacio_id: string | null;
  tipo_acceso: TipoAcceso;
  fecha_hora_entrada: string;
  fecha_hora_salida: string | null;
  duracion_minutos: number | null;
  autorizado_por_id: string | null;
  justificacion: string | null;
  placa_detectada_por_alpr: boolean;
  confianza_alpr: string | null;
  es_electrica: boolean;
  numero_serie: string | null;
}

// Acceso abierto con su placa (o el serial de la electrica) y el codigo del espacio.
export interface AccesoActivo extends Acceso {
  placa: string | null;
  es_electrica: boolean;
  numero_serie: string | null;
  espacio_codigo: string | null;
}

// Lo que ve el estudiante de su moto adentro.
export interface MiAcceso {
  placa: string | null;
  es_electrica: boolean;
  numero_serie: string | null;
  espacio_id: string | null;
  espacio_codigo: string | null;
  fecha_hora_entrada: string;
}

// Lo que envia el vigilante al registrar una entrada.
export interface AccesoEntradaPayload {
  vehiculo_id: string;
  zona_id: string;
  espacio_id: string;
  usuario_id?: string | null;
  tipo_acceso: TipoAcceso;
  autorizado_por_id?: string | null;
  justificacion?: string | null;
  placa_detectada_por_alpr?: boolean;
  confianza_alpr?: number | null;
}

// Una pagina de la lista de usuarios (admin).
export interface UsuariosPagina {
  items: Usuario[];
  total: number;
  pagina: number;
  por_pagina: number;
}

// Filtros de la lista de usuarios; los vacios no se envian.
export interface FiltrosUsuarios {
  pagina?: number;
  por_pagina?: number;
  buscar?: string;
  rol?: RolUsuario;
  activo?: boolean;
}

// Lo que envia el admin al crear un usuario.
export interface UsuarioCreatePayload {
  nombre_completo: string;
  correo_institucional: string;
  documento_identidad: string;
  telefono?: string | null;
  rol: RolUsuario;
  password: string;
}

// Lo que envia el admin al crear una zona.
export interface ZonaCreatePayload {
  nombre: string;
  ubicacion_descripcion?: string | null;
  capacidad_total: number;
}

// Lo que envia el admin al crear un espacio.
export interface EspacioCreatePayload {
  zona_id: string;
  codigo: string;
  tipo_espacio?: string | null;
}

// Lo que envia el admin para crear los puestos del plano.
export interface EspacioLotePayload {
  zona_id: string;
  codigos: string[];
}

// Cuantos puestos se crearon y cuantos ya existian.
export interface EspacioLoteResultado {
  creados: number;
  existentes: number;
}

// Filtros de una bitacora de auditoria; las fechas van como AAAA-MM-DD.
export interface FiltrosAuditoria {
  desde?: string;
  hasta?: string;
  tabla_afectada?: string;
  pagina?: number;
  por_pagina?: number;
}

// Una pagina de una bitacora con el rango de fechas que se consulto.
export interface AuditoriaPagina {
  items: AuditoriaAcceso[];
  total: number;
  pagina: number;
  por_pagina: number;
  desde: string;
  hasta: string;
}

// Una traza de auditoria (sirve para las dos bitacoras).
export interface AuditoriaAcceso {
  id: string;
  tabla_afectada: string;
  registro_id: string;
  accion: AccionAuditoria;
  valores_anteriores: Record<string, unknown> | null;
  valores_nuevos: Record<string, unknown> | null;
  realizado_por_id: string;
  motivo: string | null;
  fecha_hora: string;
  ip_origen: string | null;
  // Datos para escribir la traza en frases; null si no es de un acceso, usuario o vehiculo.
  detalle?: DetalleAcceso | DetalleVerificacion | null;
  // Solo en la bitacora de verificaciones.
  realizado_por_nombre?: string | null;
}

// Datos del acceso de una traza (bitacora de accesos).
export interface DetalleAcceso {
  placa: string | null;
  es_electrica: boolean;
  numero_serie: string | null;
  tipo_acceso: TipoAcceso;
  zona_id: string;
  espacio_codigo: string | null;
  duracion_minutos: number | null;
}

// A quien se refiere una traza de verificaciones: el usuario, o la placa y su dueno.
export interface DetalleVerificacion {
  nombre: string | null;
  rol: RolUsuario | null;
  placa: string | null;
  numero_serie: string | null;
}
