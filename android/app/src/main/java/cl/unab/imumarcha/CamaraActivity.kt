package cl.unab.imumarcha

import android.Manifest
import android.content.Context
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.media.MediaMetadataRetriever
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Range
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.Spinner
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.video.FallbackStrategy
import androidx.camera.video.FileOutputOptions
import androidx.camera.video.Quality
import androidx.camera.video.QualitySelector
import androidx.camera.video.Recorder
import androidx.camera.video.Recording
import androidx.camera.video.VideoCapture
import androidx.camera.video.VideoRecordEvent
import androidx.camera.view.PreviewView
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Pantalla «Cámara»: el celular filma la caminata y el PC lo controla.
 *
 * Mientras esta pantalla está abierta, el celular avisa a la red que es una cámara (rol «camara»). Al
 * iniciar el registro en la app de Windows empieza a grabar con el nombre de la sesión (por ejemplo
 * P01_normal_1.mp4) y al detener, el PC descarga el video y un .json con los cuadros por segundo reales,
 * la resolución y la hora del celular en el inicio. También se puede grabar a mano con el botón.
 */
class CamaraActivity : ComponentActivity() {

    private val ui = Handler(Looper.getMainLooper())
    private val dp get() = resources.displayMetrics.density
    private val prefs by lazy { getSharedPreferences("camara", Context.MODE_PRIVATE) }

    private lateinit var vista: PreviewView
    private lateinit var txtEstado: TextView
    private lateinit var btnGrabar: Button
    private lateinit var selectores: List<Spinner>

    private var camara: Camera? = null
    private var videoCapture: VideoCapture<Recorder>? = null
    private var grabacion: Recording? = null

    // estado que lee el control HTTP desde otro hilo
    @Volatile var grabando = false
    @Volatile var cerrando = false
    @Volatile var lista = false
    @Volatile var sesion = ""
    @Volatile var ultimoError: String? = null
    @Volatile private var inicioMs: Long? = null
    @Volatile private var inicioLocal = 0L
    @Volatile private var avisoFps = ""

    // opciones (se recuerdan entre usos)
    private val posiciones = listOf("frontal", "lateral", "otra")
    private val fpsOpciones = listOf(60, 30)
    private val calidades = listOf("1080p", "720p")
    private val lentes = listOf("trasera", "delantera")
    private val orientaciones = listOf("vertical", "horizontal")
    val posicion get() = prefs.getString("posicion", "frontal") ?: "frontal"
    private val fps get() = prefs.getInt("fps", 60)
    private val calidad get() = prefs.getString("calidad", "1080p") ?: "1080p"
    private val lente get() = prefs.getString("lente", "trasera") ?: "trasera"
    private val orientacion get() = prefs.getString("orientacion", "vertical") ?: "vertical"

