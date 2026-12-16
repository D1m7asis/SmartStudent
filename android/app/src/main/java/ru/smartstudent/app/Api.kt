package ru.smartstudent.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import org.json.JSONArray
import java.security.KeyStore
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class ConnectionSettings(context: Context) {
    private val prefs = context.getSharedPreferences("connection", Context.MODE_PRIVATE)
    var meetingUrl: String
        get() = prefs.getString("meetingUrl", "") ?: ""
        set(value) { prefs.edit().putString("meetingUrl", value.trim()).apply() }

    var baseUrl: String
        get() = prefs.getString("url", "") ?: ""
        set(value) { prefs.edit().putString("url", value.trimEnd('/')).apply() }
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey("student-token", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder("student-token", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    var token: String
        get() = runCatching {
            val value = prefs.getString("token", null) ?: return ""
            val bytes = Base64.decode(value, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            String(cipher.doFinal(bytes.copyOfRange(12, bytes.size)), Charsets.UTF_8)
        }.getOrDefault("")
        set(value) {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            prefs.edit().putString("token", Base64.encodeToString(cipher.iv + cipher.doFinal(value.toByteArray()), Base64.NO_WRAP)).apply()
        }
}

class Api(val base: String, val token: String) {
    init {
        require(base.startsWith("https://") || (base.startsWith("http://") && privateServerAddress(base))) { "Укажите HTTPS-адрес или локальный IP компьютера" }
        require(token.length >= 32) { "Нужен токен приложения" }
    }
    val client = OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(65, TimeUnit.SECONDS).pingInterval(15, TimeUnit.SECONDS).followRedirects(false).build()
    fun request(path: String): Request.Builder = Request.Builder().url(base.trimEnd('/') + path)
        .header("Authorization", "Bearer $token")
    suspend fun call(path: String, method: String = "GET", body: JSONObject? = null): String = withContext(Dispatchers.IO) {
        val builder = request(path)
        if (method != "GET") builder.method(method, (body?.toString() ?: "{}").toRequestBody("application/json".toMediaType()))
        client.newCall(builder.build()).execute().use { response ->
            check(response.isSuccessful) { "Сервер: ${response.code}. ${response.body?.string()?.take(250) ?: ""}" }
            response.body?.string() ?: "{}"
        }
    }
    suspend fun telemost(session: String, text: String) {
        call("/sessions/$session/question", "POST", JSONObject()
            .put("telemost", true).put("remote", true).put("text", text))
    }

    suspend fun startLecture(): JSONObject {
        // A restarted phone process cannot recover its previous microphone stream.
        val previous = JSONArray(call("/sessions?active=true")).objects().firstOrNull { it.isNull("ended") }
        if (previous != null) call("/sessions/${previous.getString("id")}/stop", "POST")
        val body = JSONObject().put("title", "Лекция • ${java.time.LocalDate.now()}")
        return JSONObject(call("/sessions", "POST", body))
    }

    suspend fun illustration(session: String, question: String): Bitmap = withContext(Dispatchers.IO) {
        val id = Regex("[a-f0-9]{32}")
        require(id.matches(session) && id.matches(question))
        client.newCall(request("/sessions/$session/images/$question").build()).execute().use { response ->
            val body = checkNotNull(response.body)
            check(response.isSuccessful && body.contentLength() in 1L..2_097_152L)
            val bytes = body.bytes()
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
            check(bounds.outWidth in 1..1280 && bounds.outHeight in 1..1280 && bounds.outMimeType == "image/jpeg")
            checkNotNull(BitmapFactory.decodeByteArray(bytes, 0, bytes.size))
        }
    }

    suspend fun upload(course: String, name: String, bytes: ByteArray): String = withContext(Dispatchers.IO) {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", name, bytes.toRequestBody("application/octet-stream".toMediaType())).build()
        client.newCall(request("/courses/$course/documents").post(body).build()).execute().use {
            check(it.isSuccessful) { "Не удалось загрузить файл (${it.code})" }
            it.body?.string() ?: "{}"
        }
    }

    suspend fun history(session: String): LectureView = withContext(Dispatchers.IO) {
        val events = mutableListOf<JSONObject>()
        var cursor = 0L
        var detail: JSONObject
        do {
            detail = JSONObject(call("/sessions/$session?after=$cursor"))
            val page = (detail.optJSONArray("events") ?: JSONArray()).objects()
            events.addAll(page)
            val next = page.maxOfOrNull { it.optLong("seq") } ?: cursor
            if (next <= cursor) break
            cursor = next
        } while (page.size == 10000)
        LectureView(session = session, status = "История лекции", events = coalesceEvents(events), cursor = cursor)
    }
}
