package io.github.franciscoiglesis.fwbench

import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource

@Composable
internal fun Page.title() = stringResource(when (this) {
    Page.Home -> R.string.home
    Page.Firmware -> R.string.firmware
    Page.Programmer -> R.string.programmer
    Page.Upload -> R.string.upload
    Page.Serial -> R.string.serial
    Page.History -> R.string.history
    Page.Settings -> R.string.settings
})

@Composable
internal fun Channel.display() = label.replace(" / port ", " / ${stringResource(R.string.port)} ")

@Composable
internal fun localMessage(text: String) = translateMessage(text, LocalConfiguration.current.locales[0].language)

// Only operation summaries and known bridge diagnostics pass through this adapter.
// File names, metadata, protocol identifiers and UART payloads bypass it.
internal fun translateMessage(text: String, language: String): String {
    if (language != "es") return text
    return diagnosticPattern.replace(text) { spanish.getValue(it.value) }
}

private val spanish = mapOf(
    "Opening port…" to "Abriendo puerto…",
    "Operation failed. Check the selected file or USB connection." to "Falló la operación. Comprueba el archivo o la conexión USB.",
    "USB access granted. Start when ready." to "Acceso USB concedido. Ya puedes comenzar.",
    "USB access denied. Select the port to try again." to "Acceso USB denegado. Selecciona el puerto para reintentar.",
    "Interrupted. Check device state." to "Interrumpido. Comprueba el estado del dispositivo.",
    "Reading firmware…" to "Leyendo firmware…",
    "Package checksum verified." to "Suma de comprobación del paquete verificada.",
    "HEX validated. Select the MCU." to "HEX validado. Selecciona el MCU.",
    "Import failed." to "Error de importación.",
    "Adapter disconnected. Rescan USB." to "Adaptador desconectado. Vuelve a buscar puertos USB.",
    "Choose a connected USB port." to "Elige un puerto USB conectado.",
    "Choose a supported MCU and programmer." to "Elige un MCU y un programador compatibles.",
    "Identify this target again before programming." to "Vuelve a identificar el destino antes de programar.",
    "Select firmware first." to "Primero selecciona el firmware.",
    "Incomplete" to "Incompleto",
    "Queue full. Try again." to "Cola llena. Reintenta.",
    "Capture exported." to "Captura exportada.",
    "Could not export capture." to "No se pudo exportar la captura.",
    "USB permission lost. Select the device again." to "Se perdió el permiso USB. Vuelve a seleccionar el dispositivo.",
    "USB operations" to "Operaciones USB",
    "Stopped. Check device state before retrying." to "Detenido. Comprueba el estado del dispositivo antes de reintentar.",
    "Adapter disconnected. Select the port again." to "Adaptador desconectado. Vuelve a seleccionar el puerto.",
    "Stopped before connecting." to "Detenido antes de conectar.",
    "Request USB access again." to "Solicita acceso USB de nuevo.",
    "Checking device signature…" to "Comprobando la firma del dispositivo…",
    "UART disconnected. Check the capture." to "UART desconectado. Comprueba la captura.",
    "Cannot read the filename. Choose a local .hex or .fwpack file." to "No se puede leer el nombre. Elige un archivo local .hex o .fwpack.",
    "Could not open firmware." to "No se pudo abrir el firmware.",
    "Choose a file up to 4 MiB." to "Elige un archivo de hasta 4 MiB.",
    "Invalid Intel HEX encoding." to "Codificación Intel HEX inválida.",
    "Invalid Intel HEX length, type or checksum." to "Longitud, tipo o suma de comprobación Intel HEX incorrectos.",
    "Intel HEX data outside the selected flash region." to "Datos Intel HEX fuera de la región de flash seleccionada.",
    "Invalid Intel HEX address record." to "Registro de dirección Intel HEX inválido.",
    "Intel HEX is empty or missing its end record." to "Intel HEX vacío o sin registro final.",
    "Overlapping Intel HEX addresses." to "Direcciones Intel HEX superpuestas.",
    "Missing or invalid firmware target or build metadata." to "Destino o metadatos de compilación ausentes o inválidos.",
    "Invalid or private build parameters." to "Parámetros de compilación privados o inválidos.",
    "Mobile package exceeds 4 MiB." to "El paquete supera los 4 MiB.",
    "Select a file up to 4 MiB." to "Selecciona un archivo de hasta 4 MiB.",
    "Invalid Workbench package. Export a new v1 package." to "Paquete de Workbench inválido. Exporta un nuevo paquete v1.",
    "Firmware checksum mismatch. Export the package again." to "Suma de comprobación incorrecta. Vuelve a exportar el paquete.",
    "Choose an Intel HEX file or a .fwpack package." to "Elige un archivo Intel HEX o un paquete .fwpack.",
    "No complete jtag2updi reply. Check the channel and wiring." to "Respuesta incompleta de jtag2updi. Comprueba el canal y el cableado.",
    "Invalid programmer frame. Reconnect the programmer." to "Trama inválida. Vuelve a conectar el programador.",
    "Programmer CRC error. Check the USB connection." to "Error CRC del programador. Comprueba la conexión USB.",
    "Programmer rejected command" to "El programador rechazó el comando",
    "Check target power and UPDI." to "Comprueba la alimentación del destino y la conexión UPDI.",
    "Incomplete programmer response." to "Respuesta incompleta del programador.",
    "Expected a JTAGICE mkII compatible programmer." to "Se esperaba un programador compatible con JTAGICE mkII.",
    "Invalid flash page." to "Página de flash inválida.",
    "Expected a complete flash page." to "Se esperaba una página de flash completa.",
    "Unsupported programmer operation." to "Operación del programador no compatible.",
    "Unsupported MCU or programmer." to "MCU o programador no compatible.",
    "Target differs from the firmware package." to "El destino difiere del paquete de firmware.",
    "Firmware changed. Review the image again." to "El firmware cambió. Revisa la imagen de nuevo.",
    "Stopped. Check the device before retrying." to "Detenido. Comprueba el dispositivo antes de reintentar.",
    "Signature mismatch. Expected" to "Firma incorrecta. Se esperaba",
    "Verification failed at page" to "Falló la verificación en la página",
    "Verification failed after writing page" to "Falló la verificación tras escribir la página",
    "Choose a supported encoding." to "Elige una codificación compatible.",
    "Enter 1–4096 bytes. Use pairs of digits in hex mode." to "Introduce de 1 a 4096 bytes. Usa pares de dígitos en modo hexadecimal.",
    "Identify" to "Identificar",
    "Verify" to "Verificar",
    "Programming" to "Programando",
    "Verifying" to "Verificando",
    "Verified" to "Verificado",
    "pages" to "páginas",
    "Receiving" to "Recibiendo",
    "Monitor stopped" to "Monitor detenido",
    "B received" to "B recibidos",
    "Upload" to "Programación",
    " / port " to " / puerto ",
)
private val diagnosticPattern by lazy {
    Regex(spanish.keys.sortedByDescending { it.length }.joinToString("|") { Regex.escape(it) })
}