    private val nombreEquipo get() = "Cámara $posicion (${Build.MANUFACTURER} ${Build.MODEL})"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestedOrientation = if (orientacion == "horizontal") ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                               else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(crearVista())
        Global.camara = this
        Global.asegurarControl(this)
        Global.asegurarFaro(this)
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) abrirCamara()
        else requestPermissions(arrayOf(Manifest.permission.CAMERA), 7)
        ui.post(refresco)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) abrirCamara()
        else { ultimoError = "sin permiso para usar la cámara"; actualizarTexto() }
    }

    override fun onDestroy() {
        ui.removeCallbacksAndMessages(null)
        grabacion?.stop()
        grabacion = null
        if (Global.camara === this) Global.camara = null
        Global.soltarFaro()
        super.onDestroy()
    }

    // ------------------------------------------------------------------ vista

    private fun px(v: Int) = (v * dp).toInt()

    private fun crearVista(): View {
        val raiz = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        vista = PreviewView(this).apply { scaleType = PreviewView.ScaleType.FIT_CENTER }
        raiz.addView(vista, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.argb(170, 0, 0, 0))
            setPadding(px(12), px(10), px(12), px(10))
        }
        panel.addView(TextView(this).apply {
            text = "IMU Marcha · Cámara"; setTextColor(Color.WHITE); textSize = 16f; setTypeface(typeface, Typeface.BOLD)
        })
        txtEstado = TextView(this).apply { setTextColor(Color.WHITE); textSize = 13f; setPadding(0, px(4), 0, px(6)) }
        panel.addView(txtEstado)

        val fila = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        selectores = listOf(
            selector(posiciones, posiciones.indexOf(posicion)) { prefs.edit().putString("posicion", posiciones[it]).apply() },
            selector(fpsOpciones.map { "$it cps" }, fpsOpciones.indexOf(fps).coerceAtLeast(0)) {
                if (fpsOpciones[it] != fps) { prefs.edit().putInt("fps", fpsOpciones[it]).apply(); abrirCamara() }
            },
            selector(calidades, calidades.indexOf(calidad).coerceAtLeast(0)) {
                if (calidades[it] != calidad) { prefs.edit().putString("calidad", calidades[it]).apply(); abrirCamara() }
            },
            selector(lentes, lentes.indexOf(lente).coerceAtLeast(0)) {
                if (lentes[it] != lente) { prefs.edit().putString("lente", lentes[it]).apply(); abrirCamara() }
            },
            selector(orientaciones, orientaciones.indexOf(orientacion).coerceAtLeast(0)) {
                if (orientaciones[it] != orientacion) { prefs.edit().putString("orientacion", orientaciones[it]).apply(); recreate() }
            },
        )
        selectores.forEach { fila.addView(it, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f)) }
        panel.addView(fila)
        raiz.addView(panel, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.TOP))

        btnGrabar = Button(this).apply {
            text = "Grabar a mano"; isAllCaps = false; textSize = 15f
            setOnClickListener {
                if (grabando) detener()
                else iniciar("manual_" + SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date()))?.let {
                    ultimoError = it; actualizarTexto()
                }
            }
        }
        raiz.addView(btnGrabar, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL)
            .apply { bottomMargin = px(28) })
        raiz.setOnApplyWindowInsetsListener { v, ins ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = ins.getInsets(android.view.WindowInsets.Type.systemBars())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            }
            ins
        }
        return raiz
    }

    private fun selector(opciones: List<String>, elegido: Int, alCambiar: (Int) -> Unit): Spinner {
        val sp = Spinner(this)
        sp.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, opciones)
        sp.setSelection(elegido.coerceAtLeast(0), false)
        sp.setBackgroundColor(Color.argb(200, 255, 255, 255))
        sp.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p: AdapterView<*>?, v: View?, pos: Int, id: Long) { alCambiar(pos) }
            override fun onNothingSelected(p: AdapterView<*>?) {}
        }
        return sp
    }

    private val refresco = object : Runnable {
        override fun run() { actualizarTexto(); ui.postDelayed(this, 500) }
    }

    private fun actualizarTexto() {
        val red = Red.datosWifi(this)?.second
        val estado = when {
            grabando -> "● GRABANDO $sesion · ${"%.0f".format((System.currentTimeMillis() - inicioLocal) / 1000.0)} s"
            cerrando -> "Cerrando el video…"
            lista -> "Lista. Esperando que el PC inicie el registro."
            else -> "Preparando la cámara…"
        }
        txtEstado.text = buildString {
            append(estado)
            append("\n$nombreEquipo · ${if (red != null) "IP $red" else "sin WiFi: conéctate a la red del PC"}")
            append("\n$calidad a $fps cuadros por segundo · cámara $lente · $orientacion · ${libreMb()} MB libres")
            if (avisoFps.isNotEmpty()) append("\n⚠ $avisoFps")
            ultimoError?.let { append("\n⚠ $it") }
        }
        txtEstado.setTextColor(if (grabando) Color.rgb(255, 120, 120) else Color.WHITE)
        btnGrabar.text = if (grabando) "Detener" else "Grabar a mano"
        btnGrabar.isEnabled = lista && !cerrando
        selectores.forEach { it.isEnabled = !grabando && !cerrando }
    }

    // ------------------------------------------------------------------ cámara

    private fun abrirCamara() {
        if (grabando || cerrando) return
        lista = false
        val futuro = ProcessCameraProvider.getInstance(this)
        futuro.addListener({
            try {
                val proveedor = futuro.get()
                proveedor.unbindAll()
                val preview = Preview.Builder().build()
                preview.setSurfaceProvider(vista.surfaceProvider)
                val q = if (calidad == "720p") Quality.HD else Quality.FHD
                val recorder = Recorder.Builder()
                    .setQualitySelector(QualitySelector.from(q, FallbackStrategy.lowerQualityOrHigherThan(Quality.SD)))
                    .build()
                val vc = VideoCapture.Builder(recorder).setTargetFrameRate(Range(fps, fps)).build()
                val sel = if (lente == "delantera") CameraSelector.DEFAULT_FRONT_CAMERA else CameraSelector.DEFAULT_BACK_CAMERA
                camara = proveedor.bindToLifecycle(this, sel, preview, vc)
                videoCapture = vc
                val rangos = camara?.cameraInfo?.supportedFrameRateRanges ?: emptySet()
                avisoFps = if (rangos.isNotEmpty() && rangos.none { it.lower <= fps && it.upper >= fps })
                    "esta cámara no informa $fps cuadros por segundo (admite ${rangos.joinToString { "${it.lower}-${it.upper}" }}); " +
                        "revisa los cuadros reales al terminar" else ""
                ultimoError = null
                lista = true
            } catch (e: Exception) {
                ultimoError = "no se pudo abrir la cámara: ${e.message}"
                lista = false
            }
            actualizarTexto()
        }, mainExecutor)
    }

    /** Empieza a grabar <sesion>.mp4. Devuelve null si partió, o el motivo si no. Hilo principal. */
    fun iniciar(nombre: String): String? {
        if (grabando || cerrando) return if (sesion == limpiar(nombre)) null else "ya está grabando $sesion"
        val vc = videoCapture ?: return "la cámara no está lista"
        val s = limpiar(nombre).ifEmpty { "sesion" }
        val carpeta = Global.carpetaVideos(this)
        val archivo = File(carpeta, "$s.mp4")
        archivo.delete(); File(carpeta, "$s.json").delete()
        if (libreMb() < 300) return "queda poca memoria (${libreMb()} MB)"
        vc.targetRotation = vista.display?.rotation ?: vc.targetRotation
        sesion = s
        inicioMs = null
        ultimoError = null
        inicioLocal = System.currentTimeMillis()
        grabando = true
        grabacion = vc.output.prepareRecording(this, FileOutputOptions.Builder(archivo).build())
            .start(mainExecutor) { ev -> evento(ev, archivo, s) }
        actualizarTexto()
        return null
    }

    /** Detiene la grabación; el archivo se cierra cuando llega el evento Finalize. Hilo principal. */
    fun detener() {
        val g = grabacion ?: return
        cerrando = true
        grabacion = null
        g.stop()
        actualizarTexto()
    }

    private fun evento(ev: VideoRecordEvent, archivo: File, s: String) {
        when (ev) {
            is VideoRecordEvent.Start -> inicioMs = System.currentTimeMillis()
            is VideoRecordEvent.Finalize -> {
                cerrando = true
                grabando = false
                grabacion = null
                val error = if (ev.hasError()) "error ${ev.error}: ${ev.cause?.message ?: "sin detalle"}" else null
                if (error != null) ultimoError = "el video terminó con $error"
                val inicio = inicioMs
                Thread {
                    escribirDatos(archivo, s, inicio, System.currentTimeMillis(), error)
                    cerrando = false
                    ui.post { actualizarTexto() }
                }.start()
            }
            else -> {}
        }
    }

    /** <sesion>.json: lo que el PC necesita para revisar y sincronizar el video. */
    private fun escribirDatos(archivo: File, s: String, inicio: Long?, fin: Long, error: String?) {
        val j = JSONObject()
        j.put("sesion", s); j.put("archivo", archivo.name); j.put("equipo", nombreEquipo)
        j.put("posicion", posicion); j.put("camara", lente); j.put("orientacion", orientacion)
        j.put("fps_pedido", fps); j.put("calidad_pedida", calidad)
        j.put("inicio_ms", inicio ?: JSONObject.NULL); j.put("fin_ms", fin)
        j.put("nota_inicio", "inicio_ms es la hora del celular (ms desde 1970) al llegar el evento de inicio de " +
            "CameraX; difiere del primer cuadro en pocas decenas de ms. La sincronización fina se hace con los saltos.")
        if (error != null) j.put("error", error)
        if (archivo.exists() && archivo.length() > 0) {
            val r = MediaMetadataRetriever()
            try {
                r.setDataSource(archivo.path)
                val durMs = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull()
                val cuadros = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_FRAME_COUNT)?.toLongOrNull()
                val w = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)
                val h = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)
                val rot = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)
                if (durMs != null) j.put("duracion_s", durMs / 1000.0)
                if (cuadros != null) j.put("cuadros", cuadros)
                if (durMs != null && cuadros != null && durMs > 0) j.put("fps_real", Math.round(cuadros * 100000.0 / durMs) / 100.0)
                j.put("resolucion", "${w}x$h"); j.put("rotacion", rot ?: "0")
            } catch (e: Exception) {
                j.put("error_lectura", e.message ?: e.toString())
            } finally {
                try { r.release() } catch (_: Exception) {}
            }
            j.put("bytes", archivo.length())
        }
        File(archivo.parentFile, "$s.json").writeText(j.toString(2))
    }

    // ------------------------------------------------------------------ estado para el PC

    private fun libreMb() = Global.carpetaVideos(this).usableSpace / (1024 * 1024)

    private fun bateria(): Int = try {
        (getSystemService(Context.BATTERY_SERVICE) as BatteryManager).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
    } catch (_: Exception) { -1 }

    fun estadoJson(): String = JSONObject().apply {
        put("equipo", nombreEquipo); put("rol", "camara"); put("posicion", posicion)
        put("lista", lista); put("grabando", grabando); put("cerrando", cerrando); put("sesion", sesion)
        put("segundos", if (grabando) (System.currentTimeMillis() - inicioLocal) / 1000.0 else 0.0)
        put("fps_pedido", fps); put("resolucion", calidad); put("camara", lente); put("orientacion", orientacion)
        put("libre_mb", libreMb()); put("bateria", bateria()); put("version", "1.2")
        ultimoError?.let { put("error", it) }
        if (avisoFps.isNotEmpty()) put("aviso", avisoFps)
    }.toString()

    fun faroJson(): String = JSONObject().apply {
        put("equipo", nombreEquipo); put("rol", "camara"); put("modo", "camara"); put("posicion", posicion)
        put("control", Control.PUERTO); put("grabando", grabando); put("lista", lista); put("version", "1.2")
    }.toString()

    companion object {
        fun limpiar(t: String) = t.filter { it.isLetterOrDigit() || it == '_' || it == '-' }.take(40)

        /** Respuesta de /camara/estado cuando la pantalla está cerrada (los videos guardados siguen disponibles). */
        fun estadoCerrada(ctx: Context): String = JSONObject().apply {
            put("equipo", "Celular ${Build.MANUFACTURER} ${Build.MODEL}"); put("rol", "camara")
            put("lista", false); put("grabando", false); put("cerrando", false); put("sesion", "")
            put("libre_mb", Global.carpetaVideos(ctx).usableSpace / (1024 * 1024))
            put("error", "la pantalla Cámara no está abierta")
        }.toString()
    }
}
