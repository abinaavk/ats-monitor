package com.abinaavk.atsmonitor.core

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

data class HttpRequest(
    val method: String,
    val url: String,
    val headers: Map<String, String> = emptyMap(),
    val body: String? = null,
)

data class HttpReply(val status: Int, val body: String, val headers: Map<String, String> = emptyMap())

fun interface HttpTransport {
    @Throws(IOException::class)
    fun send(request: HttpRequest): HttpReply
}

/** java.net only, so the core runs on a plain JVM in tests. Redirects are never followed; certificates always checked. */
class UrlConnectionTransport(private val timeoutMillis: Int = 20_000, private val readMillis: Int = timeoutMillis) : HttpTransport {
    override fun send(request: HttpRequest): HttpReply {
        val connection = URL(request.url).openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = timeoutMillis
            connection.readTimeout = readMillis
            connection.requestMethod = request.method
            connection.useCaches = false
            request.headers.forEach { (k, v) -> connection.setRequestProperty(k, v) }
            if (request.body != null) {
                connection.doOutput = true
                val bytes = request.body.toByteArray(Charsets.UTF_8)
                connection.setFixedLengthStreamingMode(bytes.size)
                connection.outputStream.use { it.write(bytes) }
            }
            val status = connection.responseCode
            val stream = if (status >= 400) connection.errorStream else connection.inputStream
            val text = stream?.use { input ->
                // InputStream.readNBytes would be shorter, but it only exists from Android 13.
                val out = ByteArrayOutputStream()
                val buffer = ByteArray(16 * 1024)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    out.write(buffer, 0, count)
                    if (out.size() > MAX_REPLY) throw IOException("reply too large")
                }
                String(out.toByteArray(), Charsets.UTF_8)
            } ?: ""
            return HttpReply(status, text)
        } finally {
            connection.disconnect()
        }
    }

    companion object {
        const val MAX_REPLY = 8 * 1024 * 1024
    }
}
